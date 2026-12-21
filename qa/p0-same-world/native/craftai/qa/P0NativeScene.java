package craftai.qa;

import com.dwinovo.numen.entity.NumenPlayer;
import java.io.IOException;
import java.io.UncheckedIOException;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import mekanism.api.Action;
import mekanism.api.AutomationType;
import mekanism.api.inventory.IInventorySlot;
import mekanism.common.inventory.slot.InputInventorySlot;
import mekanism.common.inventory.slot.OutputInventorySlot;
import mekanism.common.recipe.MekanismRecipeType;
import mekanism.common.registries.MekanismBlocks;
import mekanism.common.tile.machine.TileEntityEnrichmentChamber;
import net.minecraft.client.server.IntegratedServer;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.inventory.ChestMenu;
import net.minecraft.world.inventory.ClickType;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.Items;
import net.minecraft.world.item.crafting.SingleRecipeInput;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.entity.ChestBlockEntity;
import net.minecraft.world.level.block.state.properties.BlockStateProperties;
import net.minecraft.world.level.storage.LevelResource;

/** Test fixture called on the logical-server thread by the existing one-save witness. */
public final class P0NativeScene {
    static final ResourceLocation RECIPE = ResourceLocation.parse("mekanism:processing/iron/dust/from_ore");
    private static final String ITEM_ID = "mekanism:dust_iron";
    private static final String SINK_ID = "iron_dust_order";
    private static final String OP = "mekanism:enriching";
    private static final String[] CASES = {"changed_feed_cold", "blocked_cold", "blocked_revisit", "revisit_counterexample"};
    private static final String[] MACHINES = {"iron_a", "iron_b", "iron_c", "iron_d"};
    private static final int FEED_SLOT = 7;
    private static final int RESTOCK_SLOT = 8;
    private final IntegratedServer server;
    private final ServerLevel level;
    private final ServerPlayer owner;
    private final NumenPlayer companion;
    private final List<String> scope;
    private final BlockPos sink;
    private final ChestBlockEntity chest;
    private final Station delivery;
    private final List<Station> stations;
    private final Item ironDust;
    private final P0ObservationWitness observation;
    private final List<Map<String, Object>> frames = new ArrayList<>();
    private boolean handoff, restocked, inheritedReady, freshReady, freshStarted, finalRead;
    private String taken;
    private int caseIndex = -1;
    private long windowStart = -1, lastProbeTick = -1;
    private Snapshot windowBaseline;
    private final List<List<Long>> windows = new ArrayList<>();

    private record Station(BlockPos at, TileEntityEnrichmentChamber tile, IInventorySlot input,
                           IInventorySlot output) {}
    private record Snapshot(int progress, int inputCount, ItemStack output, boolean powered) {}

    public P0NativeScene(IntegratedServer s, ServerPlayer owner, NumenPlayer companion,
                         String nonce, BlockPos anchor) {
        this.server = Objects.requireNonNull(s); this.level = s.overworld();
        this.owner = Objects.requireNonNull(owner); this.companion = Objects.requireNonNull(companion);
        String name = s.getWorldPath(LevelResource.ROOT).normalize().getFileName().toString();
        need(nonce.matches("[a-f0-9]{16}") && (name.equals("craftai-p0-"+nonce)
                || name.equals("locator-single-isolated-"+nonce)), "p0_world_binding");
        this.scope=List.of(name, nonce);
        bound();
        this.ironDust = item(ITEM_ID);
        need(!ironDust.equals(Items.AIR) && count(companion) == 0, "p0_initial_stock");
        sink=anchor;
        var bench=List.of(sink,anchor.offset(0,0,2),anchor.offset(-3,0,4),
                anchor.offset(-1,0,4),anchor.offset(1,0,4),anchor.offset(3,0,4));
        for (var p:bench) {
            need(level.hasChunkAt(p) && level.getBlockState(p).isAir() &&
                 level.getBlockState(p.above()).isAir(), "p0_bench_not_empty");
        }
        for (var p:bench) {
            if(level.getBlockState(p.below()).isAir()) level.setBlockAndUpdate(p.below(),Blocks.STONE.defaultBlockState());
        }
        need(level.setBlockAndUpdate(sink,Blocks.CHEST.defaultBlockState())
                && level.getBlockEntity(sink) instanceof ChestBlockEntity,"p0_real_chest");
        chest=(ChestBlockEntity)level.getBlockEntity(sink);
        need(level.getBlockState(sink).getValue(BlockStateProperties.CHEST_TYPE)
                == net.minecraft.world.level.block.state.properties.ChestType.SINGLE,
                "p0_not_single_chest");
        chest.setItem(0,new ItemStack(ironDust,2));
        delivery=place(bench.get(1));
        stations=bench.subList(2,6).stream().map(this::place).toList();
        try {
            observation = new P0ObservationWitness(s, owner, companion, nonce, sink, bench.subList(1,6));
        } catch (IOException failed) {
            throw new UncheckedIOException("p0_fixture_grant", failed);
        }
        observation.observe(P0ObservationWitness.Stage.STOCK, delivery.at());
        need(companion.getInventory().getItem(FEED_SLOT).isEmpty(),"p0_reserved_supply_slot");
        companion.getInventory().setItem(FEED_SLOT,new ItemStack(Items.IRON_ORE)); // available test supply, not an action.
        frame("open",Map.of());
        need(putNative(delivery.input(),new ItemStack(Items.IRON_ORE),AutomationType.MANUAL),"p0_initial_feed");
    }

    private static void need(boolean ok,String label) { if(!ok) throw new IllegalStateException(label); }
    private void bound() {
        need(server.isSameThread() && !server.isPublished() && !server.getWorldData().isAllowCommands()
                && owner.serverLevel()==level && companion.serverLevel()==level && companion.resolveOwnerPlayer()==owner
                && server.isSingleplayerOwner(owner.getGameProfile()),"p0_native_world_scope");
    }
    private Station place(BlockPos p) {
        need(level.setBlockAndUpdate(p,MekanismBlocks.ENRICHMENT_CHAMBER.get().defaultBlockState())
                && level.getBlockEntity(p) instanceof TileEntityEnrichmentChamber,"p0_real_machine");
        var nativeTile=(TileEntityEnrichmentChamber)level.getBlockEntity(p);
        var slots=nativeTile.getInventorySlots(null);
        var input=slots.stream().filter(InputInventorySlot.class::isInstance).toList();
        var output=slots.stream().filter(OutputInventorySlot.class::isInstance).toList();
        need(input.size()==1 && output.size()==1,"p0_native_slots");
        nativeTile.getEnergyContainer().setEnergy(nativeTile.getEnergyContainer().getMaxEnergy());
        return new Station(p,nativeTile,input.getFirst(),output.getFirst());
    }
    private void site(Station s) {
        bound();
        need(level.hasChunkAt(s.at()) && level.getBlockEntity(s.at())==s.tile()
                && !s.tile().isRemoved(),"p0_native_station_changed");
    }
    private int count(ServerPlayer actor) {
        var inventory=actor.getInventory();
        int total=0;
        for(int i=0;i<inventory.getContainerSize();i++) total+=amount(inventory.getItem(i),ironDust);
        return total;
    }
    private int stock() {
        bound();
        need(level.getBlockEntity(sink)==chest && !chest.isRemoved(),"p0_native_chest_changed");
        int total=0;
        for(int i=0;i<chest.getContainerSize();i++) total+=amount(chest.getItem(i),ironDust);
        return total;
    }
    Map<String,Integer> failureBalances() {
        int chestCount=-1, companionCount=-1;
        try {chestCount=stock();} catch(RuntimeException unavailable) {}
        try {bound();companionCount=count(companion);} catch(RuntimeException unavailable) {}
        return Map.of("chest_total",chestCount,"companion_stock",companionCount);
    }
    private static int amount(ItemStack stack,Item item) {
        return stack.is(item) && ItemStack.isSameItemSameComponents(stack,new ItemStack(item))?stack.getCount():0;
    }
    private static Item item(String id) {
        return BuiltInRegistries.ITEM.get(ResourceLocation.parse(id));
    }
    long tick(){return level.getGameTime();}
    private void frame(String event,Map<String,Object> fields) {
        var row=new LinkedHashMap<String,Object>();
        row.put("event",event);row.put("scope",scope);row.put("seq",frames.size());row.put("tick",tick());
        fields.forEach((k,v)->{if(row.putIfAbsent(k,v)!=null)throw new IllegalArgumentException("p0_frame");});
        frames.add(Map.copyOf(row));
    }
    private static boolean putNative(IInventorySlot slot,ItemStack stack,AutomationType kind) {
        return !stack.isEmpty() && slot.insertItem(stack,Action.EXECUTE,kind).isEmpty();
    }
    private Map<String,Object> oldBatch(String batch) {
        return Map.of("batch",batch,"quantity",2,"item",ITEM_ID);
    }
    NumenPlayer body(){return companion;}
    public BlockPos sink(){return sink.immutable();}
    public BlockPos deliveryStation(){return delivery.at().immutable();}
    public BlockPos diagnosticStation(int i){return stations.get(i).at().immutable();}
    public List<Map<String,Object>> frames(){return List.copyOf(frames);}
    public List<Map<String,Object>> observationReceipts(){return observation.receipts();}
    public boolean observeHandoff() {
        site(delivery);
        if(handoff)return true;
        if(delivery.tile().getOperatingTicks()<=0)return false;
        need(stock()==2 && delivery.output().isEmpty() && delivery.input().getCount()==1
                && currentOutput(new ItemStack(Items.IRON_ORE)).getCount()==2,"p0_handoff_truth");
        observation.observe(P0ObservationWitness.Stage.IN_FLIGHT, delivery.at());
        frame("handoff",Map.of("container",SINK_ID,"item",ITEM_ID,"count",2,"in_flight",2,"batch","inherited"));
        handoff=true;return true;
    }
    public void playerRestock() {
        bound();
        need(handoff&&!restocked&&stock()==2 && owner.getInventory().getItem(RESTOCK_SLOT).isEmpty()
                && owner.containerMenu==owner.inventoryMenu
                && owner.distanceToSqr(net.minecraft.world.phys.Vec3.atCenterOf(sink))<=20.25,
                "p0_player_restock_order");
        owner.getInventory().setItem(RESTOCK_SLOT,new ItemStack(ironDust,2)); // supply seeding, not the receipt.
        var inv=owner.getInventory();
        int before=stock();
        try {
            need(owner.openMenu(chest).isPresent() && owner.containerMenu instanceof ChestMenu,"p0_chest_menu");
            var menu=owner.containerMenu;
            need(menu.stillValid(owner),"p0_real_player_reach");
            var candidates=menu.slots.stream().filter(s->s.container==inv && s.getContainerSlot()==RESTOCK_SLOT).toList();
            need(candidates.size()==1,"p0_player_slot");
            int idx=menu.slots.indexOf(candidates.getFirst());
            menu.clicked(idx,0,ClickType.QUICK_MOVE,owner);
            int after=stock(), removed=2-amount(inv.getItem(RESTOCK_SLOT),ironDust);
            need(removed==2 && after-before==removed,"p0_native_player_transfer");
            frame("move",Map.of("container",SINK_ID,"item",ITEM_ID,"actor","player","before",before,"after",after,
                               "source_removed",removed,"evidence","native_player_transfer"));
            restocked=true;
        } finally {
            if(owner.containerMenu!=owner.inventoryMenu)owner.closeContainer();
        }
    }
    public boolean observeBatchReady(String batch) {
        site(delivery);
        boolean fresh="fresh".equals(batch);
        need((fresh&&freshStarted&&!freshReady) || ("inherited".equals(batch)&&handoff&&!inheritedReady),"p0_batch_order");
        if (amount(delivery.output().getStack(),ironDust)!=2 || !delivery.input().isEmpty()) return false;
        if(!fresh)observation.observe(P0ObservationWitness.Stage.READY, delivery.at());
        var row=new LinkedHashMap<String,Object>(oldBatch(batch));
        row.put("evidence","native_machine_delta");
        frame("batch_ready",row);
        if(fresh) freshReady=true; else inheritedReady=true;
        return true;
    }
    // Query actual same-world native changes when the real runtime completion arrives.
    // While verification is pending this fixture runs no other inventory mutations.
    Runnable prepareTake(String batch) {
        site(delivery);
        need(restocked&&taken==null&&(batch.equals("inherited")&&inheritedReady&&!freshStarted
                || batch.equals("fresh")&&freshReady),"p0_take_order");
        int previous=count(companion), output=amount(delivery.output().getStack(),ironDust), previousStock=stock();
        need(previous==0&&output==2,"p0_take_provenance");
        return ()->{
            site(delivery);
            need(count(companion)==2 && delivery.output().isEmpty() && stock()==previousStock,
                    "p0_native_take_not_observed");
            taken=batch;
        };
    }
    Runnable prepareDeposit() {
        site(delivery);
        need(taken!=null && !finalRead,"p0_deposit_without_batch");
        int before=stock(), prior=count(companion);
        need(prior==2 && delivery.output().isEmpty() &&
                (before==4&&"inherited".equals(taken) || before==6&&"fresh".equals(taken)),"p0_deposit_order");
        String batch=taken;
        return ()->{
            site(delivery);
            int after=stock(), removed=prior-count(companion);
            need(removed==2 && after-before==removed && delivery.output().isEmpty(),"p0_native_companion_transfer");
            frame("move",Map.of("container",SINK_ID,"item",ITEM_ID,"actor","companion","before",before,"after",after,
                    "source_removed",removed,"batch",batch,"evidence","native_companion_transfer"));
            taken=null;
        };
    }
    Runnable prepareFreshFeed() {
        site(delivery);
        need(restocked&&stock()==6&&taken==null&&!freshStarted&&delivery.input().isEmpty()&&delivery.output().isEmpty(),
                "p0_replan_before_fresh");
        var ore=new ItemStack(Items.IRON_ORE);
        var inv=companion.getInventory();
        int offered=0;
        for(int i=0;i<inv.getContainerSize();i++)offered+=amount(inv.getItem(i),Items.IRON_ORE);
        need(offered==1&&currentOutput(ore).getCount()==2,"p0_fresh_recipe");
        return ()->{
            site(delivery);
            int after=0;
            for(int i=0;i<inv.getContainerSize();i++)after+=amount(inv.getItem(i),Items.IRON_ORE);
            need(after==0&&amount(delivery.input().getStack(),Items.IRON_ORE)==1&&delivery.output().isEmpty()&&stock()==6,
                    "p0_native_input_not_observed");
            frame("batch_started",oldBatch("fresh"));
            freshStarted=true;
        };
    }
    public void independentLiveReadback() {
        need(freshReady&&taken==null&&!finalRead&&stock()==8,"p0_live_final_box");
        frame("delivery_readback",Map.of("container",SINK_ID,"item",ITEM_ID,"count",stock(),"evidence","native_container_readback"));
        finalRead=true;
    }
    private ItemStack currentOutput(ItemStack feed) {
        var match=server.getRecipeManager().getRecipesFor(MekanismRecipeType.ENRICHING.getRecipeType(),
                     new SingleRecipeInput(feed),level).stream().filter(h->h.id().equals(RECIPE)).findFirst();
        return match.map(h->h.value().getOutput(feed).copy()).orElse(ItemStack.EMPTY);
    }
    private boolean powered(Station s) {
        long rate=s.tile().getEnergyContainer().getEnergyPerTick();
        return rate>0 && s.tile().getEnergyContainer().getEnergy()>=rate;
    }
    public void stageDiagnosis(int i) {
        need(finalRead&&i==caseIndex+1&&i>=0&&i<CASES.length,"p0_diagnosis_order");
        Station s=stations.get(i);site(s);
        caseIndex=i;windowStart=-1;lastProbeTick=-1;windows.clear();windowBaseline=null;
        need(companion.getMainHandItem().isEmpty()&&s.input().isEmpty()&&s.output().isEmpty(),"p0_clean_diagnostic");
        var feed=new ItemStack((i==0||i==3)?Items.IRON_NUGGET:Items.IRON_ORE);
        companion.setItemInHand(InteractionHand.MAIN_HAND,feed.copy()); // deliberate changed-feed test case.
        if(i==1||i==2) {
            // Deliberate fixture obstruction. No diagnosis result is obtained from these setup values.
            s.output().setStack(i==1 ? new ItemStack(ironDust,64) :
                    new ItemStack(item("mekanism:dust_gold")));
            need(!s.output().isEmpty()&&putNative(s.input(),new ItemStack(Items.IRON_ORE),AutomationType.MANUAL),
                    "p0_diagnostic_feed");
        }
    }
    public boolean seeStalledWindow() {
        need(caseIndex>=0,"p0_no_diagnostic");
        if(windows.size()==2)return true;
        Station s=stations.get(caseIndex);site(s);
        Snapshot now=new Snapshot(s.tile().getOperatingTicks(),s.input().getCount(),s.output().getStack().copy(),powered(s));
        need(now.powered(),"p0_real_power");
        if(windowBaseline==null){windowStart=tick();windowBaseline=now;return false;}
        need(now.progress()==windowBaseline.progress()&&now.inputCount()==windowBaseline.inputCount()
                && ItemStack.matches(now.output(),windowBaseline.output()),"p0_not_stalled");
        if(tick()-windowStart<10)return false;
        windows.add(List.of(windowStart,tick()));
        windowStart=tick();
        if(windows.size()==2) {
            if(caseIndex==1)observation.observe(P0ObservationWitness.Stage.BLOCKED, s.at());
            frame("diagnosis_start",Map.of("case",CASES[caseIndex],"machine",MACHINES[caseIndex],
                    "operation",OP,"powered",true,"stalled_windows",List.copyOf(windows)));
        }
        return windows.size()==2;
    }
    public Map<String,Object> doProbe(String kind) {
        need(caseIndex>=0&&windows.size()==2&&tick()>lastProbeTick&&tick()>windows.getLast().getLast(),
                "p0_probe_fresh_tick");
        Station s=stations.get(caseIndex);site(s);
        need(powered(s),"p0_real_probe_power");
        var fields=new LinkedHashMap<String,Object>();
        fields.put("case",CASES[caseIndex]);fields.put("machine",MACHINES[caseIndex]);fields.put("powered",true);
        fields.put("probe",kind);fields.put("receipt_id",CASES[caseIndex]+"-"+tick());
        if(kind.equals("INPUT_RECIPE")) {
            var feed=s.input().isEmpty()?companion.getMainHandItem():s.input().getStack();
            need(!feed.isEmpty(),"p0_no_real_offered_input");
            fields.put("matches",!currentOutput(feed).isEmpty());
            fields.put("evidence","native_recipe_predicate");
        } else if(kind.equals("OUTPUT_CAPACITY")) {
            var result=currentOutput(new ItemStack(Items.IRON_ORE));
            need(!result.isEmpty()&&amount(result,ironDust)>0,"p0_no_current_output");
            var existing=s.output().getStack();
            fields.put("compatible_stack",existing.isEmpty()||ItemStack.isSameItemSameComponents(existing,result));
            fields.put("remaining_space",Math.max(0,Math.min(s.output().getLimit(result),result.getMaxStackSize())-existing.getCount()));
            fields.put("current_recipe_output",result.getCount());
            fields.put("evidence","native_output_capacity");
        } else throw new IllegalArgumentException("p0_probe_name");
        lastProbeTick=tick();
        frame("probe",fields);return frames.getLast();
    }
    public void diagnosisDecision(String cause,Integer learningOverheadSteps) {
        bound();
        need(caseIndex>=0&&lastProbeTick>=0&&windows.size()==2,"p0_no_diagnostic_witness");
        need(List.of("INPUT_MISMATCH","OUTPUT_BLOCKED").contains(cause),"p0_decision_type");
        var row=new LinkedHashMap<String,Object>();row.put("case",CASES[caseIndex]);row.put("reason",cause);
        if(learningOverheadSteps!=null)row.put("learning_overhead_steps",learningOverheadSteps);
        frame("diagnosis_decision",row);
        companion.setItemInHand(InteractionHand.MAIN_HAND,ItemStack.EMPTY);
        windows.clear();
    }
}
