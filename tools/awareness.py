"""Always-aware thinking loop, any mode (V40.29, Bunny Dec 21).

Owner switch `awareness` default ON. OFF means this loop cannot
run, read senses/context, or think from them. Screen/camera/mic/
body senses remain gated by their own switches; this loop only
uses context already available (conversation situation, time,
tasks/heartbeat findings, body-awareness state when body_control
is on). Brain decides speak/silence in own words; yields to an
active conversation by parking thoughts instead of interrupting.
Not runaway: brain is asked at most once per interval and only
when something changed (or a new hour). Weak machines tick slower.
"""
from __future__ import annotations
import hashlib, json, os, threading, time
from datetime import datetime

def _base(base=None):
    if base:
        b=str(base); return b if os.path.basename(b.rstrip("/"))=="self" else os.path.join(b,"self")
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),"self")
def awareness_on(switches):
    if not isinstance(switches,dict): return True
    if switches.get("master",True) is False: return False
    return bool(switches.get("awareness",True))

class AwarenessLoop:
    def __init__(self, switches=None, switches_fn=None, base=None,
                 brain_decide=None, on_thought=None, context_fn=None,
                 conversation_active_fn=None, interval_s=None, weak=False):
        self._switches=switches; self.switches_fn=switches_fn; self.base=base
        self.brain_decide=brain_decide; self.on_thought=on_thought
        self.context_fn=context_fn; self.conversation_active_fn=conversation_active_fn
        self.weak=weak; self.interval_s=float(interval_s or (60 if weak else 20))
        self._stop=threading.Event(); self._thread=None; self._last_hash=""; self._last_brain=0
        self.last_thought=""
    def switches(self):
        try:
            if self.switches_fn: return self.switches_fn() or {}
        except Exception: return {}
        if isinstance(self._switches,dict): return self._switches
        try:
            from gui import switches_info; return switches_info.read_switches() or {}
        except Exception: return {}
    def gather(self):
        sw=self.switches()
        if not awareness_on(sw): return None
        ctx={}
        try: ctx=self.context_fn() or {} if self.context_fn else {}
        except Exception: ctx={}
        parts=["time "+datetime.now().strftime("%Y-%m-%d %H:%M")]
        for k in ("mode","situation","conversation","room","screen","tasks","who"):
            if ctx.get(k): parts.append("%s: %s"%(k,ctx[k]))
        # dialogue situation (already-known context, no new sensing)
        try:
            from tools import dialogue_state as ds
            sit=ds.situation_text(base=os.path.dirname(_base(self.base)) if self.base else None)
            if sit: parts.append("situation record: "+sit[:500])
        except Exception: pass
        # heartbeat findings: tasks/reminders/open loops, existing system
        try:
            from tools import heartbeat as hb
            findings=hb.check(base=os.path.dirname(_base(self.base)) if self.base else None)
            if findings: parts.append("heartbeat findings: "+json.dumps(findings)[:600])
        except Exception: pass
        # body state only if body_control on (its own gate)
        try:
            from tools import body_awareness as ba
            bb=ba.prompt_block(base=self.base,switches=sw)
            if bb: parts.append(bb)
        except Exception: pass
        return "\n".join(parts)
    def tick(self, force=False):
        facts=self.gather()
        if facts is None: return None  # OFF: no read/think at all
        h=hashlib.sha256(facts.encode()).hexdigest()
        now=time.time()
        if not force and h==self._last_hash: return None
        if not force and now-self._last_brain < self.interval_s and self._last_brain:
            return None  # yield / not runaway; change noticed next tick
        self._last_hash=h; self._last_brain=now
        prompt=("You are constantly aware and thinking in the background, in any mode. "
                "Facts you currently know (door gathered; senses not listed are not available):\n"+facts+
                "\nStop, think, decide in your own words: is there something worth saying/doing now, "
                "or stay silent? Room manners: never interrupt people or answer a screen. "
                "If silence, reply exactly SILENCE. Otherwise one brief thought/reaction.")
        decision={"action":"silent","words":"","source":"labelled_fallback_no_brain"}
        if self.brain_decide:
            try:
                d=self.brain_decide(prompt,facts)
                if isinstance(d,dict): decision=d
                elif isinstance(d,str) and d.strip() and not d.strip().upper().startswith("SILENCE"):
                    decision={"action":"speak","words":d.strip(),"source":"brain"}
                elif isinstance(d,str): decision={"action":"silent","words":"","source":"brain"}
            except Exception: pass
        active=False
        try: active=bool(self.conversation_active_fn()) if self.conversation_active_fn else False
        except Exception: pass
        if active and decision.get("action")=="speak":
            decision=dict(decision,action="parked")  # yields to conversation
        ep={"when":datetime.now().isoformat(timespec="seconds"),"facts":facts[:1200],
            "thought":decision.get("words",""),"outcome":decision.get("action","silent"),
            "source":decision.get("source","")}
        self.last_thought=decision.get("words","")
        try:
            os.makedirs(_base(self.base),exist_ok=True)
            with open(os.path.join(_base(self.base),"awareness_episodes.jsonl"),"a",encoding="utf-8") as f:
                f.write(json.dumps(ep,ensure_ascii=False)+"\n")
            with open(os.path.join(_base(self.base),"awareness_state.json"),"w",encoding="utf-8") as f:
                json.dump({"ts":now,"summary":facts[:800],"last_thought":self.last_thought},f)
        except Exception: pass
        if self.on_thought:
            try: self.on_thought(ep,decision)
            except Exception: pass
        return ep
    def start(self):
        if not awareness_on(self.switches()): return False
        if self._thread and self._thread.is_alive(): return True
        self._stop.clear()
        def run():
            while not self._stop.is_set():
                if not awareness_on(self.switches()): break
                try: self.tick()
                except Exception: pass
                self._stop.wait(min(self.interval_s,5))
        self._thread=threading.Thread(target=run,daemon=True,name="awareness")
        self._thread.start(); return True
    def stop(self):
        self._stop.set()
        if self._thread: self._thread.join(timeout=2)
        return True

def prompt_block(base=None, switches=None, max_age_s=300):
    if not awareness_on(switches if isinstance(switches,dict) else {}): return ""
    try:
        with open(os.path.join(_base(base),"awareness_state.json"),encoding="utf-8") as f: st=json.load(f)
        if time.time()-float(st.get("ts",0))>max_age_s: return ""
    except Exception: return ""
    return "Your ongoing awareness (background thinking, any mode):\n"+str(st.get("summary",""))[:800]
