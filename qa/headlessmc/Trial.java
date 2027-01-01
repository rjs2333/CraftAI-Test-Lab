package ourscraft.trial;

import com.dwinovo.numen.entity.NumenPlayer;
import com.dwinovo.numen.mcp.server.McpMode;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.concurrent.CompletableFuture;
import net.minecraft.client.Minecraft;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.Items;
import net.minecraft.world.level.block.Blocks;

/** Adapter for the product's CompanionSetup in an empty HeadlessMC test world. */
public final class Trial {
    private static NumenPlayer fish;
    private static int phase;
    private static int ticks;
    private static CompletableFuture<Void> pending;
    private static final Path root = Minecraft.getInstance().gameDirectory.toPath();

    static void check(boolean ok, String reason) {
        if (!ok) throw new IllegalStateException(reason);
    }

    static void log(String text) {
        System.out.println("ATM10 trial: " + text);
    }

    static void command(ServerPlayer owner, String sub) throws Exception {
        var source = owner.createCommandSourceStack();
        check(source.getServer().getCommands().getDispatcher().execute("craftai " + sub, source) > 0,
                "companion selection failed");
    }

    // Do not block the render thread: the integrated server must keep processing Lua calls.
    public static boolean ready() throws Exception {
        if (phase == 6) return true;
        if (Files.exists(root.resolve("trial.failed"))) throw new IllegalStateException("probe failed");
        check(++ticks < 3600, "trial timed out at " + phase);
        if (pending != null) {
            if (!pending.isDone()) return false;
            pending.join();
            pending = null;
            phase++;
            ticks = 0;
        }
        var mc = Minecraft.getInstance();
        var server = mc.getSingleplayerServer();
        switch (phase) {
            case 0 -> {
                if (ticks < 80) return false;
                pending = server.submit(() -> {
                    var owner = server.getPlayerList().getPlayers().getFirst();
                    var level = owner.serverLevel();
                    var site = owner.blockPosition().above(5);
                    for (int x=-4; x<=4; x++) for (int z=-3; z<=3; z++) {
                        level.setBlockAndUpdate(site.offset(x,-1,z), Blocks.SMOOTH_STONE.defaultBlockState());
                        for (int y=0; y<=2; y++) level.setBlockAndUpdate(site.offset(x,y,z), Blocks.AIR.defaultBlockState());
                    }
                    owner.teleportTo(site.getX()+.5,site.getY(),site.getZ()+.5);
                    try {
                        fish = CompanionSetup.prepare(owner, site.south(2), false);
                    } catch (Exception e) { throw new IllegalStateException(e); }
                    stock(5);
                    return null;
                });
            }
            case 1 -> {
                if (ticks < 25) return false;
                pending = server.submit(() -> {
                    try {
                        CompanionSetup.connect(server.getPlayerList().getPlayers().getFirst(), fish);
                    } catch (Exception e) { throw new IllegalStateException(e); }
                    return null;
                });
            }
            case 2 -> {
                CompanionSetup.enableLoopback();
                Files.createFile(root.resolve("trial.ready"));
                phase++;
            }
            case 3 -> {
                if (Files.exists(root.resolve("trial.first"))) pending = server.submit(() -> stock(12));
            }
            case 4 -> {
                Files.createFile(root.resolve("trial.changed"));
                phase++;
            }
            case 5 -> {
                if (!Files.exists(root.resolve("trial.done"))) return false;
                check(McpMode.instance().setEnabled(false), "loopback did not stop");
                Files.createFile(root.resolve("trial.closed"));
                phase++;
            }
        }
        return false;
    }

    private static void stock(int amount) {
        var bag = fish.getInventory();
        bag.setItem(4, new ItemStack(Items.IRON_INGOT, amount));
        check(bag.countItem(Items.IRON_INGOT) == amount, "unexpected companion stock");
    }
}
