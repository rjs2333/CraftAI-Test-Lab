package craftai.qa;

import com.dwinovo.numen.agent.script.ApiReply;
import com.dwinovo.numen.agent.script.JsonValues;
import com.dwinovo.numen.agent.script.ScriptCatalog;
import com.dwinovo.numen.agent.script.ScriptEngine;
import com.dwinovo.numen.agent.script.ScriptRun;
import com.dwinovo.numen.entity.NumenPlayer;
import com.dwinovo.numen.sdk.ApiRegistry;
import com.dwinovo.numen.sdk.Dispatcher;
import com.google.gson.Gson;
import com.google.gson.JsonObject;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.StandardOpenOption;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import mekanism.common.inventory.slot.InputInventorySlot;
import mekanism.common.inventory.slot.OutputInventorySlot;
import mekanism.common.tile.machine.TileEntityEnrichmentChamber;
import net.minecraft.client.server.IntegratedServer;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.level.block.entity.ChestBlockEntity;
import net.minecraft.world.level.storage.LevelResource;

/** Real SDK/Lua evidence, distinct from transfer and diagnostic attribution frames. */
public final class P0ObservationWitness {
    private static final String TOOL = "workshop.production.observe";
    private static final String PRODUCT = "mekanism:dust_iron";
    private static final String ORE = "minecraft:iron_ore";
    private static final String CHAMBER = "mekanism:enrichment_chamber";
    private static final Gson JSON = new Gson();

    private final IntegratedServer server;
    private final ServerPlayer owner;
    private final NumenPlayer body;
    private final BlockPos sink;
    private final List<BlockPos> machines;
    private final List<Map<String, Object>> receipts = new ArrayList<>();

    public enum Stage { STOCK, IN_FLIGHT, READY, BLOCKED }

    public P0ObservationWitness(IntegratedServer server, ServerPlayer owner, NumenPlayer body,
                                String nonce, BlockPos sink, List<BlockPos> machines) throws IOException {
        this.server = server;
        this.owner = owner;
        this.body = body;
        this.sink = sink.immutable();
        this.machines = machines.stream().map(BlockPos::immutable).toList();
        require(this.machines.size() == 5 && this.machines.stream().distinct().count() == 5
                && !this.machines.contains(this.sink), "target_count");
        bound();
        var root = server.getWorldPath(LevelResource.ROOT).normalize();
        String name = root.getFileName().toString();
        require(nonce.matches("[a-f0-9]{16}") && (name.equals("craftai-p0-" + nonce)
                || name.equals("locator-single-isolated-" + nonce)), "world");
        var policy = root.resolve("serverconfig/worksite-observer.json");
        var sites = new ArrayList<Map<String,Object>>();
        sites.add(site(this.sink, "stock", "minecraft:chest"));
        for (var at : this.machines) sites.add(site(at, "station", CHAMBER));
        Files.createDirectories(policy.getParent());
        Files.writeString(policy, JSON.toJson(Map.of("isolated_fixture", true, "enabled", true,
                "owner", owner.getUUID().toString(), "companions", List.of(body.getUUID().toString()),
                "dimension", body.serverLevel().dimension().location().toString(),
                "radius", 10, "review_enabled", true, "sites", sites)), StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE);
    }

    private static Map<String,Object> site(BlockPos at, String kind, String block) {
        return Map.of("x",at.getX(),"y",at.getY(),"z",at.getZ(),"kind",kind,"block",block);
    }

    private void bound() {
        require(server.isSameThread() && !server.isPublished() && !server.getWorldData().isAllowCommands()
                && owner.serverLevel() == server.overworld() && body.serverLevel() == owner.serverLevel()
                && body.resolveOwnerPlayer() == owner && server.isSingleplayerOwner(owner.getGameProfile()), "binding");
    }

    public List<Map<String,Object>> receipts() {
        return List.copyOf(receipts);
    }

    public void observe(Stage stage, BlockPos machine) {
        bound();
        require(machines.contains(machine) && receipts.size() == stage.ordinal(), "stage_order");
        var before = nativeRead(machine);
        var args = machine.getX()+","+machine.getY()+","+machine.getZ()+","+sink.getX()+","+sink.getY()+","+sink.getZ()+",'"+PRODUCT+"'";
        var json = dispatch(body, TOOL, args, before.tick());
        var after = nativeRead(machine);
        require(before.same(after), "read_changed_native_state");
        require(str(json,"status").equals("observed") && str(json,"delivery_status").equals("observed")
                && str(json,"machine_status").equals("observed"), "positive_read:" + json);
        require(str(json,"dimension").equals("minecraft:overworld") && str(json,"block").equals(CHAMBER)
                && str(json,"item").equals(PRODUCT) && value(json,"tick") == before.tick(), "sdk_read_binding");
        require(value(json,"delivery_quantity") == before.stock() && value(json,"progress_ticks") == before.progress()
                && value(json,"required_ticks") == before.required(), "sdk_native_numeric");
        require(matches(json,"input",before.input()) && matches(json,"output",before.output()), "sdk_native_slots");
        long stock = value(json,"delivery_quantity");
        String batch = str(json,"batch_state"), warning = str(json,"native_output_warning");
        require(!json.has("actor") && !json.has("transferred") && !json.has("delivery_receipt"), "non_attribution");
        switch (stage) {
            case STOCK -> require(stock == 2 && before.input().isEmpty() && before.output().isEmpty()
                    && batch.equals("no_progress_recorded"), "initial_stock");
            case IN_FLIGHT -> require(stock == 2 && before.input().getCount() == 1 && id(before.input()).equals(ORE)
                    && before.output().isEmpty() && batch.equals("progress_recorded") && before.progress() > 0, "in_flight");
            case READY -> require(stock == 4 && before.input().isEmpty() && before.output().getCount() == 2
                    && id(before.output()).equals(PRODUCT) && before.progress() == 0, "ready_output");
            case BLOCKED -> require(stock == 8 && before.input().getCount() == 1 && id(before.input()).equals(ORE)
                    && before.output().getCount() == 64 && id(before.output()).equals(PRODUCT)
                    && before.progress() == 0 && warning.equals("reported"), "native_output_warning");
        }
        receipts.add(Map.of("event", "p0_production_observation", "stage", stage.name(), "tool", TOOL,
                "tick", before.tick(), "machine", List.of(machine.getX(),machine.getY(),machine.getZ()),
                "reading", json.deepCopy()));
    }

    static JsonObject dispatch(NumenPlayer body, String tool, String arguments, long tick) {
        String lua = "local r = " + tool + "(" + arguments + ")\nreturn r";
        var run = ScriptEngine.IN_USE.start("qa_p0_live_production", lua,
                ApiRegistry.catalog(ScriptCatalog.ModuleSource.NONE), unused -> {});
        try {
            var step = run.start();
            require(step instanceof ScriptRun.Call, "lua_did_not_call:" + step);
            var call = (ScriptRun.Call) step;
            var invocation = Dispatcher.invocation(call);
            require(tool.equals(call.function()) && Dispatcher.runsOnServer(invocation), "incorrect_sdk_dispatch");
            var raw = new ArrayList<String>(1);
            Dispatcher.serve(invocation.function(), invocation.args(), body, "qa-p0-" + tool + "-" + tick, raw::add);
            require(raw.size() == 1, "missing_or_duplicate_native_response");
            var reply = ApiReply.parse(raw.getFirst());
            require(reply.ok(), "sdk_refused:" + raw.getFirst());
            var end = run.resume(ScriptRun.Result.ok(reply.value()));
            require(end instanceof ScriptRun.Done done && done.ok(), "lua_not_completed:" + end);
            var luaResult = JsonValues.toJson(((ScriptRun.Done) end).value());
            require(luaResult.isJsonObject() && luaResult.equals(JsonValues.toJson(reply.value())), "lua_native_return_drift");
            return luaResult.getAsJsonObject();
        } finally {
            run.close();
        }
    }

    private Snapshot nativeRead(BlockPos machine) {
        var level = body.serverLevel();
        require(level.hasChunkAt(sink) && level.hasChunkAt(machine), "native_unloaded");
        var rawChest = level.getBlockEntity(sink);
        var rawMachine = level.getBlockEntity(machine);
        require(rawChest instanceof ChestBlockEntity && rawMachine instanceof TileEntityEnrichmentChamber,
                "native_target_mismatch");
        var chest = (ChestBlockEntity) rawChest;
        var tile = (TileEntityEnrichmentChamber) rawMachine;
        var inputs = tile.getInventorySlots(null).stream().filter(InputInventorySlot.class::isInstance).toList();
        var outputs = tile.getInventorySlots(null).stream().filter(OutputInventorySlot.class::isInstance).toList();
        require(inputs.size() == 1 && outputs.size() == 1, "native_slot_count");
        int stock = 0;
        for (int i = 0; i < chest.getContainerSize(); i++) {
            var stack = chest.getItem(i);
            if (id(stack).equals(PRODUCT)) stock += stack.getCount();
        }
        return new Snapshot(level.getGameTime(), stock, tile.getOperatingTicks(), tile.getTicksRequired(),
                inputs.getFirst().getStack().copy(), outputs.getFirst().getStack().copy());
    }

    private record Snapshot(long tick, int stock, int progress, int required, ItemStack input, ItemStack output) {
        boolean same(Snapshot other) {
            return tick == other.tick && stock == other.stock && progress == other.progress && required == other.required
                    && ItemStack.matches(input, other.input) && ItemStack.matches(output, other.output);
        }
    }
    private static String id(ItemStack stack) {
        return stack.isEmpty() ? "" : BuiltInRegistries.ITEM.getKey(stack.getItem()).toString();
    }
    private static boolean matches(JsonObject o, String key, ItemStack expected) {
        var observed = o.getAsJsonObject(key);
        return str(observed,"item").equals(id(expected)) && value(observed,"quantity") == expected.getCount();
    }
    private static String str(JsonObject o, String key) {
        return o.get(key).getAsString();
    }
    private static long value(JsonObject o, String key) {
        return o.get(key).getAsBigDecimal().longValueExact();
    }
    private static void require(boolean condition, String label) {
        if (!condition) throw new IllegalStateException("p0_observation_" + label);
    }
}
