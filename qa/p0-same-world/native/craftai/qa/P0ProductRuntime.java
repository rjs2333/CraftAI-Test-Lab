package craftai.qa;

import com.dwinovo.numen.core.act.MenuOrigin;
import com.dwinovo.numen.entity.NumenPlayer;
import com.dwinovo.numen.permission.Action;
import com.dwinovo.numen.permission.Mode;
import com.dwinovo.numen.permission.Permission;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.StandardOpenOption;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import net.minecraft.client.server.IntegratedServer;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.level.storage.LevelResource;
import static craftai.qa.P0OneWorldHook.*;

/** Deterministic QA driver for the merged, real delivery Lua API, not a replacement product or model. */
public final class P0ProductRuntime implements P0OneWorldHook.Runtime {
    private static final String PRODUCT="mekanism:dust_iron";
    private static final String FEED="minecraft:iron_ore";
    private final IntegratedServer server;
    private final ServerPlayer owner;
    private final NumenPlayer body;
    private final P0NativeDispatch wire;
    private P0NativeScene scene;
    private P0ModelGate model;
    private Path worldLane;
    private P0WorldBridge world;
    private CompletableFuture<JsonObject> worldStart;
    private String id, args;
    private BlockPos chest, machine;
    private JsonObject receipt;
    private long invalidAfter = -1;
    private int putCount;
    private long freshFeedReceiptTick=-1;
    private boolean freshFeedRequested;
    private final java.util.ArrayList<Map<String,Object>> actionProof = new java.util.ArrayList<>();

    public P0ProductRuntime(IntegratedServer server, ServerPlayer owner, NumenPlayer body) {
        this.server=server; this.owner=owner; this.body=body;
        this.wire=new P0NativeDispatch(server,owner,body);
        Permission.setMode(body,Mode.ASK);
    }

    public void installModelGate(java.nio.file.Path lane) {
        need(scene==null && model==null,"install_model_gate");model=new P0ModelGate(lane);
    }

    public void installWorldLane(Path lane) {
        need(scene==null&&model!=null&&worldLane==null,"install_world_lane");
        worldLane=lane;
    }
    @Override public void serverTick() {
        wire.tick();
        if(world!=null)world.tick();
    }

    @Override public void beginDelivery(String naturalGoal,P0NativeScene scene) {
        need(this.scene==null && GOAL.equals(naturalGoal),"goal");
        this.scene=scene;chest=scene.sink();machine=scene.deliveryStation();
        if(worldLane==null)id=identity("delivery:"+server.getWorldPath(LevelResource.ROOT).getFileName());
        else id=identity(new com.google.gson.Gson().toJson(List.of(worldScope(),1)));
        args="'"+id+"',"+chest.getX()+","+chest.getY()+","+chest.getZ()+",'"+PRODUCT+"',8";
        var unbound=read("workshop.delivery.status");
        need("unavailable".equals(str(unbound,"state")) && qty(unbound,"quantity")==-1,"unbound_status");
        commitOwnerScope();
        if(model==null)submitOrder(false);
    }

    private List<String> worldScope() {
        var name=server.getWorldPath(LevelResource.ROOT).getFileName().toString();
        return List.of(name,owner.getUUID().toString(),body.getUUID().toString(),
                body.serverLevel().dimension().location().toString(),name);
    }

    private void armWorld() {
        var scope=worldScope();
        owner.lookAt(net.minecraft.commands.arguments.EntityAnchorArgument.Anchor.EYES,
                net.minecraft.world.phys.Vec3.atCenterOf(chest));
        var aimed=owner.pick(6,1.0F,false);
        need(aimed instanceof net.minecraft.world.phys.BlockHitResult hit
                && hit.getType()==net.minecraft.world.phys.HitResult.Type.BLOCK
                && hit.getBlockPos().equals(chest),"world_live_aim");
        world=new P0WorldBridge(worldLane,wire,chest,machine,id,Map.ofEntries(
                Map.entry("world",scope.get(0)),Map.entry("owner",scope.get(1)),Map.entry("companion",scope.get(2)),
                Map.entry("dimension",scope.get(3)),Map.entry("session",scope.get(4)),Map.entry("chest",xyz(chest)),
                Map.entry("machine",xyz(machine)),Map.entry("order",id),Map.entry("goal",GOAL),
                Map.entry("tick",scene.tick()),Map.entry("owner_pos",List.of(owner.getX(),owner.getY(),owner.getZ()))));
    }

    @Override public DeliveryAction nextDelivery() {
        long now=scene.tick();
        if(now<invalidAfter)return null; // Samples during an earned wait need not spin up Lua VMs every tick.
        if(model!=null&&receipt==null) {
            if(worldStart!=null){
                if(!worldStart.isDone())return null;
                var checked=worldStart.join();
                need("start".equals(str(checked,"action"))&&id.equals(str(checked,"order")),"world_submitted_order");
                receipt=read("workshop.delivery.status");
                need(qty(receipt,"quantity")==2,"world_submit_stock");
                System.out.println("P0_HOST delivery_order_bound");
                return DeliveryAction.WAIT;
            }
            var proof=observe(now);
            need(qty(proof,"delivery_quantity")==2,"start_stock");
            if(!model.begin(2,qty(proof.getAsJsonObject("output"),"quantity"),inventory(PRODUCT),inventory(FEED))) {
                invalidAfter=now+4;
                return null;
            }
            if(worldLane!=null){
                armWorld();
                worldStart=world.call("start");
                return null;
            }
            submitOrder(true);
            return DeliveryAction.WAIT;
        }
        receipt=read("workshop.delivery.status");
        int stock=qty(receipt,"quantity"), remaining=qty(receipt,"remaining");
        need(stock>=0 && remaining==Math.max(0,8-stock),"status_stock");
        if("completed".equals(str(receipt,"state"))) {
            need(stock==8 && "completion_readback".equals(str(receipt,"reason")) && inventory(PRODUCT)==0
                    && (model==null||model.completed()),"finish_status");
            if(body.containerMenu!=body.inventoryMenu) {
                var closed=wire.call("numen.gui.close","",null,null);
                need(closed.isDone(),"final_menu_close_pending");
                closed.join();
                need(body.containerMenu==body.inventoryMenu,"final_menu_open");
            }
            return DeliveryAction.GOAL_MET;
        }
        var evidence = observe(now);
        need("observed".equals(str(evidence,"status")) && qty(evidence,"delivery_quantity")==stock,"same_stock");
        var output=evidence.getAsJsonObject("output");
        var input=evidence.getAsJsonObject("input");
        int ready=qty(output,"quantity"), carrying=inventory(PRODUCT), feed=inventory(FEED);
        if(carrying>0) {
            need(carrying==2 && (stock==4 || stock==6),"hold_to_deposit");
            return select(DeliveryAction.DEPOSIT,stock,ready,carrying,feed);
        }
        if(ready==2&&PRODUCT.equals(str(output,"item")))
            return select(DeliveryAction.TAKE_READY,stock,ready,carrying,feed);
        if("progress_recorded".equals(str(evidence,"batch_state"))) {
            invalidAfter=now+4;
            return DeliveryAction.WAIT;
        }
        // Tick immediately after a proven input transfer can still have zero recorded
        // progress. Wait briefly only while that exact newly placed ingredient remains.
        if(freshFeedReceiptTick>=0 && now-freshFeedReceiptTick<=80 && stock==6
                && qty(input,"quantity")==1 && FEED.equals(str(input,"item"))
                && ready==0 && carrying==0 && feed==0) {
            invalidAfter=now+4;
            return DeliveryAction.WAIT;
        }
        if(freshFeedReceiptTick<0 && stock==6 && qty(input,"quantity")==0 && ready==0
                && "no_progress_recorded".equals(str(evidence,"batch_state")) && feed==1)
            return select(DeliveryAction.FEED_FRESH,stock,ready,carrying,feed);
        throw new IllegalStateException("p0_runtime_unproven_next_step");
    }

    private JsonObject observe(long tick) {
        return P0ObservationWitness.dispatch(body,"workshop.production.observe",
                machine.getX()+","+machine.getY()+","+machine.getZ()+","+chest.getX()+","+chest.getY()+","+chest.getZ()+",'"+PRODUCT+"'",tick);
    }
    private void submitOrder(boolean mayAlreadyHaveFinished) {
        receipt=read("workshop.delivery.submit");
        need((mayAlreadyHaveFinished || "waiting_in_flight".equals(str(receipt,"state"))) && qty(receipt,"quantity")==2
                && qty(receipt,"remaining")==6,"submit_box_2_and_in_flight");
        System.out.println("P0_HOST delivery_order_bound");
    }

    private DeliveryAction select(DeliveryAction action,int stock,int ready,int carrying,int feed) {
        if(model==null)return action;
        var choice=model.select(action,stock,ready,carrying,feed);
        if(choice==null)invalidAfter=scene.tick()+4;
        return choice;
    }

    @Override public CompletableFuture<Completion> takeFromNativeMachine() {
        if(world!=null)return actualWorld("take",DeliveryAction.TAKE_READY,"taken",2);
        return open(machine).thenCompose(ignored->wire.call("workshop.delivery.take",args,Action.Kind.TAKE,machine))
                .thenApply(response->movement(response,DeliveryAction.TAKE_READY,"taken",2,2,0,0,2));
    }
    @Override public CompletableFuture<Completion> feedNativeMachine() {
        need(!freshFeedRequested && (model==null || model.feedAuthorized()),"fresh_feed_choice_missing");
        freshFeedRequested=true;
        var pending=world!=null ? actualWorld("feed",DeliveryAction.FEED_FRESH,"fed",1)
                : open(machine).thenCompose(ignored->wire.call("workshop.delivery.feed",args,Action.Kind.USE_BLOCK,machine))
                .thenApply(response->movement(response,DeliveryAction.FEED_FRESH,"fed",1,0,1,1,0));
        return pending.thenApply(receipt->{
            freshFeedReceiptTick=scene.tick();
            return receipt;
        });
    }
    @Override public CompletableFuture<Completion> putIntoNativeChest() {
        int before=qty(receipt,"quantity");
        if(world!=null)return actualWorld("put",DeliveryAction.DEPOSIT,before==4?"blocked":"completed",before+2);
        need((putCount==0&&before==4)||(putCount==1&&before==6),"ordered_deposit");
        String move=identity(id+":deposit:"+ (++putCount));
        return open(chest).thenCompose(ignored->
            wire.call("workshop.delivery.advance",args+",'"+move+"'",Action.Kind.USE_BLOCK,chest))
            .thenApply(response->{
                var row=order(response);
                int after=qty(row,"quantity");
                need(after-before==2 && qty(row,"remaining")==8-after
                        && (after==6 && "single_deposit_done".equals(str(row,"reason"))
                          || after==8 && "completion_readback".equals(str(row,"reason")) && "completed".equals(str(row,"state"))),
                        "deposit_native_readback");
                return complete(response,DeliveryAction.DEPOSIT);
            });
    }

    private CompletableFuture<Completion> actualWorld(String tool,DeliveryAction action,String state,int number) {
        return world.call(tool).thenApply(answer->{
            need(tool.equals(str(answer,"action"))&&id.equals(str(answer,"order"))&&
                    state.equals(str(answer,"status"))&&qty(answer,"quantity")==number,"world_movement_receipt");
            if(action==DeliveryAction.DEPOSIT)need(qty(answer,"moved")==2,"world_deposit_delta");
            String cb=str(answer,"callback");
            need(cb.matches("qa-p0-native-[1-9][0-9]*"),"world_native_callback");
            actionProof.add(Map.of("action",action.name(),"callback",cb,"native_owner_replied",answer.get("owner_replied").getAsBoolean(),
                    "state",state,"quantity",number,"tick",scene.tick()));
            invalidAfter=-1;
            return new Completion(action,true,cb);
        });
    }

    private Completion movement(P0NativeDispatch.Answer response,DeliveryAction action,String state,
                                int count,int beforeSlot,int afterSlot,int beforeBag,int afterBag) {
        var r=response.value().getAsJsonObject();
        need(state.equals(str(r,"status")) && r.get("issued").getAsBoolean()
                && r.get("tick").getAsLong()==scene.tick() && qty(r,"quantity")==count
                && qty(r,"slot_before")==beforeSlot && qty(r,"slot_after")==afterSlot
                && qty(r,"bag_before")==beforeBag && qty(r,"bag_after")==afterBag,
                "native_"+state+"_readback");
        return complete(response,action);
    }
    private Completion complete(P0NativeDispatch.Answer response,DeliveryAction action) {
        invalidAfter=-1;
        var r=response.value().getAsJsonObject();
        actionProof.add(Map.of("action",action.name(),"callback",response.callbackId(),
                "native_owner_replied",response.consentId()!=null,
                "state",str(r,action==DeliveryAction.DEPOSIT?"state":"status"),
                "quantity",qty(r,"quantity"),"tick",scene.tick()));
        return new Completion(action,true,response.callbackId());
    }

    private CompletableFuture<P0NativeDispatch.Answer> open(BlockPos at) {
        if(MenuOrigin.known(body)&&at.equals(MenuOrigin.block(body))&&body.containerMenu.stillValid(body))
            return CompletableFuture.completedFuture(null);
        var argument="{x="+at.getX()+",y="+at.getY()+",z="+at.getZ()+"}";
        CompletableFuture<P0NativeDispatch.Answer> closed = body.containerMenu==body.inventoryMenu
                ? CompletableFuture.completedFuture(null) : wire.call("numen.gui.close","",null,null);
        return closed.thenCompose(ignored->{
            need(body.containerMenu==body.inventoryMenu,"close_before_new_menu");
            return wire.call("numen.use.block",argument,Action.Kind.USE_BLOCK,at);
        }).thenApply(response->{
            need(body.containerMenu!=body.inventoryMenu && body.containerMenu.stillValid(body)
                    && MenuOrigin.known(body) && at.equals(MenuOrigin.block(body)),"original_menu");
            return response;
        });
    }

    private JsonObject read(String tool) {
        var reply=wire.call(tool,args,null,null);
        need(reply.isDone(),"expected_sync_read");
        var value=reply.join().value().getAsJsonObject();
        need(id.equals(str(value,"id")),"same_order");
        return value;
    }
    private JsonObject order(P0NativeDispatch.Answer call) {
        var row=call.value().getAsJsonObject();
        need(id.equals(str(row,"id")) && PRODUCT.equals(str(row,"item_id")),"same_product_order");
        return row;
    }
    private int inventory(String item) {
        var slots=body.getInventory();
        int total=0;
        for(int i=0;i<slots.getContainerSize();i++) {
            var stack=slots.getItem(i);
            if(!stack.isEmpty() && item.equals(BuiltInRegistries.ITEM.getKey(stack.getItem()).toString()))
                total+=stack.getCount();
        }
        return total;
    }
    private void commitOwnerScope() {
        var root=server.getWorldPath(LevelResource.ROOT).resolve("serverconfig");
        var target=root.resolve("worksite-observer.json");
        var staged=root.resolve("p0-owner-delivery.next");
        try {
            var original=JsonParser.parseString(Files.readString(target)).getAsJsonObject();
            need(!original.has("delivery_lane") && owner.getUUID().toString().equals(str(original,"owner")),"owner_policy");
            var binding=Map.of("companion",body.getUUID().toString(),"chest",xyz(chest),"machine",xyz(machine),
                    "item",PRODUCT,"feed",FEED,"order_id",id,"target",8);
            original.add("delivery_lane",new com.google.gson.Gson().toJsonTree(binding));
            if(worldLane!=null)original.addProperty("bag_ledger_enabled",true);
            Files.writeString(staged,original.toString(),StandardOpenOption.CREATE_NEW,StandardOpenOption.WRITE);
            Files.move(staged,target,StandardCopyOption.ATOMIC_MOVE,StandardCopyOption.REPLACE_EXISTING);
        } catch(IOException failed) {
            throw new UncheckedIOException("p0_runtime_owner_policy",failed);
        }
    }
    public void writeActionProof(java.nio.file.Path out) throws IOException {
        need(actionProof.size()==5,"action_proof_length");
        Files.writeString(out,new com.google.gson.Gson().toJson(actionProof),
                StandardOpenOption.CREATE_NEW,StandardOpenOption.WRITE);
    }
    private static List<Integer> xyz(BlockPos at) { return List.of(at.getX(),at.getY(),at.getZ()); }
    private static int qty(JsonObject r,String key){return r.get(key).getAsBigDecimal().intValueExact();}
    private static String str(JsonObject r,String key){return r.get(key).getAsString();}
    private static void need(boolean ok,String code){if(!ok)throw new IllegalStateException("p0_runtime_"+code);}
    private static String identity(String value) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException absent) {
            throw new IllegalStateException("p0_runtime_sha256",absent);
        }
    }
}
