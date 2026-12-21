package craftai.qa;

import com.dwinovo.numen.client.agent.ClientNumenLookup;
import com.dwinovo.numen.entity.Companions;
import com.dwinovo.numen.entity.NumenPlayer;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.UUID;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.screens.TitleScreen;
import net.minecraft.client.server.IntegratedServer;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.Registries;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.Difficulty;
import net.minecraft.world.level.GameRules;
import net.minecraft.world.level.GameType;
import net.minecraft.world.level.LevelSettings;
import net.minecraft.world.level.WorldDataConfiguration;
import net.minecraft.world.level.levelgen.WorldOptions;
import net.minecraft.world.level.levelgen.presets.WorldPresets;
import net.minecraft.world.level.storage.LevelResource;
import net.minecraft.world.phys.Vec3;
import net.neoforged.fml.ModList;
import net.neoforged.fml.common.Mod;
import net.neoforged.fml.loading.FMLLoader;
import net.neoforged.neoforge.client.event.ClientTickEvent;
import net.neoforged.neoforge.common.NeoForge;
import net.neoforged.neoforge.event.tick.ServerTickEvent;

/** Start and close a real .268 integrated game exactly once. Scene logic lives in P0WorkshopTail. */
@Mod("craftai_p0_witness")
public final class P0GameFixture {
    private static final String MODE = "p0_same_world";
    private final boolean crossPack=System.getProperty("craftai.live.mode","").equals("cross_pack_thin");
    private final boolean requireModel=System.getProperty("craftai.live.mode","").equals("p0_real_model");
    private static final String COMPANION = "CraftP0QA";
    private final String nonce = System.getProperty("craftai.live.run", "");
    private final String world = "craftai-p0-" + nonce;
    private final String location = System.getProperty("craftai.live.game", "");
    private volatile UUID boundBody, clientBody;
    private volatile boolean entered, closing;
    private NumenPlayer body;
    private UUID ownerId;
    private Path game;
    private long sceneDeadline;
    private boolean stopRequested;
    private P0WorkshopTail tail;
    private P0ProductRuntime runtime;
    private CrossPackBench cross;

    public P0GameFixture() {
        need((crossPack || requireModel || MODE.equals(System.getProperty("craftai.live.mode")))
                && nonce.matches("[a-f0-9]{16}") && !location.isBlank(), "mode");
        NeoForge.EVENT_BUS.addListener(this::clientTick);
        NeoForge.EVENT_BUS.addListener(this::serverTick);
        if(requireModel){
            System.out.println("P0_LAUNCH witness_loaded");
            var allowed=Path.of("/work/hmc/cache/natives");
            boolean paths=List.of("java.library.path","jna.tmpdir","org.lwjgl.system.SharedLibraryExtractPath").stream()
                    .allMatch(key->{
                        try {
                            var current=System.getProperty(key,"");
                            return !current.isBlank() && Path.of(current).normalize().startsWith(allowed);
                        } catch(RuntimeException invalid) {return false;}
                    });
            System.out.println("P0_LAUNCH "+(paths?"native_dirs_in_private_hmc":"native_dirs_other_or_missing"));
        }
    }

    private void clientTick(ClientTickEvent.Post event) {
        var mc = Minecraft.getInstance();
        if (closing) {
            if (!stopRequested) {
                stopRequested = true;
                mc.stop();
            }
            return;
        }
        try {
            if (!entered && mc.screen instanceof TitleScreen) {
                if(requireModel)System.out.println("P0_LAUNCH client_title");
                game = Path.of(location);
                need(game.isAbsolute() && game.equals(game.toRealPath())
                        && game.equals(mc.gameDirectory.toPath().toRealPath()), "game_path");
                need(FMLLoader.versionInfo().neoForgeVersion().equals("21.1.268"), "loader");
                for (var mod : List.of("numen","longlong_worksite_observer","mekanism")) {
                    need(ModList.get().isLoaded(mod), "required_mod");
                }
                need(!Files.exists(game.resolve("servers.dat")) && !Files.exists(game.resolve("p0-native-bundle.json")),
                        "existing_profile");
                Path saves = game.resolve("saves");
                if (Files.exists(saves)) try (var rows = Files.list(saves)) {
                    need(rows.findAny().isEmpty(), "existing_save");
                }
                var settings = new LevelSettings(world, GameType.CREATIVE, false, Difficulty.PEACEFUL,
                        false, new GameRules(), WorldDataConfiguration.DEFAULT);
                sceneDeadline = System.nanoTime() + (crossPack ? 480_000_000_000L : 300_000_000_000L);
                entered = true;
                System.out.println("P0_HOST open_world");
                mc.createWorldOpenFlows().createFreshLevel(world, settings, new WorldOptions(291217L, false, false),
                        access -> access.registryOrThrow(Registries.WORLD_PRESET)
                                .getHolderOrThrow(WorldPresets.FLAT).value().createWorldDimensions(), mc.screen);
            }
            if (entered) need(System.nanoTime() < sceneDeadline, "scene_timeout");
            UUID expected = boundBody;
            if(expected != null && clientBody == null && ClientNumenLookup.resolve(expected) != null) clientBody = expected;
        } catch (Exception failure) {
            fail("client", failure);
        }
    }

    private void serverTick(ServerTickEvent.Post event) {
        if (!entered || closing || !(event.getServer() instanceof IntegratedServer server)) return;
        try {
            need(server.isSameThread() && !server.isPublished() && !server.getWorldData().isAllowCommands()
                    && server.getWorldPath(LevelResource.ROOT).normalize().equals(game.resolve("saves").resolve(world)),
                    "real_singleplayer_world");
            var owners = server.getPlayerList().getPlayers().stream().filter(p -> !(p instanceof NumenPlayer)).toList();
            if (owners.isEmpty() && ownerId == null) return;
            need(owners.size() == 1, "sole_owner");
            var owner = owners.getFirst();
            var level = server.overworld();
            if (body == null) {
                if (owner.serverLevel() != level || !level.hasChunkAt(owner.blockPosition())) return;
                need(server.isSingleplayerOwner(owner.getGameProfile())
                        && owner.gameMode.getGameModeForPlayer() == GameType.CREATIVE, "fixture_owner");
                ownerId = owner.getUUID();
                body = Companions.summon(server, ownerId, COMPANION, level,
                        Vec3.atBottomCenterOf(owner.blockPosition().offset(2,0,0)));
                need(body != null, "summon");
                boundBody = body.getUUID();
                return;
            }
            need(ownerId.equals(owner.getUUID()) && owner.serverLevel() == level
                    && body.isAlive() && body.serverLevel() == level && body.resolveOwnerPlayer() == owner, "same_bind");
            if (clientBody == null) return;
            if (crossPack) {
                if (cross == null) cross = new CrossPackBench(server, owner, body, nonce, game);
                if (cross.tick()) {
                    need(server.saveEverything(true, true, true), "cross_save");
                    cross.write();
                    System.out.println("P0_HOST save_written");
                    closing=true;
                }
                return;
            }
            if (tail == null) {
                // Start off the chest-to-machine axis so the existing line-of-sight checks
                // are exercised without lining up both blocks in front of the companion.
                BlockPos origin = body.blockPosition().offset(-3,0,-2);
                runtime = new P0ProductRuntime(server, owner, body);
                if(requireModel){
                    runtime.installModelGate(game.resolve("p0-model-lane"));
                    if (System.getProperty("craftai.live.world","").equals("native_world"))
                        runtime.installWorldLane(game.resolve("p0-world-lane"));
                }
                tail = new P0WorkshopTail(server, owner, body, nonce, origin, game.resolve("p0-native-bundle.json"), runtime);
                System.out.println("P0_HOST same_body_and_save");
                return;
            }
            if (tail.serverPost()) {
                runtime.writeActionProof(game.resolve("p0-native-actions.json"));
                server.saveEverything(true, true, true);
                System.out.println("P0_HOST save_written");
                closing = true;
            }
        } catch (Exception failure) {
            fail("server", failure);
        }
    }

    private static void need(boolean test, String reason) {
        if (!test) throw new IllegalStateException(reason);
    }

    private synchronized void fail(String phase, Exception error) {
        if (closing) return;
        // Console forwarding permits only fixed phase names. No exception token is published.
        System.out.println(phase.equals("client")?"P0_HOST failed_client":"P0_HOST failed_server");
        closing = true;
        if(requireModel && game!=null) {
            var values=new java.util.LinkedHashMap<String,Object>();
            values.put("side",phase.equals("client")?"client":"server");
            values.put("assertion",failureCategory(error));
            // Never query mutable game objects from the client thread.
            if(phase.equals("server") && tail!=null)values.putAll(tail.failureState());
            else values.putAll(java.util.Map.of("stage","HOST_SETUP","requested_action","NONE",
                    "verified_actions",List.of(),"chest_total",-1,"companion_stock",-1));
            try {
                Files.writeString(game.resolve("p0-game-failure.json"),new com.google.gson.Gson().toJson(values),
                        java.nio.file.StandardOpenOption.CREATE_NEW,java.nio.file.StandardOpenOption.WRITE);
            } catch(java.io.IOException ignored) {
                // An unavailable witness is never promoted to a partial proof.
            }
        }
    }

    private static String failureCategory(Throwable error) {
        for(int i=0;error!=null&&i<4;i++,error=error.getCause()){
            var msg=error.getMessage();
            if(msg==null)continue;
            switch(msg){
                case "p0_runtime_fresh_feed_choice_missing": return "model_feed_not_authorized";
                case "p0_model_deadline": return "model_decision_deadline";
                case "p0_model_did_not_choose_applicable_tool": return "model_wrong_action";
                case "p0_runtime_unproven_next_step": return "no_supported_next_action";
                case "p0_runtime_world_movement_receipt", "p0_world_world_result": return "world_receipt_rejected";
                case "p0_replan_before_fresh", "p0_fresh_recipe": return "fresh_feed_readback_precondition";
                case "p0_native_input_not_observed": return "fresh_input_not_observed";
                case "p0_take_provenance", "p0_native_take_not_observed": return "take_readback_mismatch";
                case "p0_native_companion_transfer": return "put_readback_mismatch";
                case "p0_batch_order": return "machine_batch_order";
                case "p0_live_final_box": return "final_box_readback";
                case "scene_timeout": return "fixture_deadline";
            }
            if(msg.matches("p0_live_action_timeout:(TAKE_READY|DEPOSIT|FEED_FRESH)"))return "native_action_deadline";
            if(msg.matches("p0_wrong_delivery_choice:(WAIT|TAKE_READY|DEPOSIT|FEED_FRESH|GOAL_MET) expected:(WAIT|TAKE_READY|DEPOSIT|FEED_FRESH|GOAL_MET)"))return "fixture_unexpected_action";
        }
        return "unexpected_failure";
    }
}
