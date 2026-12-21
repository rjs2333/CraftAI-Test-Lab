package craftai.qa;

import com.dwinovo.numen.entity.NumenPlayer;
import java.io.IOException;
import java.nio.file.Path;
import java.util.Objects;
import net.minecraft.client.server.IntegratedServer;
import net.minecraft.core.BlockPos;
import net.minecraft.server.level.ServerPlayer;

/** Single-player one-launch host extension; the existing client owner retains save/quit. */
public final class P0WorkshopTail {
    private final Path bundle;
    private final P0OneWorldHook hook;
    private boolean written;

    /** Existing host calls once, after new flat world arm and true MineAI owner/companion binding. */
    public P0WorkshopTail(IntegratedServer server,ServerPlayer owner,NumenPlayer companion,
                          String nonce,BlockPos origin,Path bundle,P0OneWorldHook.Runtime runtime) {
        this.bundle=Objects.requireNonNull(bundle);
        this.hook=new P0OneWorldHook(new P0NativeScene(server,owner,companion,nonce,origin),runtime);
    }

    java.util.Map<String,Object> failureState() { return hook.failureState(); }

    /** Host calls from its existing server Post handler. True permits its existing save and quit. */
    public boolean serverPost() throws IOException {
        if(!written&&hook.onServerTick()){
            hook.writeLiveBundle(bundle);
            written=true;
        }
        return written;
    }
}
