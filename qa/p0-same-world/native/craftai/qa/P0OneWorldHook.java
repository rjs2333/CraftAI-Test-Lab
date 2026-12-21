package craftai.qa;

import com.google.gson.Gson;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionStage;
import java.util.function.Supplier;

/** One driver lifecycle for the existing real client witness: no world start/stop loop. */
public final class P0OneWorldHook {
    public static final String GOAL = "把这个箱子的铁粉补到 8 个。";
    public enum DeliveryAction { WAIT, TAKE_READY, DEPOSIT, FEED_FRESH, GOAL_MET }
    private enum Phase { HANDOFF, INITIAL_WAIT, WAIT_INHERITED, TAKE_INHERITED, DEPOSIT_INHERITED, FEED_FRESH,
                         WAIT_FRESH, TAKE_FRESH, DEPOSIT_FRESH, FINAL_COUNT, STAGE, STALL,
                         PROBE_OR_DECIDE, AWAIT_ACTION, COMPLETE }
    /** Accepted server completion callback, not merely an enqueued command or any model statement. */
    public record Completion(DeliveryAction action, boolean accepted, String nativeReceiptId) {}

    /** Product runtime supplies actions. Test fixture may seed/control the simulated human, not the companion. */
    public interface Runtime {
        default void serverTick() {}
        void beginDelivery(String naturalGoal, P0NativeScene scene);
        /** Queue head, or null while no new real decision has arrived. Never block server ticks. */
        DeliveryAction nextDelivery();
        CompletionStage<Completion> takeFromNativeMachine();
        CompletionStage<Completion> putIntoNativeChest();
        CompletionStage<Completion> feedNativeMachine();
        /** Optional real-model exposure; native diagnosis and its scoring are separate. */
        default void onNativeProbe(Map<String,Object> receipt) {}
    }

    private final P0NativeScene scene;
    private final Runtime runtime;
    private Phase phase=Phase.HANDOFF;
    private int diagnosis;
    private P0DiagnosisWitness diagnosticWitness;
    private CompletableFuture<Completion> waiting;
    private Runnable verify;
    private DeliveryAction waitingAction;
    private Phase afterCompletion;
    private long actionDue;
    private final java.util.ArrayList<String> nativeVerifiedMoves = new java.util.ArrayList<>();
    private final java.util.Set<String> completedNativeActions = new java.util.HashSet<>();
    private final java.util.ArrayList<Map<String,Object>> diagnosisReceipts = new java.util.ArrayList<>();

    public P0OneWorldHook(P0NativeScene scene,Runtime runtime) {
        this.scene=Objects.requireNonNull(scene); this.runtime=Objects.requireNonNull(runtime);
    }

    private boolean ready(DeliveryAction want) {
        var value=runtime.nextDelivery();
        if(value==null)return false;
        if(value!=want)throw new IllegalStateException("p0_wrong_delivery_choice:"+value+" expected:"+want);
        return true;
    }

    private void runAction(DeliveryAction action,Runnable verifier,
                           Supplier<CompletionStage<Completion>> submit,Phase next) {
        waitingAction=action;verify=verifier;afterCompletion=next;actionDue=scene.tick()+1_200L;
        waiting=Objects.requireNonNull(submit.get(),"p0_missing_native_ticket").toCompletableFuture();
        phase=Phase.AWAIT_ACTION;
    }
    private void pollAction() {
        if(!waiting.isDone()){
            if(scene.tick()>actionDue)throw new IllegalStateException("p0_live_action_timeout:"+waitingAction);
            return;
        }
        var receipt=waiting.join();
        if(receipt==null||receipt.action()!=waitingAction||!receipt.accepted()
                ||receipt.nativeReceiptId()==null||receipt.nativeReceiptId().isBlank()
                ||!completedNativeActions.add(receipt.nativeReceiptId()))
            throw new IllegalStateException("p0_native_action_not_accepted:"+waitingAction);
        verify.run();
        nativeVerifiedMoves.add(waitingAction.name());
        phase=afterCompletion;waiting=null;verify=null;
    }

    /** Call once per logical-server Post tick, until true; then use the normal save/quit path exactly once. */
    public boolean onServerTick() {
        runtime.serverTick();
        switch(phase) {
            case HANDOFF -> {
                if(!scene.observeHandoff())return false;
                runtime.beginDelivery(GOAL,scene);
                phase=Phase.INITIAL_WAIT;
            }
            case INITIAL_WAIT -> {
                if(!ready(DeliveryAction.WAIT))return false;
                scene.playerRestock();
                phase=Phase.WAIT_INHERITED;
            }
            case WAIT_INHERITED -> {
                if(scene.observeBatchReady("inherited"))phase=Phase.TAKE_INHERITED;
                else ready(DeliveryAction.WAIT);
            }
            case TAKE_INHERITED -> {
                if(!ready(DeliveryAction.TAKE_READY))return false;
                runAction(DeliveryAction.TAKE_READY,scene.prepareTake("inherited"),runtime::takeFromNativeMachine,
                        Phase.DEPOSIT_INHERITED);
            }
            case DEPOSIT_INHERITED -> {
                if(!ready(DeliveryAction.DEPOSIT))return false;
                runAction(DeliveryAction.DEPOSIT,scene.prepareDeposit(),runtime::putIntoNativeChest,Phase.FEED_FRESH);
            }
            case FEED_FRESH -> {
                if(!ready(DeliveryAction.FEED_FRESH))return false;
                runAction(DeliveryAction.FEED_FRESH,scene.prepareFreshFeed(),runtime::feedNativeMachine,Phase.WAIT_FRESH);
            }
            case WAIT_FRESH -> {
                if(scene.observeBatchReady("fresh"))phase=Phase.TAKE_FRESH;
                else ready(DeliveryAction.WAIT);
            }
            case TAKE_FRESH -> {
                if(!ready(DeliveryAction.TAKE_READY))return false;
                runAction(DeliveryAction.TAKE_READY,scene.prepareTake("fresh"),runtime::takeFromNativeMachine,
                        Phase.DEPOSIT_FRESH);
            }
            case DEPOSIT_FRESH -> {
                if(!ready(DeliveryAction.DEPOSIT))return false;
                runAction(DeliveryAction.DEPOSIT,scene.prepareDeposit(),runtime::putIntoNativeChest,Phase.FINAL_COUNT);
            }
            case FINAL_COUNT -> {
                if(!ready(DeliveryAction.GOAL_MET))return false;
                scene.independentLiveReadback();
                phase=Phase.STAGE;
            }
            case STAGE -> { scene.stageDiagnosis(diagnosis);phase=Phase.STALL; }
            case STALL -> {
                if(scene.seeStalledWindow()){
                    diagnosticWitness=new P0DiagnosisWitness(scene,diagnosis,diagnosisReceipts,runtime::onNativeProbe);
                    phase=Phase.PROBE_OR_DECIDE;
                }
            }
            case PROBE_OR_DECIDE -> {
                if(diagnosticWitness.advance()){
                    diagnosis++;
                    phase=diagnosis==4?Phase.COMPLETE:Phase.STAGE;
                }
            }
            case AWAIT_ACTION -> pollAction();
            case COMPLETE -> { return true; }
        }
        return phase==Phase.COMPLETE;
    }

    Map<String,Object> failureState() {
        var values=new java.util.LinkedHashMap<String,Object>();
        values.put("stage",phase.name());
        values.put("requested_action",phase==Phase.AWAIT_ACTION?waitingAction.name():"NONE");
        values.put("verified_actions",List.copyOf(nativeVerifiedMoves));
        values.putAll(scene.failureBalances());
        return values;
    }

    /** Snapshot only once the fixture is done; the host must add independently loaded save proof. */
    public List<Map<String,Object>> nativeReceipts() {
        if(phase!=Phase.COMPLETE)throw new IllegalStateException("p0_no_complete_native_receipts");
        return scene.frames();
    }

    /** Kept separate from transfer receipts; game stock differences never identify a mover. */
    public List<Map<String,Object>> productionObservations() {
        if(phase!=Phase.COMPLETE)throw new IllegalStateException("p0_no_complete_native_observations");
        return scene.observationReceipts();
    }
    /** Called by the host on COMPLETE before its existing save-and-quit path. */
    public void writeLiveBundle(Path path) throws IOException {
        var sink=scene.sink();
        var bundle=Map.of("chest",List.of(sink.getX(),sink.getY(),sink.getZ()),
                "frames",nativeReceipts(),"observation",productionObservations(),"diagnosis_lua",List.copyOf(diagnosisReceipts));
        Files.writeString(path,new Gson().toJson(bundle),StandardOpenOption.CREATE_NEW,StandardOpenOption.WRITE);
    }
}
