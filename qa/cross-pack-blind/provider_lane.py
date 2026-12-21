"""Existing protected primary wire plus a fixed blind tool protocol, no scoring inputs."""
import json
import os
from pathlib import Path
import re
import stat
import sys
import threading

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"p0-same-world"))
from real_model_isolation import proved
sys.path.insert(0,str(HERE.parent/"bag-gap-protected"))
from client import primary_route, send, extract, OUTPUT_CAP, BODY_CAP
import wire as w

SCHEMA={"type":"function","function":{
    "name":"bench","description":"一次操作账户：inspect 查看机器和背包；lookup 查询这台机器使用指定物品的实际配方；"
    "feed 把指定数量的原料投进机器；take 取出指定产物；put 将背包指定物品放入旁边的箱子。",
    "parameters":{"type":"object","properties":{"action":{"type":"string","enum":["inspect","lookup","feed","take","put"]},
       "item":{"type":"string","description":"已在当前游戏观察到的物品ID。inspect 时省略。"},
       "count":{"type":"integer","description":"实物操作数量。inspect 或 lookup 时省略。"}},
       "required":["action"],"additionalProperties":False}
}}
PROMPT=(HERE/"MODEL-PROMPT.zh-CN.txt").read_text().strip()
SYSTEM="你控制 Minecraft 伴侣。根据 Minecraft 的真实观察和玩家任务选择一个工具操作。"
ITEM=r"[a-z0-9_.-]+:[a-z0-9_./-]+"
MAX=7


def pick(message, finish):
    w.need(finish=="tool_calls" and not message.get("refusal") and message.get("content") in ("",None),"cross_no_tool")
    calls=message.get("tool_calls")
    w.need(type(calls) is list and len(calls)==1,"cross_single_tool")
    call=calls[0]
    w.fields(call,"id","type","function")
    fn=call["function"]
    w.fields(fn,"name","arguments")
    w.need(call["type"]=="function" and type(call["id"]) is str and
           re.fullmatch(r"[A-Za-z0-9_-]{1,128}",call["id"]) and fn["name"]=="bench"
           and type(fn["arguments"]) is str and len(fn["arguments"])<=256,"cross_bad_tool")
    args=w.parse(fn["arguments"])
    op=args.get("action")
    if op=="inspect":
        w.fields(args,"action")
        return call,dict(action=op,item="",count=0)
    expected=("action","item") if op=="lookup" else ("action","item","count")
    w.fields(args,*expected)
    w.need(op in ("lookup","feed","take","put") and type(args["item"]) is str and len(args["item"])<128 and
           re.fullmatch(ITEM,args["item"]) and (op=="lookup" or w.integer(args["count"],1,8)),"cross_bad_actions")
    return call,dict(action=op,item=args["item"],count=args.get("count",0))


def request_row(path, n, *, memory=False):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    with os.fdopen(fd,"rb") as file:
        s=os.fstat(file.fileno())
        raw=file.read(4097)
        w.need(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and 0<s.st_size==len(raw)<=4096,"cross_request_file")
    row=w.parse(raw)
    w.fields(row,"id","state","last_result",*(("arm","after_delivery") if memory else ()))
    if memory:
        w.need(row["arm"] in ("cold","warm1","warm2","changed")
               and type(row["after_delivery"]) is bool
               and (not row["after_delivery"] or row["arm"]=="cold"),"cross_memory_request_scope")
    state=row["state"]; res=row["last_result"]
    w.fields(state,"machine","energy","bag","input","output","chest")
    w.need(type(row["id"]) is int and row["id"]==n and type(state["machine"]) is str and len(state["machine"])<80
           and type(state["energy"]) is int and all(w.integer(state[k],0,64) for k in ("input","chest")),"cross_snapshot")
    for key in ("bag","output"):
        stack=state[key]
        w.need(type(stack) is dict and len(stack)<=2 and all(
            type(i) is str and len(i)<128 and re.fullmatch(ITEM,i) and w.integer(c,1,64) for i,c in stack.items()),"cross_stacks")
    if res:
        if memory and res.get("source") in ("verified_note","stale_note"):
            w.fields(res,"recipe","input_per","output","output_per","note_epoch","current_epoch","usable","source","call")
            w.need(res["call"]==f"call{n-1}" and type(res["note_epoch"]) is int and res["note_epoch"]==0
                   and type(res["current_epoch"]) is int and res["current_epoch"]==(row["arm"]=="changed")
                   and type(res["usable"]) is bool and res["usable"]==(res["source"]=="verified_note")
                   and res["usable"]==(res["note_epoch"]==res["current_epoch"])
                   and all(type(res[k]) is str and len(res[k])<128 and re.fullmatch(ITEM,res[k]) for k in ("recipe","output"))
                   and all(w.integer(res[k],1,64) for k in ("input_per","output_per")),"cross_memory_note_reply")
        elif "status" in res:
            w.need(set(res)<= {"status","amount"} and
                   res["status"] in (("observed","not_observed","not_available","confirmed","no_note","recheck_plan","need_current_evidence") if memory else ("observed","not_observed","not_available","confirmed")) and
                   ("amount" not in res or w.integer(res["amount"],1,8)),"cross_result")
        else:
            w.fields(res,"source","call","type","linked_input_tag","recipe","input_per","output","output_per")
            w.need(res["source"]=="live_recipe_manager" and res["call"]==f"call{n-1}"
                   and all(type(res[k]) is str and len(res[k])<128 and re.fullmatch(ITEM,res[k])
                           for k in ("type","linked_input_tag","recipe","output"))
                   and all(w.integer(res[k],1,64) for k in ("input_per","output_per")),"cross_recipe_reply")
            # Only the actual live result for a prior explicit lookup crosses into model messages.
            res={k:res[k] for k in ("type","recipe","input_per","output","output_per")}
    return {"state":state,"last_result":res} | ({k:row[k] for k in ("arm","after_delivery")} if memory else {})


class Lane:
    def __init__(self, home, game, env, *, transport=send):
        self.root=home
        self.path=game/"cross-pack-lane"
        self.model,self._key=(env.get("APPROVED_PRIMARY_"+k) for k in ("MODEL","KEY"))
        self.host,self.route=primary_route(env.get("APPROVED_PRIMARY_URL"),self.model,self._key)
        self.transport=transport
        self.done=threading.Event()
        self.worker=threading.Thread(target=self.loop,daemon=True)
        self.calls=[]
        self.attempts=0
        self.error=None

    def start(self):
        self.path.mkdir(mode=0o700)
        self.worker.start()

    def end(self):
        self.done.set()
        self.worker.join(timeout=4)

    def loop(self):
        messages=[{"role":"system","content":SYSTEM},{"role":"user","content":PROMPT}]
        last=None
        current_recipe=None
        try:
            for n in range(1,MAX+1):
                path=self.path/f"request-{n}.json"
                while not path.is_file():
                    if self.done.wait(.10):return
                w.need(proved(self.root),"cross_provider_not_isolated")
                obs=request_row(path,n)
                if not last:
                    w.need(obs["last_result"]=={},"cross_initial_answer_leak")
                    b=[dict(messages[0],content=SYSTEM+" 当前游戏："+json.dumps(obs["state"],ensure_ascii=False)),
                       messages[1]]
                    messages=b
                else:
                    w.need(("recipe" not in obs["last_result"]) or last[1]=="lookup","cross_unrequested_recipe")
                    if "recipe" in obs["last_result"]:
                        current_recipe=obs["last_result"]
                    msg=obs if current_recipe is None or "recipe" in obs["last_result"] else obs | {
                        "last_observed_live_recipe":current_recipe}
                    # One previous tool/reply pair is sufficient: the active slots and bag are fresh each time.
                    # Carry only a recipe really returned by this same game after a model-requested read.
                    messages=messages[:2]+[
                        {"role":"assistant","content":None,"tool_calls":[last[0]]},
                        {"role":"tool","tool_call_id":last[0]["id"],"content":json.dumps(msg,ensure_ascii=False)}
                    ]
                body=w.canonical({"model":self.model,"messages":messages,"tools":[SCHEMA],
                                  "tool_choice":"auto","max_tokens":OUTPUT_CAP,"stream":False})
                w.need(len(body)<=BODY_CAP,"cross_request_bound")
                self.attempts+=1
                finish,msg,usage=extract(self.transport(self.host,self.route,self._key,body),self.model)
                original,cmd=pick(msg,finish)
                self.calls.append((n,cmd["action"]))
                tmp=self.path/f"response-{n}.tmp"
                w.save(tmp,w.canonical({"id":n,**cmd}))
                tmp.replace(self.path/f"response-{n}.json")
                last=(original,cmd["action"])
        except Exception as exc:
            msg=str(exc)
            self.error=msg if re.fullmatch(r"cross_[a-z_0-9]{1,64}",msg) else "provider_transport_or_schema_failed"
