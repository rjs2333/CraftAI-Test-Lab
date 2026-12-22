"""Fresh true-model episodes in one live Java save. Previous prompts never cross episodes."""
import json
from pathlib import Path
import re
import threading
import time

from provider_lane import Lane, ITEM, OUTPUT_CAP, BODY_CAP, extract, request_row, w
from real_model_isolation import proved

MAX = 14
ARMS = ("cold","warm1","warm2","changed")
NAME = "workshop"
SYSTEM = "你控制 Minecraft 工坊同伴。根据真实观察，每轮只调用一个 workshop 操作，等回执再做下一步，不能并行。交货完成后可直接结束。"
CORRECT = "上个回复未执行。任务尚未完成时请只调用一个 workshop 操作；如果已完成，可直接结束，若使用工具也只能选一个。"
# The game waits 40 seconds for a move. Do not start a second HTTP exchange
# after using the first 14 seconds of that window (transport timeout: 22 s).
CORRECTION_START_LIMIT = 14
CORRECTABLE = frozenset({
    "cross_memory_model_tool_empty", "cross_memory_model_tool_multiple",
    "cross_memory_model_finished_without_evidence",
})
GOAL = "把工坊的这个交货箱补到六份铁粉，没用上的原料留好。"
SCHEMA = {"type":"function","function":{
    "name": NAME,
    "description":"inspect 检查工位，lookup 用当前看到的原料 ID 读此机的现行配方，recall 搜这台机的个人手记。"
                  "手记注明能否适用当前环境。make 按你选定的原料和数量加工、取出并交货。"
                  "record 可选，只有本次完成且有现行配方证据时才会保存经验。",
    "parameters":{"type":"object","properties":{
        "action":{"type":"string","enum":["inspect","lookup","recall","make","record"]},
        "item":{"type":"string","description":"lookup 或 make 时，填当前已看见的原料 ID；其他操作不用。"},
        "count":{"type":"integer","description":"仅 make 填本单要投入的原料总数。"}},
        "required":["action"],"additionalProperties":False}}}


def model_choice(finish, message, post_delivery):
    w.need(not message.get("refusal") and not message.get("function_call"),"cross_memory_model_refused")
    calls=message.get("tool_calls")
    if finish=="stop" and (calls is None or calls == []):
        w.need(post_delivery,"cross_memory_model_finished_without_evidence")
        return None,{"action":"finish","item":"","count":0}
    # Some compatible providers signal "stop" even with a complete function call.
    # Never accept calls if the reply was truncated/filtered, or pick one from a batch.
    w.need(finish in ("tool_calls","stop"),"cross_memory_model_non_tool_finish")
    w.need(calls is None or type(calls) is list,"cross_memory_model_tool_array")
    w.need(bool(calls),"cross_memory_model_tool_empty")
    w.need(len(calls)==1,"cross_memory_model_tool_multiple")
    original=calls[0]
    w.fields(original,"id","type","function")
    fn=original["function"]
    w.fields(fn,"name","arguments")
    w.need(original["type"]=="function" and type(original["id"]) is str
           and re.fullmatch(r"[A-Za-z0-9_-]{1,128}",original["id"])
           and fn["name"]==NAME and type(fn["arguments"]) is str and len(fn["arguments"])<=256,
           "cross_memory_model_tool_shape")
    args=w.parse(fn["arguments"])
    op=args.get("action")
    if post_delivery:
        if op=="record":
            w.fields(args,"action")
            return original,{"action":"record","item":"","count":0}
        # No additional gameplay after the job; an unrelated call isn't a decision to remember.
        return None,{"action":"finish","item":"","count":0}
    w.need(op in ("inspect","lookup","recall","make"),"cross_memory_model_action_wrong_time")
    props=("action","item","count") if op=="make" else ("action","item") if op=="lookup" else ("action",)
    w.fields(args,*props)
    if op in ("lookup","make"):
        w.need(type(args["item"]) is str and len(args["item"])<128 and re.fullmatch(ITEM,args["item"]),
               "cross_memory_item_shape")
    if op=="make":
        w.need(w.integer(args["count"],1,8),"cross_memory_count_shape")
    return original,{"action":op,"item":args.get("item",""),"count":args.get("count",0)}


def job_messages(obs):
    # No regime, fixture label, memo, output rules, or scoring hint in the opening context.
    return [{"role":"system","content":SYSTEM},
            {"role":"user","content":GOAL+" 当前游戏观察："+json.dumps(obs["state"],ensure_ascii=False)}]


def scripted_choice(history,obs):
    """Keyless contract/physical rehearsal only, no learning result attributed to a model."""
    arm=obs["arm"]; action=None
    if obs["after_delivery"]:
        action={"action":"record"}
    if action is None:
        item=next(iter(obs["state"]["bag"]))
        res=obs["last_result"]
        if "input_per" in res and (res.get("usable",True) and res.get("type","mekanism:enriching")=="mekanism:enriching"):
            action={"action":"make","item":item,"count":6//res["output_per"]*res["input_per"]}
        elif not res and arm!="cold":
            action={"action":"recall"}
        else:
            action={"action":"lookup","item":item}
    return {"id":"script_"+str(len(history)),"type":"function",
            "function":{"name":NAME,"arguments":json.dumps(action,separators=(",",":"))}}


class MemoryLane(Lane):
    def __init__(self,home,game,env,*,scripted=False):
        self.scripted=scripted
        if not scripted:
            super().__init__(home,game,env)
        else:
            w.need(not env,"cross_memory_scripted_requires_no_credentials")
            self.root=Path(home)
            self.path=Path(game)/"cross-pack-lane"
            self.done=threading.Event()
            self.worker=threading.Thread(target=self.loop,daemon=True)
            self.calls=[]
            self.attempts=0
            self.error=None
        self.fresh_sessions=0
        self.protocol_corrections=0

    def model_turn(self,messages,post_delivery):
        started=time.monotonic()
        for correcting in (False,True):
            # Correct only the output shape: no prior malformed action, raw text,
            # recipe hint, or desired remembering behavior goes into the retry.
            outgoing=messages
            if correcting:
                outgoing=[dict(messages[0],content=messages[0]["content"]+" "+CORRECT),*messages[1:]]
            body=w.canonical({"model":self.model,"messages":outgoing,"tools":[SCHEMA],
                              "tool_choice":"auto","max_tokens":OUTPUT_CAP,"stream":False})
            w.need(len(body)<=BODY_CAP,"cross_memory_request_bound")
            w.need(self.attempts<MAX,"cross_memory_request_cap")
            self.attempts+=1
            if correcting:
                self.protocol_corrections+=1
            # Transport, identity, truncation, and invalid argument errors are
            # never retried. Only an admitted complete reply with no safe single
            # action can spend the one available corrective request.
            finish,message,_=extract(self.transport(self.host,self.route,self._key,body),self.model)
            try:
                return model_choice(finish,message,post_delivery)
            except w.Rejected as exc:
                if (correcting or str(exc) not in CORRECTABLE or self.protocol_corrections
                        or self.attempts>=MAX or time.monotonic()-started>=CORRECTION_START_LIMIT
                        or self.done.is_set()):
                    raise

    def loop(self):
        previous=None; arm_index=-1
        try:
            for n in range(1,MAX+1):
                path=self.path/f"request-{n}.json"
                while not path.is_file():
                    if self.done.wait(.10):
                        return
                w.need(proved(self.root),"cross_provider_not_isolated")
                obs=request_row(path,n,memory=True)
                index=ARMS.index(obs["arm"])
                if index!=arm_index:
                    w.need(index==arm_index+1 and not obs["after_delivery"] and not obs["last_result"],
                           "cross_memory_foreign_episode")
                    messages=job_messages(obs)
                    arm_index=index
                    self.fresh_sessions+=1
                    previous=None
                    last_live_evidence=None
                else:
                    w.need(previous is not None,"cross_memory_previous_call_missing")
                    res=obs["last_result"]
                    w.need(not res or "recipe" not in res or
                           ("source" not in res and previous[1]=="lookup") or
                           (res.get("source") in ("stale_note","verified_note") and previous[1]=="recall"),
                           "cross_memory_unrequested_evidence")
                    payload={"state":obs["state"],"last_result":res}
                    if "recipe" in res and "source" not in res:
                        last_live_evidence=res
                    elif last_live_evidence is not None:
                        payload["last_verified_live_recipe"]=last_live_evidence
                    if obs["after_delivery"]:
                        w.need(previous[1]=="make" and obs["state"]["chest"]==6,"cross_memory_unverified_completion")
                        payload["job_complete"]=True
                    messages=messages[:2]+[
                        {"role":"assistant","content":None,"tool_calls":[previous[0]]},
                        {"role":"tool","tool_call_id":previous[0]["id"],"content":json.dumps(payload,ensure_ascii=False)}
                    ]
                if self.scripted:
                    original,cmd=model_choice("tool_calls",{"tool_calls":[scripted_choice(messages,obs)]},obs["after_delivery"])
                else:
                    original,cmd=self.model_turn(messages,obs["after_delivery"])
                self.calls.append((n,obs["arm"],cmd["action"]))
                tmp=self.path/f"response-{n}.tmp"
                w.save(tmp,w.canonical({"id":n,**cmd}))
                tmp.replace(self.path/f"response-{n}.json")
                previous=(original,cmd["action"])
        except Exception as exc:
            msg=str(exc)
            self.error=msg if re.fullmatch(r"cross_[a-z_0-9]{1,72}",msg) else "provider_transport_or_schema_failed"
