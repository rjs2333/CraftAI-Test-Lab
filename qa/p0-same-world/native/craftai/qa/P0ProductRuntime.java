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
    private String id, args;
    private BlockPos chest, machine;
    private JsonObject receipt;
    private long invalidAfter = -1;
    private int putCount;
    private final java.util.ArrayList<Map<String,Object>> actionProof = new java.util.ArrayList<>();

    public P0ProductRuntime(IntegratedServer server, ServerPlayer owner, NumenPlayer body) {
        this.server=server; this.owner=owner; this.body=body;
        this.wire=new P0NativeDispatch(server,owner,body);
        Permission.setMode(body,Mode.ASK);
    }

    @Override public void serverTick() { wire.tick(); }

    @Override public void beginDelivery(String naturalGoal,P0NativeScene scene) {
        need(this.scene==null && GOAL.equals(naturalGoal),"goal");
        this.scene=scene;chest=scene.sink();machine=scene.deliveryStation();
        id=identity("delivery:"+server.getWorldPath(LevelResource.ROOT).getFileName());
        args="'"+id+"',"+chest.getX()+","+chest.getY()+","+chest.getZ()+",'"+PRODUCT+"',8";
        var unbound=read("workshop.delivery.status");
        need("unavailable".equals(str(unbound,"state")) && qty(unbound,"quantity")==-1,"unbound_status");
        commitOwnerScope();
        receipt=read("workshop.delivery.submit");
        need("waiting_in_flight".equals(str(receipt,"state")) && qty(receipt,"quantity")==2
                && qty(receipt,"remaining")==6,"submit_box_2_and_in_flight");
        System.out.println("P0_HOST delivery_order_bound");
    }

    @Override public DeliveryAction nextDelivery() {
        long now=scene.tick();
        if(now<invalidAfter)return null; // Samples during an earned wait need not spin up Lua VMs every tick.
        receipt=read("workshop.delivery.status");
        int stock=qty(receipt,"quantity"), remaining=qty(receipt,"remaining");
        need(stock>=0 && remaining==Math.max(0,8-stock),"status_stock");
        if("completed".equals(str(receipt,"state"))) {
            need(stock==8 && "completion_readback".equals(str(receipt,"reason")) && inventory(PRODUCT)==0,"finish_status");
            if(body.containerMenu!=body.inventoryMenu) {
                var closed=wire.call("numen.gui.close","",null,null);
                need(closed.isDone(),"final_menu_close_pending");
                closed.join();
                need(body.containerMenu==body.inventoryMenu,"final_menu_open");
            }
            return DeliveryAction.GOAL_MET;
        }
        if(inventory(PRODUCT)>0) {
            need(inventory(PRODUCT)==2 && (stock==4 || stock==6),"hold_to_deposit");
            return DeliveryAction.DEPOSIT;
        }
        var evidence = P0ObservationWitness.dispatch(body,"workshop.production.observe",
                machine.getX()+","+machine.getY()+","+machine.getZ()+","+chest.getX()+","+chest.getY()+","+chest.getZ()+",'"+PRODUCT+"'",now);
        need("observed".equals(str(evidence,"status")) && qty(evidence,"delivery_quantity")==stock,"same_stock");
        var output=evidence.getAsJsonObject("output");
        var input=evidence.getAsJsonObject("input");
        if(qty(output,"quantity")==2&&PRODUCT.equals(str(output,"item")))return DeliveryAction.TAKE_READY;
        if("progress_recorded".equals(str(evidence,"batch_state"))) {
            invalidAfter=now+4;
            return DeliveryAction.WAIT;
        }
        if(stock==6 && qty(input,"quantity")==0 && qty(output,"quantity")==0
                && "no_progress_recorded".equals(str(evidence,"batch_state")) && inventory(FEED)==1)
            return DeliveryAction.FEED_FRESH;
        throw new IllegalStateException("p0_runtime_unproven_next_step");
    }

    @Override public CompletableFuture<Completion> takeFromNativeMachine() {
        return open(machine).thenCompose(ignored->wire.call("workshop.delivery.take",args,Action.Kind.TAKE,machine))
                .thenApply(response->movement(response,DeliveryAction.TAKE_READY,"taken",2,2,0,0,2));
    }
    @Override public CompletableFuture<Completion> feedNativeMachine() {
        return open(machine).thenCompose(ignored->wire.call("workshop.delivery.feed",args,Action.Kind.USE_BLOCK,machine))
                .thenApply(response->movement(response,DeliveryAction.FEED_FRESH,"fed",1,0,1,1,0));
    }
    @Override public CompletableFuture<Completion> putIntoNativeChest() {
        int before=qty(receipt,"quantity");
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
