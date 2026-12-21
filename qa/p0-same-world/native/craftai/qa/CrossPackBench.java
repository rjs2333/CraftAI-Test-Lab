package craftai.qa;

import com.dwinovo.numen.entity.NumenPlayer;
import com.dwinovo.numen.permission.Action;
import com.google.gson.Gson;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.StandardOpenOption;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import mekanism.api.inventory.IInventorySlot;
import mekanism.api.recipes.basic.BasicEnrichingRecipe;
import mekanism.common.inventory.container.slot.InventoryContainerSlot;
import mekanism.common.inventory.container.tile.MekanismTileContainer;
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
import net.minecraft.world.inventory.ChestMenu;
import net.minecraft.world.inventory.Slot;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.crafting.SingleRecipeInput;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.entity.ChestBlockEntity;
import net.minecraft.world.level.storage.LevelResource;

/** Thin comparison only: live original recipe engine, one native body, model-selected official GUI operations. */
final class CrossPackBench {
    private static final Gson JSON=new Gson();
    private static final String DATA_PACK="cross-pack-release-slice";
    private static final String INPUT_TAG="c:dirty_dusts/iron";
    private static final String PACK_PATH="file/"+DATA_PACK;
    private final IntegratedServer server;
    private final ServerPlayer owner;
    private final NumenPlayer body;
    private final ServerLevel level;
    private final String nonce;
    private final Path game;
    private final Path channel;
    private final JsonObject fixture;
    private final P0NativeDispatch dispatch;
    private final CompletableFuture<Void> reload;
    private final List<Map<String,Object>> events=new ArrayList<>();
    private Map<String,Object> scope;
    private BlockPos chamberAt,chestAt;
    private TileEntityEnrichmentChamber chamber;
    private ChestBlockEntity chest;
    private IInventorySlot inputSlot,outputSlot;
    private Item raw,product;
    private Rule expected;
    private long deadline,lastEnergy;
    private int lastInput,lastOutput,step;
    private boolean offered,initialized;
    private JsonObject lastReply;
    private Pending pending;
    private record Rule(String id,int consume,ItemStack output) {}
    private record Choice(String op,String id,Item item,int count) {}
    private record Pending(Choice choice,BlockPos position,int substep,
                           int rawBefore,int storedBefore,CompletableFuture<P0NativeDispatch.Answer> call) {}

    CrossPackBench(IntegratedServer server,ServerPlayer owner,NumenPlayer body,String nonce,Path game) throws IOException {
        this.server=server;this.owner=owner;this.body=body;this.nonce=nonce;this.game=game;
        level=server.overworld();channel=game.resolve("cross-pack-lane");
        fixture=JsonParser.parseString(Files.readString(game.resolve("cross-pack-fixture.json"))).getAsJsonObject();
        raw=registered(str(fixture,"input"));
        product=registered(str(fixture,"output"));
        dispatch=new P0NativeDispatch(server,owner,body,true);
        if (str(fixture,"variant").equals("target")) {
            var data=server.getWorldPath(LevelResource.DATAPACK_DIR).resolve(DATA_PACK);
            Files.createDirectory(data);
            for (var path : List.of("pack.mcmeta","data/mekanism/recipe/processing/iron/dust/from_dirty_dust.json",
                    "data/alltheores/recipe/processing/iron/dust/from_dirty_dust.json")) {
                var dst=data.resolve(path);
                Files.createDirectories(dst.getParent());
                Files.copy(game.resolve("published-recipe-slice").resolve(path),dst);
            }
            var repo=server.getPackRepository();
            var selected=new ArrayList<>(repo.getSelectedIds());
            repo.reload();
            need(repo.getAvailableIds().contains(PACK_PATH),"cross_release_slice_missing");
            selected.add(PACK_PATH);
            reload=server.reloadResources(selected);
        } else {
            need(str(fixture,"variant").equals("base"),"cross_bad_variant");
            reload=CompletableFuture.completedFuture(null);
        }
    }

    private void init() {
        reload.join();
        // Independent ground truth check before the model sees anything. Never put it in the initial request.
        expected=rule(new ItemStack(raw,8));
        need(expected.id().equals(str(fixture,"recipe"))
                && expected.consume()==fixture.get("input_per").getAsInt()
                && expected.output().is(product) && expected.output().getCount()==fixture.get("output_per").getAsInt(),
                "cross_effective_recipe_differs");
        var at=body.blockPosition();
        chamberAt=at.offset(2,0,0); chestAt=at.offset(0,0,2);
        for(var p:List.of(chamberAt,chestAt)) {
            need(level.hasChunkAt(p) && level.isEmptyBlock(p),"cross_space");
            if(level.isEmptyBlock(p.below()))level.setBlockAndUpdate(p.below(),Blocks.STONE.defaultBlockState());
        }
        need(level.setBlockAndUpdate(chamberAt,MekanismBlocks.ENRICHMENT_CHAMBER.get().defaultBlockState())
                && level.getBlockEntity(chamberAt) instanceof TileEntityEnrichmentChamber,"cross_machine");
        chamber=(TileEntityEnrichmentChamber)level.getBlockEntity(chamberAt);
        var nativeSlots=chamber.getInventorySlots(null);
        var in=nativeSlots.stream().filter(InputInventorySlot.class::isInstance).toList();
        var out=nativeSlots.stream().filter(OutputInventorySlot.class::isInstance).toList();
        need(in.size()==1 && out.size()==1,"cross_slots");
        inputSlot=in.getFirst();outputSlot=out.getFirst();
        chamber.getEnergyContainer().setEnergy(chamber.getEnergyContainer().getMaxEnergy());
        need(level.setBlockAndUpdate(chestAt,Blocks.CHEST.defaultBlockState())
                && level.getBlockEntity(chestAt) instanceof ChestBlockEntity,"cross_chest");
        chest=(ChestBlockEntity)level.getBlockEntity(chestAt);
        need(body.getInventory().getItem(7).isEmpty()&&bag(raw)==0&&bag(product)==0,"cross_initial_supply");
        body.getInventory().setItem(7,new ItemStack(raw,8));
        scope=Map.of("pack_file",fixture.get("pack_file").getAsInt(),"world","craftai-p0-"+nonce,
                "actor",body.getUUID().toString(),"machine",chamberAt.toShortString(),
                "chest",chestAt.toShortString(),"generation",str(fixture,"variant")+"-active");
        lastEnergy=energy();lastInput=in();lastOutput=out();
        emit("initial",Map.of("source","native_game","machine_type","mekanism:enrichment_chamber",
                "actor_raw",bag(raw),"actor_input_item",id(raw),"actor_output",bag(product),
                "machine_input",in(),"machine_output",out(),"chest",stored(product),"energy",lastEnergy));
        initialized=true;System.out.println("P0_HOST same_body_and_save");
    }

    private Rule rule(ItemStack stack) {
        var recipes=level.getRecipeManager().getRecipesFor(MekanismRecipeType.ENRICHING.getRecipeType(),
                new SingleRecipeInput(stack),level);
        need(recipes.size()==1 && recipes.getFirst().value() instanceof BasicEnrichingRecipe,"cross_recipe_missing_or_ambiguous");
        var entry=recipes.getFirst();
        var recipe=(BasicEnrichingRecipe)entry.value();
        need(level.getRecipeManager().byKey(entry.id()).orElseThrow().value()==recipe,"cross_stale_recipe");
        int consume=Math.toIntExact(recipe.getInput().getNeededAmount(stack));
        need(consume>0,"cross_recipe_count");
        return new Rule(entry.id().toString(),consume,recipe.getOutput(stack).copy());
    }

    boolean tick() throws IOException {
        if(!initialized) { if(reload.isDone())init(); return false; }
        need(level.getBlockEntity(chamberAt)==chamber && level.getBlockEntity(chestAt)==chest
                && owner.containerMenu==owner.inventoryMenu,"cross_fixture_changed");
        // Corroborate native slot deltas on the logical server; get an output only from this tile.
        if(out()>lastOutput && pending==null) {
            int produced=out()-lastOutput, used=lastInput-in();
            need(used==expected.consume() && produced==expected.output().getCount()
                    && outputSlot.getStack().is(product) && lastEnergy>energy(),"cross_native_cycle_changed");
            emit("native_cycle",Map.of("source","machine_output","consumed",used,"produced",produced,
                    "item",id(product),"energy_used",lastEnergy-energy()));
        }
        dispatch.tick();
        if(pending!=null) {
            if(pending.call().isDone())advance();
            mirror();
            return false;
        }
        // Equal fixture-provided power in both legs; the actual machine still spends energy per tick.
        // Refill only after sampling existing native deltas, without touching ingredients or products.
        if(in()>0&&energy()<chamber.getEnergyContainer().getMaxEnergy()/2)
            chamber.getEnergyContainer().setEnergy(chamber.getEnergyContainer().getMaxEnergy());
        mirror();
        if(stored(product)==6 && out()==0 && in()==0 && bag(product)==0)return true;
        // Wait on native ticking, not on an additional provider turn, while a valid batch is in flight.
        if(chamber.getOperatingTicks()>0 || in()>=expected.consume()) {
            need(energy()>0,"cross_power");return false;
        }
        if(!offered) {
            need(step<7,"cross_model_limit");
            var snap=Map.of("id",step+1,"state",state(),"last_result",lastReply==null?new JsonObject():lastReply);
            writeAtomic(channel.resolve("request-"+(step+1)+".json"),snap);
            deadline=System.nanoTime()+40_000_000_000L;
            offered=true;return false;
        }
        need(System.nanoTime()<deadline,"cross_provider_deadline");
        var next=channel.resolve("response-"+(step+1)+".json");
        if(!Files.isRegularFile(next))return false;
        need(Files.size(next)<=512,"cross_response_size");
        var row=JsonParser.parseString(Files.readString(next)).getAsJsonObject();
        ++step;offered=false;
        need(row.keySet().equals(Set.of("id","action","item","count")) && row.get("id").getAsInt()==step,"cross_response_id");
        String op=str(row,"action"),call="call"+step;
        emit("provider_attempt", Map.of());
        emit("model_tool",Map.of("call",call,"op",op.equals("lookup")?"recipe_lookup":op));
        lastReply=new JsonObject();
        if(op.equals("inspect")) {
            emit("native_probe", Map.of("call",call));
            lastReply.addProperty("status","observed");
            return false;
        }
        if(op.equals("lookup")) {
            // Generic recipe read against the real live server, on the item's current exposed stack.
            if (!str(row,"item").equals(id(raw)) || bag(raw)<=0) {lastReply.addProperty("status","not_observed");return false;}
            var live=rule(new ItemStack(raw,bag(raw)));
            emit("native_probe",Map.of("call",call));
            var result=Map.of("source","live_recipe_manager","call",call,"type","mekanism:enriching",
                    "linked_input_tag",INPUT_TAG,"recipe",live.id(),"input_per",live.consume(),"output",id(live.output().getItem()),
                    "output_per",live.output().getCount());
            emit("exact_recipe",result);
            lastReply=JSON.toJsonTree(result).getAsJsonObject();
            return false;
        }
        String itemId=str(row,"item"); int count=row.get("count").getAsInt();
        need(count>=1 && count<=8 && Set.of("feed","take","put").contains(op),"cross_choice_arguments");
        if(op.equals("feed")) emit("commit",Map.of("call",call,"input",itemId,"quantity",count));
        Item wanted=op.equals("feed")?raw:product;
        if(!itemId.equals(id(wanted)) || (op.equals("feed")?bag(raw):op.equals("take")?out():bag(product))<count
                || (op.equals("put")&&stored(product)+count>6)) {
            lastReply.addProperty("status","not_available");return false;
        }
        var pos=op.equals("put")?chestAt:chamberAt;
        var choice=new Choice(op,call,wanted,count);
        pending=new Pending(choice,pos,0,bag(wanted),op.equals("put")?stored(product):op.equals("take")?out():in(),
                call("numen.gui.close","",null,null));
        return false;
    }

    private void advance() {
        var p=pending; var c=p.choice();
        var receipt=p.call().join();
        if(p.substep()==0) {
            var a=p.position();
            pending=advance(p,1,call("numen.use.block","{x="+a.getX()+",y="+a.getY()+",z="+a.getZ()+"}",Action.Kind.USE_BLOCK,a));
        } else if(p.substep()==1) {
            var slots=body.containerMenu.slots;
            boolean storage=c.op().equals("put");
            need(body.containerMenu.stillValid(body) && (storage
                    ? body.containerMenu instanceof ChestMenu cm && cm.getContainer()==chest
                    : body.containerMenu instanceof MekanismTileContainer<?> mc && mc.getTileEntity()==chamber),"cross_original_menu");
            var inventory=body.getInventory();
            int from=-1,to=-1;
            for(int i=0;i<slots.size();i++) {
                Slot s=slots.get(i);
                boolean mine=s.container==inventory;
                if(c.op().equals("take")) {
                    if(s instanceof InventoryContainerSlot x && x.getInventorySlot()==outputSlot) from=i;
                    if(mine && to<0 && (s.getItem().isEmpty() || s.getItem().is(c.item())))to=i;
                } else {
                    if(mine && s.getItem().is(c.item()) && s.getItem().getCount()>=c.count()) from=i;
                    if(storage?s.container==chest && to<0 && (s.getItem().isEmpty() || s.getItem().is(c.item()))
                            :s instanceof InventoryContainerSlot x && x.getInventorySlot()==inputSlot)to=i;
                }
            }
            need(from>=0 && to>=0 && slots.get(from).getItem().getCount()>=c.count(),"cross_move_slots");
            var perm=c.op().equals("take")?Action.Kind.TAKE:null;
            pending=advance(p,2,call("numen.gui.move",from+","+to+",{count="+c.count()+"}",perm,perm==null?null:chamberAt));
        } else {
            int now=c.op().equals("put")?stored(product):c.op().equals("take")?out():in();
            int sign=c.op().equals("take")?-1:1;
            need(now-p.storedBefore()==sign*c.count() && p.rawBefore()-bag(c.item())==sign*c.count(),"cross_native_move_delta");
            emit("native_"+c.op(),Map.of("item",id(c.item()),"qty",c.count(),"call",c.id(),"callback",receipt.callbackId()));
            lastReply.addProperty("status","confirmed");lastReply.addProperty("amount",c.count());
            pending=null;
        }
    }

    private CompletableFuture<P0NativeDispatch.Answer> call(String tool,String args,Action.Kind kind,BlockPos at) {
        return dispatch.call(tool,args,kind,at);
    }
    private Pending advance(Pending p,int stage,CompletableFuture<P0NativeDispatch.Answer> future) {
        return new Pending(p.choice(),p.position(),stage,p.rawBefore(),p.storedBefore(),future);
    }
    private void mirror() {lastInput=in();lastOutput=out();lastEnergy=energy();}
    private int in(){return inputSlot.getStack().getCount();}
    private int out(){return outputSlot.getStack().getCount();}
    private long energy(){return chamber.getEnergyContainer().getEnergy();}
    private int bag(Item thing){
        int n=0;for(int i=0;i<36;i++){var stack=body.getInventory().getItem(i);if(stack.is(thing))n+=stack.getCount();}return n;
    }
    private int stored(Item thing){
        int n=0;for(int i=0;i<chest.getContainerSize();i++){var stack=chest.getItem(i);if(stack.is(thing))n+=stack.getCount();}return n;
    }
    private Map<String,Object> state() {
        var shown=new LinkedHashMap<String,Object>();
        if (bag(raw)>0)shown.put(id(raw),bag(raw));
        if (bag(product)>0)shown.put(id(product),bag(product));
        var stack=outputSlot.getStack();
        return Map.of("machine","Mekanism Enrichment Chamber","energy",energy(),"bag",shown,"input",in(),
                "output",stack.isEmpty()?Map.of():Map.of(id(stack.getItem()),stack.getCount()),"chest",stored(product));
    }
    private void emit(String kind,Map<String,?> values){
        var row=new LinkedHashMap<String,Object>(values);
        row.put("k",kind);row.put("scope",scope);row.put("tick",level.getGameTime());
        events.add(row);
    }
    void write() throws IOException {
        writeAtomic(game.resolve("cross-pack-native.json"),Map.of("scope",scope,"events",events,"actor",body.getUUID().toString(),
                "chest",point(chestAt),"machine",point(chamberAt),"tick",level.getGameTime()));
    }
    private static List<Integer> point(BlockPos p){return List.of(p.getX(),p.getY(),p.getZ());}
    private static void writeAtomic(Path path,Object v) throws IOException {
        var tmp=path.resolveSibling(path.getFileName()+".tmp");
        Files.writeString(tmp,JSON.toJson(v),StandardOpenOption.CREATE_NEW,StandardOpenOption.WRITE);
        Files.move(tmp,path,StandardCopyOption.ATOMIC_MOVE);
    }
    private static void need(boolean b,String code){if(!b)throw new IllegalStateException(code);}
    private static String str(JsonObject j,String k){return j.get(k).getAsString();}
    private static Item registered(String id) {
        var key=ResourceLocation.parse(id);
        need(BuiltInRegistries.ITEM.containsKey(key),"cross_missing_item");
        return BuiltInRegistries.ITEM.get(key);
    }
    private static String id(Item item){return BuiltInRegistries.ITEM.getKey(item).toString();}
}
