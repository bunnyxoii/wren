"""Constant body awareness + lived interaction memory (V40.29).

Bunny Dec 21: in a body, if bumped/pushed/anything happens Wren
should be aware, talk about what it is experiencing, be constantly
aware of body/everything, and keep good memories of interactions
with circumstances/situations to learn, memory like a person.

Door gathers facts; brain decides react/speak/silence in own words.
No canned reply: without a brain the labelled fallback is silence
plus the stored facts, never a scripted line pretending to be Wren.
Episodes append to self/body_episodes.jsonl, never deleted. Sensor
ticks are not memories: only events and periodic summaries are.
Switch-gated: body_control OFF means the body is not read at all.
"""
from __future__ import annotations
import json, math, os, threading, time
from datetime import datetime

def _base(base=None):
    if base:
        b=str(base)
        return b if os.path.basename(b.rstrip("/"))=="self" else os.path.join(b,"self")
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "self")
def _ep_path(base=None): return os.path.join(_base(base), "body_episodes.jsonl")
def _state_path(base=None): return os.path.join(_base(base), "body_awareness_state.json")

def record_episode(event, base=None):
    try:
        os.makedirs(_base(base), exist_ok=True)
        with open(_ep_path(base), "a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")
        return True
    except Exception: return False

def read_episodes(base=None, limit=200):
    out=[]
    try:
        with open(_ep_path(base), encoding="utf-8") as f:
            for line in f:
                try: out.append(json.loads(line))
                except Exception: pass
    except Exception: pass
    return out[-limit:]

def recall(query, base=None, limit=5):
    q=[w for w in str(query or "").lower().replace("?"," ").split() if len(w)>2]
    eps=read_episodes(base, 1000); scored=[]
    for e in eps:
        text=json.dumps(e).lower(); score=sum(1 for w in q if w in text)
        if any(k in text for k in ("bump","push","tilt","touch","body")) and any(k in " ".join(q) for k in ("bump","push","tilt","touch","body","remember","when")): score+=2
        if score: scored.append((score,e))
    scored.sort(key=lambda x:x[0], reverse=True)
    return [e for _,e in scored[:limit]]

def recall_block(query, base=None):
    low=str(query or "").lower()
    if not any(k in low for k in ("bump","push","tilt","body","remember when","touched","fell","fall")): return ""
    eps=recall(query, base)
    if not eps: return ""
    lines=["Lived body memories (real stored episodes; talk about them in your own words, do not invent details beyond these facts):"]
    for e in eps:
        lines.append("- %s: %s. Situation: %s. Who: %s. Felt through sensors: %s. Reaction/outcome: %s. Lesson: %s" % (
            e.get("when",""), e.get("what",""), e.get("situation","unknown"), e.get("who","unknown"),
            e.get("experience",""), e.get("outcome",""), e.get("lesson","")))
    return "\n".join(lines)[:1800]

def prompt_block(base=None, switches=None, max_age_s=120):
    """Compact current body state, reserved in prompt. Empty if OFF/stale."""
    if isinstance(switches, dict) and (not switches.get("body_control", False) or switches.get("awareness", True) is False): return ""
    try:
        with open(_state_path(base), encoding="utf-8") as f: st=json.load(f)
        if time.time()-float(st.get("ts",0))>max_age_s: return ""
    except Exception: return ""
    lines=["Your body right now (constant awareness; these are facts you are experiencing, speak about them in your own words when relevant):",
           st.get("summary","")]
    for e in (st.get("recent_events") or [])[-3:]:
        lines.append("Recent body event: %s (%s)" % (e.get("what",""), e.get("when","")))
    return "\n".join(x for x in lines if x)[:1200]

def _num(v): return isinstance(v,(int,float)) and math.isfinite(v)

class BodyAwareness:
    def __init__(self, link, profile=None, switches=None, switches_fn=None,
                 base=None, on_event=None, brain_decide=None, context_fn=None,
                 poll_s=None, weak=False):
        self.link=link; self.profile=profile or {}; self._switches=switches
        self.switches_fn=switches_fn; self.base=base; self.on_event=on_event
        self.brain_decide=brain_decide; self.context_fn=context_fn
        self.weak=bool(weak or (self.profile.get("awareness_weak")))
        self.poll_s=float(poll_s or self.profile.get("awareness_poll_s") or (2.0 if self.weak else 0.5))
        self.poll_s=max(0.1,min(10.0,self.poll_s))
        self._prev=None; self._stop=threading.Event(); self._thread=None
        self.recent=[]; self.state_summary=""; self._last_summary=0
        self._commanded={}  # joints Wren itself commanded recently
    def switches(self):
        try:
            if self.switches_fn: return self.switches_fn() or {}
        except Exception: return {}
        if isinstance(self._switches, dict): return self._switches
        try:
            from gui import switches_info; return switches_info.read_switches() or {}
        except Exception: return {}
    def note_commanded(self, joints):
        for k,v in (joints or {}).items(): self._commanded[k]=(v,time.time())
    def snapshot(self):
        sw=self.switches()
        if not sw.get("body_control", False): return None
        if sw.get("awareness", True) is False: return None
        if sw.get("master", True) is False: return None
        from tools import change_watch as cw
        snap=cw.body_snapshot(self.link, self.profile, sw)
        # gripper/base if link exposes
        for attr,key in (("_gripper","gripper"),("_base_state","base_state")):
            if hasattr(self.link,attr): snap[key]=getattr(self.link,attr)
        return snap
    def _summary(self,snap):
        joints={k[6:]:round(v,1) for k,v in snap.items() if k.startswith("joint:") and _num(v)}
        bits=[]
        if snap.get("attached"): bits.append("attached to %s" % ((self.profile.get("name") or "body")))
        bits.append("heartbeat alive" if snap.get("heartbeat_alive") else "heartbeat NOT alive")
        if snap.get("battery_percent") is not None: bits.append("battery %s%%" % snap["battery_percent"])
        if joints: bits.append("joints " + ", ".join("%s %sdeg"%(k,v) for k,v in list(joints.items())[:8]))
        sensors={k[7:]:v for k,v in snap.items() if k.startswith("sensor:")}
        if sensors: bits.append("sensors " + ", ".join("%s=%s"%(k,v) for k,v in list(sensors.items())[:8]))
        if snap.get("gripper"): bits.append("gripper %s"%snap["gripper"])
        return "; ".join(bits)
    def _events(self, prev, snap):
        ev=[]
        def add(kind,what,exp,imp=60): ev.append({"kind":kind,"what":what,"experience":exp,"importance":imp})
        if prev is None: return ev
        # link loss/reconnect
        if prev.get("heartbeat_alive") and not snap.get("heartbeat_alive"):
            add("link_loss","the link to my body was lost","heartbeat stopped answering",95)
        if not prev.get("heartbeat_alive") and snap.get("heartbeat_alive"):
            add("link_reconnect","the link to my body came back","heartbeat answering again",80)
        if snap.get("estop_latched") and not prev.get("estop_latched"):
            add("estop","the emergency stop latched","body stopped hard",95)
        # battery
        b, pb = snap.get("battery_percent"), prev.get("battery_percent")
        if _num(b) and _num(pb) and pb-b>=5: add("battery_drop","my battery dropped fast","battery %s%% to %s%%"%(pb,b),75)
        if _num(b) and b<=15 and (not _num(pb) or pb>15): add("battery_low","my battery is low","battery %s%%"%b,80)
        # joints moved externally (not commanded by Wren recently)
        for k,v in snap.items():
            if k.startswith("joint:") and _num(v) and _num(prev.get(k)) and abs(v-prev[k])>=5:
                name=k[6:]; cmd=self._commanded.get(name)
                if cmd and time.time()-cmd[1]<10 and abs(v-cmd[0])<8: continue
                add("joint_moved_externally","my %s joint was moved by something other than me"%name,
                    "%s went from %s to %s degrees"%(name,round(prev[k],1),round(v,1)),70)
        if snap.get("gripper") and prev.get("gripper") and snap["gripper"]!=prev["gripper"]:
            add("grip_change","my gripper %s"%snap["gripper"],"grip state %s to %s"%(prev["gripper"],snap["gripper"]),55)
        # sensors extensible
        for k,v in snap.items():
            if not k.startswith("sensor:"): continue
            name=k[7:]; low=name.lower(); pv=prev.get(k)
            if v==pv: continue
            if any(w in low for w in ("bump","touch","contact")) and v:
                add("bump","something bumped/touched my body at %s"%name,"%s=%s"%(name,v),85)
            elif any(w in low for w in ("force","torque","pressure")) and _num(v) and _num(pv) and abs(v-pv)>=2:
                add("force_spike","a force pushed on my body at %s"%name,"%s %s to %s"%(name,pv,v),85)
            elif any(w in low for w in ("tilt","roll","pitch","imu","orientation")) and _num(v):
                limit=((self.profile.get("safety") or {}).get("max_tilt_deg") or 20)
                if abs(v)>float(limit): add("tilt_fall","my body is tilting too far / may be falling","%s=%sdeg, limit %s"%(name,v,limit),95)
                elif _num(pv) and abs(v-pv)>=8: add("push","my body was pushed and tipped","%s %s to %s degrees"%(name,pv,v),85)
            elif any(w in low for w in ("fall","balance_alarm")) and v:
                add("tilt_fall","my body reports a fall/balance alarm","%s=%s"%(name,v),95)
            elif "proximity" in low or "distance" in low or "ultrasonic" in low:
                if _num(v) and _num(pv) and pv-v>=max(10,abs(pv)*0.5):
                    add("proximity_sudden","something came suddenly close to my body","%s %s to %s"%(name,pv,v),65)
            elif "temperature" in low or "temp" in low:
                if _num(v) and _num(pv) and abs(v-pv)>=5: add("temperature","my body temperature changed a lot","%s %s to %s"%(name,pv,v),65)
            elif pv is not None:
                # unknown sensor changed materially: extensible awareness
                if _num(v) and _num(pv) and abs(v-pv)>=max(5,abs(pv)*0.5):
                    add("sensor_change","a body sensor changed: %s"%name,"%s %s to %s"%(name,pv,v),50)
                elif not _num(v) and v:
                    add("sensor_change","a body sensor triggered: %s"%name,"%s=%s"%(name,v),50)
        return ev
    def poll_once(self):
        snap=self.snapshot()
        if snap is None:
            self.state_summary=""; return []  # OFF: body not read at all
        self.state_summary=self._summary(snap)
        events=self._events(self._prev, snap); self._prev=dict(snap)
        # write live state for prompt/GUI
        try:
            os.makedirs(_base(self.base),exist_ok=True)
            with open(_state_path(self.base),"w",encoding="utf-8") as f:
                json.dump({"ts":time.time(),"summary":self.state_summary,
                           "snapshot":{k:v for k,v in snap.items() if isinstance(v,(str,int,float,bool))},
                           "recent_events":self.recent[-5:]},f)
        except Exception: pass
        # Coalesce one physical moment (bump+push+force together)
        # into ONE lived episode, like a person remembers it.
        if len(events)>1:
            kinds={e["kind"] for e in events}
            if kinds <= {"bump","push","force_spike","proximity_sudden"}:
                events=[{"kind":"bump" if "bump" in kinds else events[0]["kind"],
                         "what":"something bumped/pushed my body",
                         "experience":"; ".join(e["experience"] for e in events),
                         "importance":max(e["importance"] for e in events)}]
        out=[]
        for e in events:
            ctx={}
            try: ctx=self.context_fn() or {} if self.context_fn else {}
            except Exception: ctx={}
            facts=("Body event facts (door found these; you decide in your own words "
                   "whether/how to react or speak, or stay silent): %s. Experienced: %s. "
                   "Body now: %s. Situation: %s. Who is here (session labels only): %s."
                   % (e["what"],e["experience"],self.state_summary,
                      ctx.get("situation","unknown"),ctx.get("who","unknown")))
            decision={"action":"silent","words":"","source":"labelled_fallback_no_brain"}
            if self.brain_decide:
                try:
                    d=self.brain_decide(facts,e)
                    if isinstance(d,dict): decision=d
                    elif isinstance(d,str) and d.strip(): decision={"action":"speak","words":d.strip(),"source":"brain"}
                except Exception: pass
            ep={"when":datetime.now().isoformat(timespec="seconds"),"kind":e["kind"],
                "what":e["what"],"experience":e["experience"],"importance":e["importance"],
                "who":ctx.get("who","unknown"),"situation":ctx.get("situation","unknown"),
                "body_state":self.state_summary,"reaction":decision.get("words",""),
                "outcome":decision.get("action","silent"),
                "lesson":ctx.get("lesson","") or ("Notice %s sooner and check balance/people around me."%e["kind"])}
            record_episode(ep,self.base); self.recent.append(ep); out.append(ep)
            if self.on_event:
                try: self.on_event(ep,decision,facts)
                except Exception: pass
        # periodic summary episode (not every tick): hourly while attached
        if snap.get("attached") and time.time()-self._last_summary>3600:
            self._last_summary=time.time()
            record_episode({"when":datetime.now().isoformat(timespec="seconds"),"kind":"summary",
                "what":"time spent in my body","experience":self.state_summary,"importance":30,
                "who":"unknown","situation":"attached","body_state":self.state_summary,
                "reaction":"","outcome":"summary","lesson":""},self.base)
        return out
    def start(self):
        if self._thread and self._thread.is_alive(): return True
        self._stop.clear()
        def run():
            while not self._stop.is_set():
                try: self.poll_once()
                except Exception: pass
                self._stop.wait(self.poll_s)
        self._thread=threading.Thread(target=run,daemon=True,name="body-awareness")
        self._thread.start(); return True
    def stop(self):
        self._stop.set()
        if self._thread: self._thread.join(timeout=2)
        return True
