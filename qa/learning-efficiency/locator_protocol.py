"""Evidence-only workstation memory and an opt-in plain-text QA protocol. No I/O."""
from dataclasses import dataclass
from enum import Enum
import json
import re
from secrets import token_hex

from study import sha

TEXT_LIMIT=320
ROUND_LIMIT=6
THOUGHT_WINDOW_TICKS=1200
ITEM=re.compile(r"[a-z0-9_.-]+:[a-z0-9_./-]+")
CELL=re.compile(r"cell_[0-9a-f]{16}")
OBS=re.compile(r"obs_[0-9a-f]{24}")
IDENTITY=re.compile(r"[A-Za-z0-9_.:/-]{1,128}")
UNKNOWN=frozenset({"unknown","unset","unverified","missing","null","none","undefined","nan"})
FIELDS={
    "discover":{"target":ITEM},
    "read_current":{"target":ITEM,"station":CELL},
    "recall_current":{"target":ITEM},
    "choose":{"station":CELL,"input_id":ITEM,"observation_id":OBS},
    "remember_locator":{"observation_id":OBS},
    "abstain":{},
}


class Mode(Enum):
    TEXT="text_action_v1"
    FUNCTION="native_function_v1"


def known_identity(value,grammar=IDENTITY):
    return (type(value) is str and 0<len(value)<=128 and grammar.fullmatch(value) is not None
            and value.casefold() not in {"na","n/a"} and any(c.isalnum() for c in value)
            and any(c!="0" for c in value if c.isalnum())
            and not UNKNOWN.intersection(re.split(r"[.:/_-]+",value.casefold())))


def no_duplicates(pairs):
    values=dict(pairs)
    if len(values)!=len(pairs):
        raise ValueError("duplicate")
    return values


def read_action(raw):
    if (type(raw) is not str or not 2<=len(raw)<=TEXT_LIMIT
            or any(not 32<=ord(ch)<=126 or ch=="\\" for ch in raw)):
        raise ValueError("not a bounded single ASCII JSON object")
    return json.loads(raw,object_pairs_hook=no_duplicates)


@dataclass(frozen=True)
class Route:
    recipe_id:str
    input_id:str
    consume:int
    yield_count:int


@dataclass(frozen=True)
class Station:
    ref:str          # scoped opaque handle for this placement
    placement:str    # independently verified placement identity, never the recipe ID
    kind:str
    route:Route
    material_count:int
    powered:bool
    output_clear:bool


@dataclass(frozen=True)
class View:
    world:str       # stable trusted world/clone scope, distinct from a chunk position
    dimension:str
    owner:str
    companion:str
    epoch:int
    tick:int
    source_digest:str
    target:str
    station:Station

    @property
    def scope(self):
        return (self.world,self.dimension,self.owner,self.companion,self.target)

    @property
    def stable_key(self):
        # A tick or capture digest alone is not a semantic change. State used for a decision is.
        return (self.scope,self.epoch,self.station)


@dataclass(frozen=True)
class HostCapture:
    """Host snapshot: structurally checked, not by itself a live-read attestation."""
    view:View
    authority_epoch:int
    sample_seq:int

    def __post_init__(self):
        if (type(self.view) is not View or any(type(x) is not int or not 0<=x<2**63
                for x in (self.authority_epoch,self.sample_seq,self.view.tick,self.view.epoch))
                or type(self.view.source_digest) is not str or not re.fullmatch(r"[a-f0-9]{64}",self.view.source_digest)):
            raise ValueError("invalid host capture")
        view=self.view
        if not (known_identity(view.world) and known_identity(view.dimension,ITEM)
                and known_identity(view.owner) and known_identity(view.companion) and known_identity(view.target,ITEM)):
            raise ValueError("unknown host capture identity")
        c=view.station
        if (type(c) is not Station or not known_identity(c.ref,CELL) or c.ref=="cell_"+"0"*16
                or not known_identity(c.placement) or not known_identity(c.kind,ITEM)
                or type(c.powered) is not bool or type(c.output_clear) is not bool
                or type(c.material_count) is not int or c.material_count<0 or type(c.route) is not Route
                or not known_identity(c.route.recipe_id,ITEM) or not known_identity(c.route.input_id,ITEM)
                or any(type(k) is not int or k<=0 for k in (c.route.consume,c.route.yield_count))):
            raise ValueError("unknown machine, route or operating state")


class ReadOrigin(Enum):
    CACHE="cache_or_replay"
    LOGICAL_SERVER="trusted_logical_server_read"


@dataclass(frozen=True)
class BridgeRead:
    """An attestation from the configured adapter; passive/cache data is the default."""
    view:View
    origin:ReadOrigin=ReadOrigin.CACHE
    challenge:str|None=None
    native_read_seq:int|None=None


class HostSampler:
    """Installed once by the host; model and precheck callers cannot supply samples."""
    def __init__(self,read_once):
        if not callable(read_once):
            raise ValueError("trusted bridge reader required")
        self._read_once=read_once
        self._epoch=-1
        self._native_seq=-1
        self._last_digest=None

    def _sample_live(self,prior):
        epoch=prior.authority_epoch
        if epoch<self._epoch:
            raise ValueError("stale sampler epoch")
        challenge=token_hex(16)
        read=self._read_once(challenge)  # one trusted logical-server operation; no fallback
        last=self._native_seq if epoch==self._epoch else -1
        if (type(read) is not BridgeRead or read.origin is not ReadOrigin.LOGICAL_SERVER
                or read.challenge!=challenge or type(read.native_read_seq) is not int
                or not last<read.native_read_seq<2**63 or type(read.view) is not View
                or read.view.source_digest in (prior.view.source_digest,self._last_digest)):
            raise ValueError("no fresh attested native read")
        sample=HostCapture(read.view,epoch,prior.sample_seq+1)
        self._epoch=epoch
        self._native_seq=read.native_read_seq
        self._last_digest=read.view.source_digest
        return sample

@dataclass(frozen=True)
class Locator:
    ref:str
    placement:str
    kind:str
    evidence_commitment:str


class Notebook:
    """Local store for the prototype; it holds no recipe/material/permission or model text."""
    def __init__(self):
        self._notes={}

    def locate(self,scope):
        return self._notes.get(scope)

    def put_verified(self,scope,note):
        current=self._notes.get(scope)
        if current is not None and (current.ref,current.placement,current.kind)==(note.ref,note.placement,note.kind):
            return False
        self._notes[scope]=note
        return True


class Session:
    """Host-managed capture sequence. Model replies never publish or rebind authority."""
    def __init__(self,*,mode,capture,notebook,session,sampler=None):
        if (not isinstance(mode,Mode) or type(capture) is not HostCapture
                or (sampler is not None and type(sampler) is not HostSampler)):
            raise ValueError("explicit mode and host capture required")
        self.mode=mode
        self._sampler=sampler
        self._capture=capture
        self._window=0
        self._authorized=True
        self.book=notebook
        self.session=session
        self.replies=0
        self.dispatches=0
        self.notebook_reads=0
        self.native_reads=0
        self.write_calls=0
        self.choices=[]
        self.wrong_material=0
        self.protocol_rejections=0
        self.closed=False
        self._observed={}
        self._accepted=None

    @property
    def view(self):
        return self._capture.view

    def _invalidate(self):
        self._window+=1
        self._observed.clear()
        self._accepted=None

    def revoke_authority(self):
        """Explicit host revocation. Publishing a sample cannot restore this authority."""
        if self._authorized:
            self._authorized=False
            self._invalidate()

    def publish_capture(self,capture):
        """Reject delayed/replayed samples. A confirmed scope or timeline break fails closed."""
        if type(capture) is not HostCapture or not self._authorized:
            raise ValueError("host authority not available")
        prior=self._capture
        if capture.authority_epoch>prior.authority_epoch:
            self.revoke_authority()
            raise ValueError("unbound future authority epoch")
        if capture.authority_epoch!=prior.authority_epoch or capture.sample_seq<=prior.sample_seq:
            raise ValueError("stale host sample or wrong epoch")
        view=capture.view
        if view.scope!=prior.view.scope or view.tick<prior.view.tick or view.epoch<prior.view.epoch:
            self.revoke_authority()
            raise ValueError("world, identity or native timeline changed; explicit rebind required")
        if view.stable_key!=prior.view.stable_key:
            self._invalidate()
        self._capture=capture

    def restart_authority(self,capture):
        """Explicit host reauthorization; never unclose the model protocol or reset its budget."""
        if type(capture) is not HostCapture or capture.authority_epoch!=self._capture.authority_epoch+1:
            raise ValueError("a new authority epoch is required")
        self._invalidate()
        self._capture=capture
        self._authorized=True

    def _usable(self,oid):
        seen=self._observed.get(oid)
        return (seen is not None and self._authorized and seen[0]==self._window
                and 0<=self.view.tick-seen[1]<=THOUGHT_WINDOW_TICKS)

    def precheck_execution(self,observation_id):
        """Host-only fresh read. Reports a check, never an execution command or permit."""
        before=self._accepted
        if before!=(observation_id,self._window) or not self._usable(observation_id):
            return {"status":"verified_decision_required"}
        if self._sampler is None:
            return {"status":"fresh_read_not_confirmed"}
        try:
            self.publish_capture(self._sampler._sample_live(self._capture))
        except Exception:
            return {"status":"fresh_read_not_confirmed"}
        if self._accepted!=before or not self._usable(observation_id):
            return {"status":"current_conditions_changed"}
        return {"status":"current_conditions_rechecked","execution_authorized":False}

    def _step(self,mode,action_factory,finish,refused,has_tool_frame):
        if self.closed or self.replies>=ROUND_LIMIT:
            return {"status":"closed"}
        if not self._authorized:
            return {"status":"host_authority_required"}
        self.replies+=1
        if refused or finish=="content_filter":
            self.closed=True
            self._accepted=None
            self.protocol_rejections+=1
            return {"status":"provider_refusal_or_filter"}
        if self.mode is not mode or (mode is Mode.TEXT and (finish!="stop" or has_tool_frame)):
            self.closed=True
            self._accepted=None
            self.protocol_rejections+=1
            return {"status":"protocol_mismatch_or_incomplete"}
        try:
            order=action_factory()
            name=order.get("action") if type(order) is dict else None
            fields=FIELDS.get(name) if type(name) is str else None
            if fields is None or set(order)!={"action",*fields} or any(
                    type(order[k]) is not str or len(order[k])>128 or not p.fullmatch(order[k]) for k,p in fields.items()):
                raise ValueError("not a listed action")
        except (TypeError,ValueError,RecursionError):
            self.closed=True
            self._accepted=None
            self.protocol_rejections+=1
            return {"status":"invalid_action"}
        return self._apply(name,order)

    def receive_text(self,content,*,finish,refused=False,has_tool_frame=False):
        """A plain completion only; the verified transport must separately flag refusals."""
        return self._step(Mode.TEXT,lambda:read_action(content),finish,refused,has_tool_frame)

    def receive_function(self,order,*,refused=False):
        """Only feed host-decoded native tool actions here, never raw provider responses."""
        return self._step(Mode.FUNCTION,lambda:order,"tool_calls",refused,False)

    def _read(self,station,source):
        view=self.view
        c=view.station
        if station!=c.ref:
            return {"status":"locator_not_current"}
        self.native_reads+=1
        if not c.powered or not c.output_clear or c.material_count<c.route.consume:
            return {"status":"no_current_viable_route"}
        route=c.route
        data={"status":"current_route","station":c.ref,"target":view.target,"recipe_id":route.recipe_id,
              "input_id":route.input_id,"consume":route.consume,"yield":route.yield_count}
        oid="obs_"+sha({"session":self.session,"cut":view.source_digest,"epoch":view.epoch,
                        "tick":view.tick,"scope":view.scope,"placement":c.placement,
                        "authority":self._capture.authority_epoch,"sample":self._capture.sample_seq,"window":self._window,
                        "read":self.dispatches,"fact":data})[:24]
        self._observed[oid]=(self._window,view.tick,source,view.source_digest)
        return data|{"observation_id":oid}

    def _apply(self,name,order):
        view=self.view
        cell=view.station
        if self._accepted is not None and not self._usable(self._accepted[0]):
            self._accepted=None
        if self._accepted is not None and name!="remember_locator":
            self.closed=True
            self.protocol_rejections+=1
            return {"status":"decision_already_verified"}
        if name=="abstain":
            self.choices.append((False,self.dispatches,"abstain"))
            self.closed=True
            return {"status":"abstained"}
        if name=="choose":
            oid=order["observation_id"]
            selected=order["input_id"]
            self.wrong_material+=int(selected!=cell.route.input_id)
            ok=self._usable(oid) and order["station"]==cell.ref and selected==cell.route.input_id
            source=self._observed[oid][2] if ok else "verification_failed"
            self.choices.append((ok,self.dispatches,source if ok else "verification_failed"))
            if ok:
                self._accepted=(oid,self._window)
            return {"status":"verified_decision" if ok else "unverified_decision"}
        self.dispatches+=1  # includes unsuccessful tools and note writes
        if name=="remember_locator":
            self.write_calls+=1
            oid=order["observation_id"]
            if self._accepted!=(oid,self._window) or not self._usable(oid):
                return {"status":"no_verified_locator"}
            saved=self.book.put_verified(view.scope,Locator(cell.ref,cell.placement,cell.kind,sha(
                {"observation":oid,"capture":self._observed[oid][3],"placement":cell.placement})))
            self.closed=True
            return {"status":"locator_saved" if saved else "locator_unchanged"}
        if order["target"]!=view.target:
            return {"status":"target_not_in_scope"}
        if name=="discover":
            return {"status":"station_located","station":cell.ref}
        if name=="read_current":
            return self._read(order["station"],"directory_or_known_station")
        self.notebook_reads+=1
        note=self.book.locate(view.scope)
        if note is None or (note.ref,note.placement,note.kind)!=(cell.ref,cell.placement,cell.kind):
            return {"status":"no_current_locator"}
        return self._read(note.ref,"refreshed_locator")

    def score(self):
        first=self.choices[0] if self.choices else None
        success=next((x for x in self.choices if x[0]),None)
        return {"reply_rounds":self.replies,"dispatched_tools":self.dispatches,"notebook_queries":self.notebook_reads,
                "current_reads":self.native_reads,"registration_tool_calls":self.write_calls,
                "decision_attempts":len(self.choices),"first_decision_correct":bool(first and first[0]),
                "rejected_decisions":sum(not x[0] for x in self.choices),"wrong_material_attempts":self.wrong_material,
                "tool_calls_to_verified_decision":success[1] if success else None,
                "verified_source":success[2] if success else None,"protocol_rejections":self.protocol_rejections}
