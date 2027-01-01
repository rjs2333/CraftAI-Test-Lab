package me.earth.mc_runtime_test;

import java.io.File;
import java.util.function.Consumer;

/** CI-only tickHook extension. NeoForge supplies the mapped game classes at runtime. */
final class FrameTest {
    private static int ticks;
    private static Object inventory;
    private static volatile int written;
    private static boolean finished;

    static boolean ready() {
        try {
            return step();
        } catch (ReflectiveOperationException e) {
            throw new IllegalStateException("Cannot exercise the 1.21.1 client", e);
        }
    }

    private static boolean step() throws ReflectiveOperationException {
        if (finished) return true;
        Class<?> minecraft = Class.forName("net.minecraft.client.Minecraft");
        Object mc = minecraft.getMethod("getInstance").invoke(null);
        Object player = minecraft.getField("player").get(mc);
        Object screen = minecraft.getField("screen").get(mc);
        if (player == null || minecraft.getField("level").get(mc) == null) return true;
        if (minecraft.getMethod("getOverlay").invoke(mc) != null) return false;
        if (inventory == null && screen != null) return true;
        if (inventory != null && screen != inventory) {
            throw new IllegalStateException("Inventory did not stay open");
        }

        // Give software rendering time to draw the terrain, then exercise the real inventory UI.
        if (ticks == 0 && new File((File) minecraft.getField("gameDirectory").get(mc), "trial.enabled").exists()
                && !(boolean) Class.forName("ourscraft.trial.Trial").getMethod("ready").invoke(null)) return false;
        ticks++;
        if (ticks == 400) {
            capture(mc, "world.png");
        } else if (ticks >= 460 && inventory == null && written == 1) {
            ticks = 460;
            Class<?> view = Class.forName("net.minecraft.client.gui.screens.inventory.InventoryScreen");
            inventory = view.getConstructor(Class.forName("net.minecraft.world.entity.player.Player"))
                    .newInstance(player);
            minecraft.getMethod("setScreen", Class.forName("net.minecraft.client.gui.screens.Screen"))
                    .invoke(mc, inventory);
        } else if (ticks == 560 && inventory != null) {
            capture(mc, "inventory.png");
        } else if (ticks >= 600 && written == 2) {
            inventory.getClass().getMethod("onClose").invoke(inventory);
            if (minecraft.getField("screen").get(mc) != null) {
                throw new IllegalStateException("Inventory did not close");
            }
            finished = true;
            return true; // Let the upstream chunk, shutdown and disconnect logic finish.
        } else if (ticks >= 800) {
            throw new IllegalStateException("Screenshots not completed");
        }
        return false;
    }

    private static void capture(Object mc, String name) throws ReflectiveOperationException {
        Class<?> minecraft = mc.getClass();
        File game = (File) minecraft.getField("gameDirectory").get(mc);
        Object target = minecraft.getMethod("getMainRenderTarget").invoke(mc);
        Class<?> renderTarget = Class.forName("com.mojang.blaze3d.pipeline.RenderTarget");
        Consumer<Object> done = message -> {
            if (new File(game, "screenshots/" + name).isFile()) written++;
        };
        Class.forName("net.minecraft.client.Screenshot")
                .getMethod("grab", File.class, String.class, renderTarget, Consumer.class)
                .invoke(null, game, name, target, done);
    }
}
