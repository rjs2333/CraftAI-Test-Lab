package craftai.qa;

import com.google.gson.Gson;
import com.google.gson.JsonParser;
import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.nio.file.StandardCopyOption;
import java.util.Map;
import static craftai.qa.P0OneWorldHook.DeliveryAction;

/** In the live-model mode no delivery action runs without the corresponding real tool response. */
final class P0ModelGate {
    private static final Gson JSON = new Gson();
    private final Path lane;
    private int commands;
    private long deadline;
    private boolean offered;
    private String lastAccepted;

    P0ModelGate(Path lane){this.lane=lane;}

    boolean begin(int stock,int output,int bag,int feed) {
        if(commands!=0)throw new IllegalStateException("p0_model_submitted_twice");
        return accept("start",stock,output,bag,feed);
    }

    DeliveryAction select(DeliveryAction ready,int stock,int output,int bag,int feed) {
        if(commands<1 || commands>5)throw new IllegalStateException("p0_model_unexpected_act");
        String want=switch(ready){
            case TAKE_READY -> "take";
            case DEPOSIT -> "put";
            case FEED_FRESH -> "feed";
            default -> throw new IllegalStateException("p0_model_non_action");
        };
        return accept(want,stock,output,bag,feed)?ready:null;
    }

    boolean completed(){return commands==6;}

    boolean feedAuthorized(){return commands==4 && "feed".equals(lastAccepted);}

    private boolean accept(String want,int stock,int output,int bag,int feed) {
        int i=commands+1;
        var now=System.nanoTime();
        var call=lane.resolve("request-"+i+".json");
        var reply=lane.resolve("response-"+i+".json");
        try {
            if(!offered) {
                var staged=lane.resolve("request-"+i+".tmp");
                Files.writeString(staged,JSON.toJson(Map.of("id",i,"stock",stock,"ready_output",output,
                       "companion_stock",bag,"companion_feed",feed)),StandardOpenOption.CREATE_NEW,StandardOpenOption.WRITE);
                Files.move(staged,call,StandardCopyOption.ATOMIC_MOVE);
                deadline=now+38_000_000_000L;
                offered=true;
                return false;
            }
            if(now>deadline)throw new IllegalStateException("p0_model_deadline");
            if(!Files.isRegularFile(reply))return false;
            var result=JsonParser.parseString(Files.readString(reply)).getAsJsonObject();
            if(!result.keySet().equals(java.util.Set.of("id","tool","action")) ||
                    result.get("id").getAsInt()!=i ||
                    !result.get("tool").getAsString().equals("craftai_delivery") ||
                    !result.get("action").getAsString().equals(want))
                throw new IllegalStateException("p0_model_did_not_choose_applicable_tool");
            commands++;offered=false;lastAccepted=want;
            return true;
        } catch(IOException ex) {throw new UncheckedIOException("p0_model_io",ex);}
    }
}
