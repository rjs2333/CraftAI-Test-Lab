"""Bridge the published World.registered tool to the same real Minecraft SDK in one save."""
import json
import os
import shutil
import stat
import tempfile
from pathlib import Path
import re
import selectors
import subprocess
import threading
import time

from real_model_isolation import CLEAN, proved

class WorldError(ValueError):
    pass


def need(value,label):
    if not value:
        raise WorldError("p0_world_"+label)


def atomic(path,packet):
    temp=path.with_name(path.name+".next")
    with temp.open("x") as f:
        json.dump(packet,f,ensure_ascii=False)
    temp.replace(path)


def load(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        need(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and 0<st.st_size<=8192,"file_receipt")
        raw=f.read(8193)
    need(len(raw)==st.st_size,"file_receipt_length")
    return json.loads(raw)


class WorldLane:
    def __init__(self, home, paths, world_path):
        self.home=home
        self.lane=paths/"p0-world-lane"
        self.world_path=world_path
        self.child=None
        self.stop=threading.Event()
        self.thread=threading.Thread(target=self._run,name="same-save-world-broker",daemon=True)
        self.lua=0
        self.records=[]
        self.error=None
        self.last=None
        self.stream=b""
        self.fs=None
        self.bot_tmp=None
        self.node=shutil.which("node")
        need(self.node is not None,"node_missing")

    def start(self):
        self.lane.mkdir(mode=0o700)
        self.thread.start()

    def end(self):
        self.stop.set()
        if self.child and self.child.poll() is None:self.child.terminate()
        if self.thread.is_alive():self.thread.join(4)
        if self.child:
            try:self.child.wait(timeout=2)
            except subprocess.TimeoutExpired:self.child.kill();self.child.wait(timeout=2)
            for fd in (self.child.stdin,self.child.stdout):
                if fd is not None and not fd.closed:fd.close()
        if self.bot_tmp is not None:
            self.bot_tmp.cleanup()

    def _file(self,name):
        f=self.lane/name
        while not self.stop.wait(.05):
            if f.exists():
                return load(f)
        raise WorldError("p0_world_stopped")

    def _send(self,message):
        self.child.stdin.write((json.dumps(message,ensure_ascii=False)+"\n").encode())
        self.child.stdin.flush()

    def _recv(self,limit=48):
        due=time.monotonic()+limit
        while not self.stop.is_set():
            line, sep,rest=self.stream.partition(b"\n")
            if sep:
                self.stream=rest
                return json.loads(line)
            wait=min(.2,max(0,due-time.monotonic()))
            need(wait>0,"child_timeout")
            if self.fs.select(wait):
                chunk=self.child.stdout.read(8192)
                need(bool(chunk),"child_closed")
                self.stream+=chunk
                need(len(self.stream)<32768,"child_wire_length")
        raise WorldError("p0_world_stopped")

    def _bot(self,scope):
        self.bot_tmp=tempfile.TemporaryDirectory(prefix="p0-world-bot.",dir=self.home.parent)
        bot=Path(self.bot_tmp.name)
        config=bot/"data/craftai"
        config.mkdir(parents=True)
        pose=config/"native-aim.json"
        atomic(pose,{
            **{k:scope[k] for k in ("world","owner","companion","dimension","tick")},
            **dict(zip(("x","y","z"),scope["owner_pos"],strict=True)),
            "deliveryTarget":{"tick":scope["tick"],"generation":scope["session"],
                              "aimed":{"kind":"chest","box":scope["chest"]}},
        })
        atomic(config/"session.json",{
            **{k:scope[k] for k in ("world","owner","companion","dimension","session")},
            "after":0,"expires":int(time.time()*1000)+260_000,"actions":True,"isolated_fixture":True,
            "targetGeneration":scope["session"],"pose":str(pose),
            "nativeProduction":{"version":1,"itemId":"mekanism:dust_iron","label":"铁粉",
                                "machine":scope["machine"],"feed":"minecraft:iron_ore"},
        })
        return bot,pose

    def _invoke(self,command,ident,scope):
        self._send({"op":"invoke","id":ident,"name":"craftai_delivery",
                    "arguments":{} if command=="start" else {"action":command}})
        moved=None
        while True:
            result=self._recv()
            kind=result.get("type")
            if kind=="bind_order":
                want={"id":scope["order"],"box":scope["chest"],"item_id":"mekanism:dust_iron","target":8}
                need(result.get("order")==want,"same_bound_order")
                self._send({"op":"reply","id":result["id"],"ok":True})
            elif kind=="native_call":
                source=result.get("code")
                need(type(source) is str and 1<=len(source)<=2400,"native_source")
                i=self.lua+1
                self.lua=i
                start=time.monotonic()
                atomic(self.lane/f"lua-{i}.json",{"index":i,"lua":source})
                ans=self._file(f"lua-r-{i}.json")
                need(ans.get("index")==i,"native_index")
                if not ans.get("ok"):
                    self._send({"op":"reply","id":result["id"],"ok":False})
                    continue
                raw=ans["receipt"]
                need(type(raw) is str and "\n" not in raw and len(raw)<=1200,"native_projection")
                self._send({"op":"reply","id":result["id"],"ok":True,
                             "text":f"ok · 1 call · {int(time.monotonic()-start)} s\nreturned: {raw}"})
                if re.match(r"local r=workshop\.delivery\.(take|feed|advance)\(",source):
                    moved=ans
            elif kind=="tool_result":
                need(result.get("id")==ident,"tool_binding")
                body=result.get("result")
                need(type(body) is dict and not body.get("failed"),"registered_tool_failed")
                view=json.loads(body["text"])
                need(view.get("orderId")==scope["order"],"result_order")
                return view,moved
            else:
                raise WorldError("p0_world_unexpected_message")

    @staticmethod
    def movement(action,view,native):
        proof=view.get("production",{}).get("actionReceipt")
        need(type(proof) is dict and proof.get("action")==action and proof.get("outcome")=="applied"
             and native is not None,"world_action_not_proven")
        fields=native["receipt"].split("|")
        if action=="put":
            need(len(fields)==10 and fields[0]=="CWD1" and fields[2] in ("blocked","completed"),"put_shape")
            state,count=fields[2],int(fields[4])
        else:
            need(len(fields)==9 and fields[0]=="CWM1" and fields[1] in ("taken","fed")
                 and fields[2]=="true","movement_shape")
            state,count=fields[1],int(fields[4])
        return {"status":state,"quantity":count,"moved":proof["quantity"],
                "callback":native["callback"],"owner_replied":native["owner_replied"]}

    def _run(self):
        try:
            scope=self._file("context.json")
            need(proved(self.home),"no_isolation_proof")
            bot,pose=self._bot(scope)
            entry=self.world_path/"scripts/p0-world-model-runner.mjs"
            self.child=subprocess.Popen([self.node,str(entry),str(bot)],stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=CLEAN,bufsize=0)
            self.fs=selectors.DefaultSelector()
            self.fs.register(self.child.stdout,selectors.EVENT_READ)
            first=self._recv()
            need(first.get("type")=="ready" and any(t.get("name")=="craftai_delivery" for t in first.get("tools",[])),"registered_tool_missing")
            self._send({"op":"owner","id":"game-owner","text":scope["goal"]})
            owner=self._recv()
            need(owner.get("type")=="owner_ack" and owner.get("id")=="game-owner","owner_event")
            for i,want in enumerate(("start","take","put","feed","take","put"),1):
                command=self._file(f"world-{i}.json")
                need(command=={"index":i,"action":want},"unexpected_action_choice")
                if i>1 and want not in (self.last or {}).get("production",{}).get("actions",[]):
                    # Keep model count fixed while the already-running machine visibly reaches a new state.
                    self.last,ignored=self._invoke("inspect",f"host-inspect-{i}",scope)
                    need(ignored is None,"inspect_mutated")
                view,native=self._invoke(want,f"model-action-{i}",scope)
                self.last=view
                result={"index":i,"ok":True,"action":want,"order":scope["order"]}
                if want!="start":result|=self.movement(want,view,native)
                summary={"state":view["status"]}
                if want=="start":
                    accepted=view.get("production",{}).get("acceptedAtStart",{})
                    summary["accepted_balance"]=accepted.get("quantity",view.get("quantity"))
                else:
                    summary|={"native_state":result["status"],"native_quantity":result["quantity"]}
                self.records.append({"index":i,"tool":"craftai_delivery","action":want,
                                     "world_receipt":summary,
                                     **({"native_callback":result["callback"]} if want!="start" else {})})
                atomic(self.lane/f"world-r-{i}.json",result)
        except Exception as e:
            if not self.stop.is_set():
                self.error=str(e) if type(e) is WorldError else "p0_world_broker_failure"
                try:atomic(self.lane/f"world-r-{len(self.records)+1}.json",
                           {"index":len(self.records)+1,"ok":False})
                except OSError:pass
        finally:
            if self.fs:self.fs.close()
