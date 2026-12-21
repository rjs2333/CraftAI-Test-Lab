package craftai.qa;

import com.dwinovo.numen.agent.script.ApiReply;
import com.dwinovo.numen.agent.script.JsonValues;
import com.dwinovo.numen.agent.script.ScriptCatalog;
import com.dwinovo.numen.agent.script.ScriptEngine;
import com.dwinovo.numen.agent.script.ScriptRun;
import com.dwinovo.numen.entity.NumenPlayer;
import com.dwinovo.numen.permission.Action;
import com.dwinovo.numen.permission.ConsentAnswer;
import com.dwinovo.numen.permission.ConsentDesk;
import com.dwinovo.numen.sdk.ApiRegistry;
import com.dwinovo.numen.sdk.Dispatcher;
import com.google.gson.JsonElement;
import java.util.Objects;
import java.util.concurrent.CompletableFuture;
import net.minecraft.client.server.IntegratedServer;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.server.level.ServerPlayer;

/**
 * The isolated fixture's owner-side driver. Native tools perform all game actions.
 * An allowance, if the original MineAI requests one, must be for the exact active action
 * on the exact fixture block, and uses that request's real owner-confirmation route.
 */
final class P0NativeDispatch {
    record Answer(JsonElement value, String callbackId, Long consentId) {}
    private final IntegratedServer server;
    private final ServerPlayer owner;
    private final NumenPlayer body;
    private final boolean bench;
    private int serial;
    private Active active;

    private static final class Active {
        final ScriptRun script;
        final String callId;
        final Action.Kind kind;
        final BlockPos target;
        final long deadline;
        final boolean projected;
        final CompletableFuture<Answer> result = new CompletableFuture<>();
        Long consent;

        Active(ScriptRun script,String callId,Action.Kind kind,BlockPos target,long deadline,boolean projected) {
            this.script=script;this.callId=callId;this.kind=kind;this.target=target;this.deadline=deadline;this.projected=projected;
        }
    }

    P0NativeDispatch(IntegratedServer server,ServerPlayer owner,NumenPlayer body) {
        this(server,owner,body,false);
    }

    P0NativeDispatch(IntegratedServer server,ServerPlayer owner,NumenPlayer body,boolean bench) {
        this.bench=bench;
        this.server=Objects.requireNonNull(server);
        this.owner=Objects.requireNonNull(owner);
        this.body=Objects.requireNonNull(body);
        scope();
    }

    private void scope() {
        var name=server.getWorldPath(net.minecraft.world.level.storage.LevelResource.ROOT).normalize().getFileName();
        check(server.isSameThread() && !server.isPublished() && !server.getWorldData().isAllowCommands()
                && name!=null && name.toString().matches("craftai-p0-[a-f0-9]{16}")
                && owner.serverLevel()==server.overworld() && body.serverLevel()==owner.serverLevel()
                && server.isSingleplayerOwner(owner.getGameProfile()) && body.resolveOwnerPlayer()==owner
                && server.getPlayerList().getPlayer(owner.getUUID())==owner, "scope");
    }

    CompletableFuture<Answer> call(String tool,String args,Action.Kind expected,BlockPos target) {
        String lua="local r = "+tool+"("+args+")\nreturn r";
        return program(tool,lua,expected,target);
    }

    CompletableFuture<Answer> program(String tool,String lua,Action.Kind expected,BlockPos target) {
        scope();
        check(active==null && ConsentDesk.of(body).pending()==null,"outstanding_request");
        check((expected==null)==(target==null),"missing_target");
        check(switch(tool) {
            case "workshop.delivery.submit", "workshop.delivery.status", "numen.gui.close",
                 "workshop.production.observe", "workshop.bag.gap" -> expected==null;
            case "numen.use.block", "workshop.delivery.feed", "workshop.delivery.advance" -> expected==Action.Kind.USE_BLOCK;
            case "workshop.delivery.take" -> expected==Action.Kind.TAKE;
            case "numen.gui.move" -> bench && (expected==null || expected==Action.Kind.TAKE);
            default -> false;
        },"wrong_tool");
        check(lua!=null&&lua.length()<=2400,"lua_program_size");
        String id="qa-p0-native-"+(++serial);
        var script=ScriptEngine.IN_USE.start(id,lua,ApiRegistry.catalog(ScriptCatalog.ModuleSource.NONE), unused->{});
        var a=new Active(script,id,expected,target,body.serverLevel().getGameTime()+160,!lua.endsWith("\nreturn r"));
        active=a;
        try {
            var start=script.start();
            check(start instanceof ScriptRun.Call,"lua_did_not_call");
            var call=(ScriptRun.Call)start;
            var invocation=Dispatcher.invocation(call);
            check(tool.equals(call.function()) && Dispatcher.runsOnServer(invocation),"wrong_server_target");
            Dispatcher.serve(invocation.function(),invocation.args(),body,id,raw->finish(a,raw));
        } catch(RuntimeException failure) {
            fail(a,failure);
        }
        return a.result;
    }

    void tick() {
        scope();
        var a=active;
        if(a==null)return;
        var now=body.serverLevel().getGameTime();
        if(now>a.deadline) {
            fail(a,new IllegalStateException("p0_native_dispatch_timeout"));
            return;
        }
        var pending=ConsentDesk.of(body).pending();
        if(pending==null)return;
        try {
            check(a.kind!=null && a.target!=null && a.consent==null && pending.companion().equals(body.getUUID())
                    && pending.expiresAtGameTime()>=now && pending.items().size()==1,"unexpected_consent");
            var needed=pending.items().getFirst();
            check(needed.kind()==a.kind && a.target.equals(needed.pos()),"unexpected_consent_action");
            var block=BuiltInRegistries.BLOCK.getKey(body.serverLevel().getBlockState(a.target).getBlock());
            // MineAI's native ConsentItem subject uses the target block path for TAKE and USE_BLOCK.
            // The actual authorized TAKE item is checked by the product's original bound action.
            check(block.getPath().equals(needed.subject()) && ("mekanism:enrichment_chamber".equals(block.toString())
                  || a.kind==Action.Kind.USE_BLOCK && "minecraft:chest".equals(block.toString())), "unexpected_consent_block");
            a.consent=pending.id(); // Record the original request before a synchronous native confirmation callback.
            var replied=ConsentDesk.reply(owner,body,pending.id(),ConsentAnswer.Decision.ALLOW_ONCE,"");
            check(replied==ConsentDesk.Reply.ANSWERED,"owner_confirmation_disagreed");
        } catch(RuntimeException failure) {
            fail(a,failure);
        }
    }

    private void finish(Active a,String raw) {
        if(active!=a)return; // A late callback cannot complete a different invocation.
        try {
            scope();
            var reply=ApiReply.parse(raw);
            check(reply.ok(),"native_reply_failed");
            var step=a.script.resume(ScriptRun.Result.ok(reply.value()));
            check(step instanceof ScriptRun.Done done && done.ok(),"lua_reply_failed");
            var value=JsonValues.toJson(((ScriptRun.Done)step).value());
            check(a.projected ? value.isJsonPrimitive() && value.getAsJsonPrimitive().isString() :
                  value.equals(JsonValues.toJson(reply.value())),"lua_reply_mismatch");
            active=null;
            a.script.close();
            a.result.complete(new Answer(value,a.callId,a.consent));
        } catch(RuntimeException failure) {
            fail(a,failure);
        }
    }
    private void fail(Active a,RuntimeException failure) {
        if(active!=a)return;
        active=null;
        a.script.close();
        a.result.completeExceptionally(failure);
    }
    private static void check(boolean ok,String reason) {
        if(!ok)throw new IllegalStateException("p0_native_dispatch_"+reason);
    }
}
