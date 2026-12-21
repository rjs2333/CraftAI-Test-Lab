package craftai.qa;

import java.util.List;
import java.util.Map;
import java.util.function.Consumer;

/** One real Lua diagnosis episode, checked against direct Minecraft/Mekanism truth on each probe tick. */
final class P0DiagnosisWitness {
    static final String TOOL="workshop.production.diagnose";
    private static final String[] REASONS={"INPUT_MISMATCH","OUTPUT_BLOCKED","OUTPUT_BLOCKED","INPUT_MISMATCH"};
    private final P0NativeScene scene;
    private final int deliveryCase;
    private final List<Map<String,Object>> receipts;
    private final Consumer<Map<String,Object>> probeListener;
    private long nextTick, expireAt;
    private int qualified, probes;

    P0DiagnosisWitness(P0NativeScene scene,int deliveryCase,List<Map<String,Object>> receipts,
                       Consumer<Map<String,Object>> probeListener) {
        this.scene=scene;this.deliveryCase=deliveryCase;this.receipts=receipts;this.probeListener=probeListener;
        nextTick=scene.tick()+1;expireAt=nextTick+100;
    }

    private static void need(boolean ok,String label) {
        if(!ok)throw new IllegalStateException("p0_live_diagnosis_"+label);
    }

    boolean advance() {
        long now=scene.tick();
        if(now<nextTick)return false;
        need(now<=expireAt,"deadline");
        var at=scene.diagnosticStation(deliveryCase);
        var source=(deliveryCase==0||deliveryCase==3)?"held_if_empty":"machine";
        var args=at.getX()+","+at.getY()+","+at.getZ()+",'"+P0NativeScene.RECIPE+"','"+source+"','diagnose'";
        var r=P0ObservationWitness.dispatch(scene.body(),TOOL,args,now);
        String evidence=r.get("evidence").getAsString(), probe=r.get("probe").getAsString(),
               state=r.get("state").getAsString();
        int sampling=r.get("qualification_samples").getAsInt(), counted=r.get("probes").getAsInt();
        need(r.get("tick").getAsLong()==now,"tick");
        receipts.add(Map.of("case_index",deliveryCase,"tool",TOOL,"reading",r.deepCopy()));
        switch(evidence) {
            case "awaiting_native_window" -> {
                need(qualified<2&&sampling==qualified+1&&counted==0&&probe.isEmpty(),"qualification");
                qualified=sampling;
                nextTick=now+4;
            }
            case "probe_requested" -> {
                need(qualified==2&&sampling==3&&counted==0&&probe.isEmpty(),"probe_request");
                qualified=sampling;
                nextTick=now+1;
            }
            case "probe_observed" -> {
                need(qualified==3&&sampling==3&&counted==++probes,"probe_count");
                var truth=scene.doProbe(probe);
                boolean blocking;
                if(probe.equals("INPUT_RECIPE")) {
                    blocking=!Boolean.TRUE.equals(truth.get("matches"));
                    String want=(deliveryCase==0||deliveryCase==3)?"COMPANION_HAND":"MACHINE_INPUT";
                    need(r.get("feed_origin").getAsString().equals(want),"feed_origin");
                } else {
                    need(probe.equals("OUTPUT_CAPACITY"),"probe_kind");
                    blocking=!Boolean.TRUE.equals(truth.get("compatible_stack"))
                            || ((Integer)truth.get("remaining_space"))<((Integer)truth.get("current_recipe_output"));
                }
                need(r.get("finding").getAsString().equals(blocking?"BLOCKING":"CLEAR"),"native_crosscheck");
                probeListener.accept(truth);
                if(blocking) {
                    need(state.equals(REASONS[deliveryCase]),"reason");
                    need(r.get("used_hint").getAsBoolean()==(deliveryCase>=2),"warm_or_cold");
                    // Automatic ordering recomputes from local read evidence; it adds no model actions.
                    scene.diagnosisDecision(state,0);
                    return true;
                }
                need(state.equals("PROBING"),"clear_needs_followup");
                nextTick=now+1;
            }
            default -> throw new IllegalStateException("p0_live_diagnosis_evidence:"+evidence);
        }
        return false;
    }
}
