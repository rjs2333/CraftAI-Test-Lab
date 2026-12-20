package longlong.worksite;

import com.dwinovo.numen.entity.NumenPlayer;
import java.util.List;
import net.minecraft.core.BlockPos;

/** Only overlaid in the isolated QA checkout. Delegates to the production read policy, without exposing data or Lua. */
public final class LocatorFixturePolicyProbe {
    private LocatorFixturePolicyProbe() {}

    public static boolean allows(NumenPlayer companion, BlockPos at, String block) {
        var grant = Observer.authorized(companion);
        if (grant == null) return false;
        var owner = companion.resolveOwnerPlayer();
        var world = companion.serverLevel();
        var site = new Policy.Site(new Policy.Cell(at.getX(), at.getY(), at.getZ()), Policy.Kind.STATION, block);
        return grant.scope().approved().equals(List.of(site)) && owner != null
                && world.getWorldBorder().isWithinBounds(at) && world.hasChunkAt(at)
                && world.mayInteract(owner, at) && world.mayInteract(companion, at);
    }
}
