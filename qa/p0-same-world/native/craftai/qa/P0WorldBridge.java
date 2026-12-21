package craftai.qa;

import com.dwinovo.numen.permission.Action;
import com.google.gson.Gson;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.StandardOpenOption;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.regex.Pattern;
import net.minecraft.core.BlockPos;

/** An isolated transport only: execute the checked-out World's own Lua through the original dispatcher. */
final class P0WorldBridge {
    private final Path lane;
    private final P0NativeDispatch wire;
    private final BlockPos chest,machine;
    private final String order;
    private CompletableFuture<JsonObject> pending;
    private int calls,lua;
    private long deadline;
    private boolean processing;
    private static final Gson JSON=new Gson();
    private static final Pattern TOOL=Pattern.compile("^[^\n]{0,120}?(workshop\\.(?:delivery\\.(?:submit|status|take|feed|advance)|production\\.observe|bag\\.gap)|numen\\.(?:gui\\.close|use\\.block))\\(");

    P0WorldBridge(Path lane,P0NativeDispatch wire,BlockPos chest,BlockPos machine,String order,Map<String,Object> scope) {
        this.lane=lane;this.wire=wire;this.chest=chest;this.machine=machine;this.order=order;
        save("context.json",scope);
    }

    CompletableFuture<JsonObject> call(String action) {
        need(pending==null&&!processing,"unsettled");
        calls++;deadline=System.nanoTime()+55_000_000_000L;
        pending=new CompletableFuture<>();
        save("world-"+calls+".json",Map.of("index",calls,"action",action));
        return pending;
    }

    void tick() {
        if(pending!=null){
            need(System.nanoTime()<deadline,"deadline");
            var result=read("world-r-"+calls+".json",4096);
            if(result!=null) {
                need(!processing&&result.get("index").getAsInt()==calls&&result.get("ok").getAsBoolean(),"world_result");
                var completed=pending;
                pending=null;
                completed.complete(result);
            }
        }
        if(processing)return;
        var src=read("lua-"+(lua+1)+".json",4096);
        if(src==null)return;
        need(pending!=null&&src.get("index").getAsInt()==lua+1,"lua_without_world_request");
        String script=src.get("lua").getAsString();
        var head=TOOL.matcher(script);
        need(head.find(),"program_not_native");
        String tool=head.group(1);
        if(tool.startsWith("workshop.delivery."))need(script.contains("\""+order+"\""),"other_order");
        Action.Kind kind=null;
        BlockPos at=null;
        switch(tool) {
            case "numen.use.block" -> {
                if(script.contains(open(chest)))at=chest;
                else if(script.contains(open(machine)))at=machine;
                else throw new IllegalStateException("p0_world_menu_target");
                kind=Action.Kind.USE_BLOCK;
            }
            case "workshop.delivery.take" -> {kind=Action.Kind.TAKE;at=machine;}
            case "workshop.delivery.feed" -> {kind=Action.Kind.USE_BLOCK;at=machine;}
            case "workshop.delivery.advance" -> {kind=Action.Kind.USE_BLOCK;at=chest;}
        }
        final int id=++lua;
        processing=true;
        wire.program(tool,script,kind,at).whenComplete((answer,error)->{
            processing=false;
            if(error!=null){
                save("lua-r-"+id+".json",Map.of("index",id,"ok",false));
                return;
            }
            save("lua-r-"+id+".json",Map.of("index",id,"ok",true,
                    "receipt",answer.value().getAsString(),"callback",answer.callbackId(),
                    "owner_replied",answer.consentId()!=null));
        });
    }
    private static String open(BlockPos p){return "{x="+p.getX()+",y="+p.getY()+",z="+p.getZ()+"}";}
    private JsonObject read(String name,int size){
        var file=lane.resolve(name);
        try {
            if(!Files.isRegularFile(file))return null;
            need(!Files.isSymbolicLink(file)&&Files.size(file)<=size,"wire_size");
            return JsonParser.parseString(Files.readString(file)).getAsJsonObject();
        }catch(IOException e){throw new UncheckedIOException("p0_world_wire_read",e);}
    }
    private void save(String name,Map<String,?> data){
        try {
            var f=lane.resolve(name+".next");
            Files.writeString(f,JSON.toJson(data),StandardOpenOption.CREATE_NEW,StandardOpenOption.WRITE);
            Files.move(f,lane.resolve(name),StandardCopyOption.ATOMIC_MOVE);
        }catch(IOException e){throw new UncheckedIOException("p0_world_wire_write",e);}
    }
    private static void need(boolean ok,String reason){
        if(!ok)throw new IllegalStateException("p0_world_"+reason);
    }
}
