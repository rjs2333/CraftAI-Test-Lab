"""A single natural goal, five actual tool choices and one independent readback in one live client; reuse the already-tested primary wire adapter."""
import json
import os
import re
import stat
from pathlib import Path
from real_model_isolation import proved
import sys
import threading

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "bag-gap-protected"))
from client import primary_route, send, extract, BODY_CAP, OUTPUT_CAP  # verified existing adapter
import wire as w
sys.path.pop(0)

GOAL = "把这个箱子的铁粉补到 8 个。"
TOOL = "craftai_delivery"
ACTIONS = ["take", "feed", "put", "inspect"]
SCHEMA = {"type": "function", "function": {"name": TOOL, "description":
    "对当前订单推进一步。take 把机器已有产物取入伴侣背包；put 把伴侣背包的产物放入目标箱；"
    "feed 用原料开启一个新生产批次；inspect 复查现况。只选择实际合适的一步。",
    "parameters": {"type": "object", "properties": {"action": {"type": "string", "enum": ACTIONS}},
                   "additionalProperties": False}}}


def choice(message, finish):
    w.need(finish == "tool_calls" and message.get("content") in ("",None) and
           not message.get("refusal") and not message.get("function_call"),
           "model_no_tool")
    calls = message.get("tool_calls")
    w.need(type(calls) is list and len(calls) == 1, "model_not_one_tool")
    call = calls[0]
    w.fields(call, "id", "type", "function")
    function = call["function"]
    w.fields(function, "name", "arguments")
    w.need(call["type"] == "function" and type(call["id"]) is str
           and re.fullmatch(r"[A-Za-z0-9_-]{1,128}",call["id"]) and function["name"] == TOOL and
           type(function["arguments"]) is str and len(function["arguments"]) <= 192, "model_wrong_tool")
    args = w.parse(function["arguments"])
    if args == {}:
        return "start", call
    w.fields(args, "action")
    w.need(args["action"] in ACTIONS, "model_wrong_action")
    return args["action"], call


def snapshot(data, number):
    w.fields(data, "id", "stock", "ready_output", "companion_stock", "companion_feed")
    w.need(type(data["id"]) is int and data["id"] == number and
           all(w.integer(data[x], 0, 64) for x in
               ("stock", "ready_output", "companion_stock", "companion_feed")), "model_snapshot")
    return {key: data[key] for key in data if key != "id"}


class ModelLane:
    def __init__(self, lane, env, *, transport=send, world_records=None):
        self.lane = lane
        self.model, self.key = (env.get("APPROVED_PRIMARY_"+k) for k in ("MODEL", "KEY"))
        self.host, self.route = primary_route(env.get("APPROVED_PRIMARY_URL"), self.model, self.key)
        self.transport = transport
        self.world_records = world_records
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._run, name="one-save-model-broker", daemon=True)
        self.started = 0
        self.decisions = []
        self.error = None
        self.messages = None
        self.previous = None

    def start(self):
        self.lane.mkdir(mode=0o700)
        self.thread.start()

    def end(self):
        self.stop.set()
        self.thread.join(timeout=4)

    def _request(self, number):
        path = self.lane / f"request-{number}.json"
        while not self.stop.wait(.10):
            if path.is_file():
                w.need(proved(self.lane.parents[2]),"p0_model_no_isolation_proof")
                fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
                with os.fdopen(fd,"rb") as f:
                    st=os.fstat(f.fileno())
                    w.need(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and 0<st.st_size<=1024,
                           "model_snapshot")
                    raw=f.read(1025)
                w.need(len(raw)==st.st_size,"model_snapshot")
                return snapshot(w.parse(raw), number)
        return None

    def _run(self):
        messages = [{"role": "system", "content":
            "你控制 Minecraft 伴侣，以原生观察为准。每回合可调用一个桌宠工具来推进玩家订单。"
            "观测字段：stock 目标箱现数，ready_output 机器就绪产物，"
            "companion_stock 伴侣持有目标物，companion_feed 伴侣持有原料。"
            "新订单还没受理时，调用 craftai_delivery 不带 action 开始；之后每次按游戏真实回执选择一个明确动作。"
            "收到关档证明后，仅输出含整数 chest_total、整数 companion_deposited、整数 remaining、布尔 saved 的 JSON，"
            "不得从目标倒推实际结果，只能采用可信回执。"},
            {"role": "user", "content": GOAL}]
        context = messages
        previous = None
        try:
            for n in range(1,7):
                reading = self._request(n)
                if reading is None:
                    return
                row = {"target_item":"mekanism:dust_iron", "target":8, **reading}
                if previous is None:
                    # No hidden next action or fixed sequence exposed to the model.
                    context = [dict(messages[0], content=messages[0]["content"] +
                        "\n订单尚未受理。当前工位真实观察：" + json.dumps(row, separators=(",", ":"))),messages[1]]
                else:
                    if self.world_records is not None:
                        w.need(len(self.world_records)==n-1,"previous_world_receipt_missing")
                        last=self.world_records[-1]
                        w.need(last["index"]==n-1,"previous_world_receipt_missing")
                        row["previous_world_result"]=last["world_receipt"]
                    context=messages+[
                        {"role":"assistant","content":None,"tool_calls":[previous]},
                        {"role":"tool","tool_call_id":previous["id"],"content":
                             json.dumps(row | {"receipt":"order_started" if n==2 else "previous_action_completed_in_game"},
                                        separators=(",", ":"))},
                    ]
                request = w.canonical({"model":self.model,"messages":context,"tools":[SCHEMA],
                                       "tool_choice":"auto","max_tokens":OUTPUT_CAP,"stream":False})
                w.need(len(request) <= BODY_CAP, "model_body_cap")
                w.need(self.started<6,"model_call_cap")
                self.started += 1  # each request consumes the attempt even if HTTP fails
                finish,msg,usage = extract(self.transport(self.host,self.route,self.key,request),self.model)
                action, previous = choice(msg,finish)
                self.decisions.append({"index":n,"action":action,**usage,"native_read":reading})
                payload = w.canonical({"id":n,"tool":TOOL,"action":action})
                temp = self.lane / f"response-{n}.tmp"
                w.save(temp,payload)
                temp.replace(self.lane / f"response-{n}.json")
            self.messages, self.previous = messages, previous
        except Exception as exc:
            # Fixed diagnostics only. Provider payloads, URL and key never enter public logs, game or artifact.
            err = exc.args[0] if isinstance(exc,w.Rejected) and exc.args else None
            self.error = err if err in {"model_no_tool", "model_not_one_tool", "model_wrong_tool",
                "model_wrong_action", "model_body_cap", "wrong_or_unreported_model",
                "usage_missing_or_out_of_bound", "one_primary_attempt_not_delivered_or_unconfirmed",
                "primary_did_not_return_200", "model_snapshot", "previous_world_receipt_missing"} else "model_broker_failure"


    def final(self, report):
        """The seventh call originates outside the game, after its actual session and Anvil proof."""
        w.need(self.messages is not None and self.previous is not None and self.error is None and
               self.started==6 and len(self.decisions)==6, "model_final_unqualified")
        counts=report["delivery"]
        chest_total,target,companion=(counts.get(k) for k in ("final","target","companion_deposited"))
        w.need(report.get("same_world") is True and report.get("score")=="accept" and
               type(chest_total) is int and type(target) is int and chest_total==target==8 and
               w.integer(companion,0,target) and chest_total==counts.get("initial",0)+counts.get("player_added",0)+companion,
               "model_requires_independent_save")
        saved = {"chest_total":chest_total,"companion_deposited":companion,"remaining":target-chest_total,"saved":True}
        messages = self.messages + [
            {"role":"assistant","content":None,"tool_calls":[self.previous]},
            {"role":"tool","tool_call_id":self.previous["id"],"content":json.dumps(
                saved | {"evidence":"real client exited normally; independent Anvil read verified the target chest"},
                separators=(",",":"))},
        ]
        request = w.canonical({"model":self.model,"messages":messages,"max_tokens":OUTPUT_CAP,"stream":False})
        w.need(len(request)<=BODY_CAP,"model_body_cap")
        self.started += 1
        finish,message,usage = extract(self.transport(self.host,self.route,self.key,request),self.model)
        text = message.get("content")
        w.need(finish=="stop" and not message.get("tool_calls") and not message.get("refusal") and
               type(text) is str and len(text)<=128,"model_final_invalid")
        answer=w.parse(text)
        w.fields(answer,"chest_total","companion_deposited","remaining","saved")
        w.need(all(type(answer[k]) is int for k in ("chest_total","companion_deposited","remaining")) and
               answer["saved"] is True and answer==saved,"model_final_wrong_stock")
        return saved | usage
