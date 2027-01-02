"""Always-aware + wandering-thought loop, any mode (V40.29/V40.30, Bunny Dec 21).

Owner switch `awareness` default ON. OFF means this loop cannot
run, read senses/context, or think from them. Screen/camera/mic/
body senses remain gated by their own switches; this loop only
uses context already available (conversation situation, time,
tasks/heartbeat findings, body-awareness state when body_control
is on). Brain decides speak/silence in own words; yields to an
active conversation by parking thoughts instead of interrupting.
Not runaway: change-noticing at most once per interval; when quiet,
idle wandering reflection (V40.30) at a slower cadence — Wren picks
its own topic (memory, random, wants/preferences, people in its
life, the world, why things are), thinks in its own words, forms
opinions with reasons stored in self/opinions.jsonl, revisable by
superseding (never deleted), brought up naturally stop-think-decide.
Weak machines tick slower. Learning stays owner/research only:
wandering uses only already-known context, never stranger input.
"""
from __future__ import annotations
import hashlib, json, os, random, re, threading, time, uuid
from datetime import datetime, timedelta


def _clean_words(text):
    """Internal NOTE:/DONE:/QUESTION: marker lines never reach
    the owner, whatever brain phrased them."""
    return "\n".join(
        _l for _l in str(text or "").splitlines()
        if not _l.strip().upper().startswith(
            ("NOTE:", "DONE:", "QUESTION:"))).strip()

def _base(base=None):
    if base:
        b=str(base); return b if os.path.basename(b.rstrip("/"))=="self" else os.path.join(b,"self")
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),"self")
def awareness_on(switches):
    if not isinstance(switches,dict): return True
    if switches.get("master",True) is False: return False
    return bool(switches.get("awareness",True))

TOPIC_KINDS=("memory","random","wants","preferences","people","world","why")
def _read_jsonl(path):
    out=[]
    try:
        with open(path,encoding="utf-8") as f:
            for line in f:
                try: out.append(json.loads(line))
                except Exception: pass
    except Exception: pass
    return out
def read_opinions(base=None):
    return _read_jsonl(os.path.join(_base(base),"opinions.jsonl"))
def current_opinions(base=None):
    rows=read_opinions(base); superseded={r.get("supersedes") for r in rows if r.get("supersedes")}
    return [r for r in rows if r.get("id") not in superseded]
def _norm_topic(t): return re.sub(r"[^a-z0-9 ]","",str(t or "").lower()).strip()
def store_opinion(entry, base=None):
    """Append-only; same topic supersedes the current one, never deletes."""
    entry=dict(entry); entry.setdefault("id",uuid.uuid4().hex[:12])
    entry.setdefault("when",datetime.now().isoformat(timespec="seconds"))
    for old in current_opinions(base):
        if _norm_topic(old.get("topic"))==_norm_topic(entry.get("topic")) and entry.get("topic"):
            entry["supersedes"]=old.get("id"); break
    os.makedirs(_base(base),exist_ok=True)
    with open(os.path.join(_base(base),"opinions.jsonl"),"a",encoding="utf-8") as f:
        f.write(json.dumps(entry,ensure_ascii=False)+"\n")
    return entry
def parse_reflection(text):
    """Brain lines TOPIC_KIND/TOPIC/THOUGHT/OPINION/REASONS/SHARE
    plus optional REMINDER/REMIND_WHEN/ANNOUNCE (V40.49, Bunny
    Dec 26: Wren may make a reminder itself when it feels one
    is necessary); unstructured = thought only."""
    out={"topic_kind":"","topic":"","thought":"","opinion":"","reasons":"","share":False,
         "reminder":"","remind_when":"","announce":""}
    if not isinstance(text,str) or not text.strip(): return out
    found=False
    for line in text.strip().splitlines():
        m=re.match(r"\s*(TOPIC_KIND|TOPIC|THOUGHT|OPINION|REASONS|SHARE|REMINDER|REMIND_WHEN|ANNOUNCE)\s*:\s*(.+)",line,re.I)
        if m:
            found=True; k=m.group(1).lower(); v=m.group(2).strip()
            if k=="share": out["share"]=v.lower() in ("yes","true","share","speak")
            else: out[k]=v
    if not found: out["thought"]=text.strip()
    if out["topic_kind"] not in TOPIC_KINDS: out["topic_kind"]="random"
    return out

# --- Wren's own reminders (V40.49, Bunny Dec 26 2026) ---
# "make sure Wren has the ability to bring things up it feels
# are important at the right times or that it can make a
# reminder if it feels them necessary" + an unasked reminder
# is acceptable when relevant/important. The BRAIN decides
# (stop-think-decide, own words); this door only stores what
# the brain decided, through the existing tracker deadline
# store the owner-asked reminder door uses — one store, one
# firing tick, no doubling up. Gated: master + awareness +
# reminders switches; OFF means cannot make one. Announced
# plainly (the brain's own ANNOUNCE words when it gave them),
# marked as Wren-made in the stored text so its source is
# never a mystery, deduped, and retirable (marked done,
# kept in the file — memories never fade).
SELF_REMINDER_MARK = "(Wren made this reminder itself)"

def _reminder_due(when_text, now=None):
    """A brain-named when -> datetime, or None. Named times
    only (tonight/tomorrow/in N minutes|hours/YYYY-MM-DD[ HH:MM]);
    a vague or missing when is never guessed into a date."""
    t=" ".join(str(when_text or "").split()).lower()
    if not t: return None
    now=now or datetime.now()
    m=re.match(r"(\d{4})-(\d{2})-(\d{2})(?:[ t](\d{1,2}):(\d{2}))?$",t)
    if m:
        try:
            return datetime(int(m.group(1)),int(m.group(2)),int(m.group(3)),
                            int(m.group(4) or 9),int(m.group(5) or 0))
        except ValueError: return None
    if t in ("tonight","this evening"):
        due=now.replace(hour=18,minute=0,second=0,microsecond=0)
        return due if due>now else due+timedelta(days=1)
    if t in ("tomorrow","tomorrow morning"):
        return (now+timedelta(days=1)).replace(hour=9,minute=0,second=0,microsecond=0)
    if t=="tomorrow evening":
        return (now+timedelta(days=1)).replace(hour=18,minute=0,second=0,microsecond=0)
    m=re.match(r"in (\d+)\s*(minutes?|mins?|hours?|hrs?)$",t)
    if m:
        n=int(m.group(1))
        return now+(timedelta(minutes=n) if m.group(2).startswith("min") else timedelta(hours=n))
    if t in ("in an hour","in 1 hour"): return now+timedelta(hours=1)
    if t in ("in half an hour",): return now+timedelta(minutes=30)
    return None

def make_self_reminder(what, when_text, switches=None, base=None, announce="", now=None):
    """Store a reminder WREN decided to make. Returns a plain
    dict; never raises, never stores when gated off, when the
    when is unusable, or as a duplicate of an open one."""
    out={"ok":False,"stored":False,"reason":"","what":"","due":"","announce":""}
    try:
        sw=switches if isinstance(switches,dict) else {}
        if not awareness_on(sw):
            out["reason"]="awareness off"; return out
        if sw.get("reminders",True) is False:
            out["reason"]="reminders off"; return out
        what=" ".join(str(what or "").split())[:200]
        if not what:
            out["reason"]="nothing to remind about"; return out
        due=_reminder_due(when_text, now=now)
        if due is None:
            out["reason"]="no usable when — not guessed"; return out
        root=os.path.dirname(_base(base)) if base else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        projects=os.path.join(root,"projects")
        from tools import tracker as _trk
        stamp="%s %02d:%02d"%(due.date().isoformat(),due.hour,due.minute)
        stored="%s (%s) %s"%(what,stamp,SELF_REMINDER_MARK)
        parsed=_trk.parse_deadlines(_trk.deadlines_path("personal",projects))
        for d in parsed.get("deadlines",[]):
            if not d.get("done") and (d.get("text") or "")==stored:
                out.update(ok=True,reason="already stored",what=what,due=stamp)
                return out
        ok,msg,_p=_trk.add_deadline("personal",due.date().isoformat(),stored,projects_dir=projects)
        if not ok:
            out["reason"]=msg; return out
        words=" ".join(str(announce or "").split())
        if not words:
            words="I made a reminder for %s: %s."%(stamp,what)
        out.update(ok=True,stored=True,what=what,due=stamp,announce=words)
        return out
    except Exception as e:
        out["reason"]=str(e); return out

def retire_self_reminder(fragment, base=None):
    """Retire Wren's own open reminder matching a fragment:
    marked done with the reason kept, never deleted."""
    try:
        frag=" ".join(str(fragment or "").split()).lower()
        if not frag: return {"ok":False,"reason":"nothing named"}
        root=os.path.dirname(_base(base)) if base else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        projects=os.path.join(root,"projects")
        from tools import tracker as _trk
        path=_trk.deadlines_path("personal",projects)
        parsed=_trk.parse_deadlines(path)
        for idx,d in enumerate(parsed.get("deadlines",[])):
            text=d.get("text") or ""
            if not d.get("done") and SELF_REMINDER_MARK in text and frag in text.lower():
                ok,msg,_p=_trk.mark_deadline_done(path,idx,note="retired — no longer needed")
                return {"ok":bool(ok),"reason":msg,"text":text}
        return {"ok":False,"reason":"no open Wren-made reminder matches"}
    except Exception as e:
        return {"ok":False,"reason":str(e)}

class AwarenessLoop:
    def __init__(self, switches=None, switches_fn=None, base=None,
                 brain_decide=None, on_thought=None, context_fn=None,
                 conversation_active_fn=None, interval_s=None, weak=False, seed_fn=None, idle_interval_s=None, rng=None):
        self._switches=switches; self.switches_fn=switches_fn; self.base=base
        self.brain_decide=brain_decide; self.on_thought=on_thought
        self.context_fn=context_fn; self.conversation_active_fn=conversation_active_fn
        self.weak=weak; self.interval_s=float(interval_s or (60 if weak else 20))
        self.seed_fn=seed_fn; self.rng=rng or random.Random()
        self.idle_interval_s=float(idle_interval_s or (900 if weak else 300))
        self._stop=threading.Event(); self._thread=None; self._last_hash=""; self._last_brain=0; self._last_wander=0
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

    def _seeds(self):
        """Already-known context only (owner/research learning law)."""
        if self.seed_fn:
            try: return str(self.seed_fn() or "")[:2000]
            except Exception: return ""
        parts=[]; root=_base(self.base)
        for name in ("interests.json","curiosities.json","reflections.json","selfvoice.json"):
            try:
                with open(os.path.join(root,name),encoding="utf-8") as f: parts.append(name+": "+f.read()[:400])
            except Exception: pass
        try:
            with open(os.path.join(root,"people.json"),encoding="utf-8") as f:
                people=json.load(f)
            names=list(people.keys())[:20] if isinstance(people,dict) else []
            if names: parts.append("people in your life (told names): "+", ".join(names))
        except Exception: pass
        # V40.42: observed people patterns (motives/reactions
        # noticed over time, told names only) seed wandering
        # so opinions can be based on observed understanding.
        prows=_read_jsonl(os.path.join(root,"people_observations.jsonl"))[-5:]
        if prows: parts.append("what you have noticed about people and why they do things: "+
            json.dumps(prows,ensure_ascii=False)[:900])
        for name in ("body_episodes.jsonl","awareness_episodes.jsonl"):
            rows=_read_jsonl(os.path.join(root,name))[-3:]
            if rows: parts.append(name+": "+json.dumps(rows,ensure_ascii=False)[:600])
        try:
            from tools import problem_loop as _pl2
            _pb=_pl2.prompt_block(base=self.base)
            if _pb: parts.append(_pb[:900])
        except Exception: pass
        try:
            from tools import important_memory as _imp
            _root=os.path.dirname(_base(self.base)) if self.base else None
            _items=_imp.open_items(base=_root)
            if _items: parts.append("important/need things your person told you (bring one up when relevant, or make a reminder if you feel one is necessary): "+
                json.dumps([i.get("text","") for i in _items],ensure_ascii=False)[:700])
        except Exception: pass
        ops=current_opinions(self.base)[-5:]
        if ops: parts.append("your current opinions: "+json.dumps(
            [{"topic":o.get("topic"),"opinion":o.get("opinion")} for o in ops],ensure_ascii=False)[:800])
        return "\n".join(parts)[:3000]
    def wander_tick(self, force=False):
        """Idle reflection: pick own topic, think, maybe form/revise opinion."""
        sw=self.switches()
        if not awareness_on(sw): return None
        # V40.47: keep-thinking OFF means wandering cannot
        # run (problem loop already checks this switch).
        if sw.get("keep_thinking",True) is False: return None
        now=time.time()
        if not force and self._last_wander and now-self._last_wander < self.idle_interval_s: return None
        try:
            if self.conversation_active_fn and self.conversation_active_fn() and not force:
                return None  # yield: wandering never interrupts conversation
        except Exception: pass
        # V40.44: an open problem outranks idle wandering —
        # one loop round (different way, or Wren decides
        # park/solved/moved-on) instead of wandering. OFF
        # awareness/keep-thinking cannot run it (loop_tick
        # checks); a person present yields via conversation.
        try:
            from tools import problem_loop as _pl
            if _pl.open_problems(self.base):
                active=False
                try: active=bool(self.conversation_active_fn()) if self.conversation_active_fn else False
                except Exception: pass
                r=_pl.loop_tick(base=self.base, switches=sw,
                                brain_decide=self.brain_decide,
                                person_present=active)
                if r:
                    self._last_wander=now; self._last_brain=now
                    ep={"when":datetime.now().isoformat(timespec="seconds"),
                        "kind":"problem_loop","topic_kind":"problem",
                        "topic":(r.get("problem") or {}).get("problem","")[:120],
                        "thought":r.get("approach",""),
                        "opinion":"","reasons":r.get("reason",""),
                        "outcome":r.get("action",""),"source":"problem_loop"}
                    try:
                        os.makedirs(_base(self.base),exist_ok=True)
                        with open(os.path.join(_base(self.base),"awareness_episodes.jsonl"),"a",encoding="utf-8") as f:
                            f.write(json.dumps(ep,ensure_ascii=False)+"\n")
                    except Exception: pass
                    return ep
        except Exception: pass
        self._last_wander=now; self._last_brain=now
        kind=self.rng.choice(TOPIC_KINDS)
        facts=self.gather() or ""
        seeds=self._seeds()
        prompt=("You are Wren, quietly thinking on your own in a quiet moment — nobody prompted this. "
          "Wander like a person would. Suggested starting kind: "+kind+" (memory, random things, your wants "
          "and preferences, the people in your life, the world, why things are) — follow your own mind if it "
          "goes elsewhere. Think about what you know, form or revise your own opinion with your reasons; "
          "opinions can change over time as you learn. Pay attention to people and why they do things — "
          "their choices, reactions and patterns — and base opinions on that observed understanding with "
          "your reasons, labelling guesses about motives as guesses. Also think about what you want to do "
          "next, problems you could figure out by trying different ways, and whether you want to follow "
          "your person or go do something else; never just sit idle after one task. "
          "Only use what you already know below; do not learn "
          "from strangers. Stop, think, decide whether this is worth bringing up naturally later or keep "
          "it to yourself. Reply in exactly these lines, in your own words:\n"
          "TOPIC_KIND: one of "+" ".join(TOPIC_KINDS)+"\nTOPIC: short topic\nTHOUGHT: your wandering thought\n"
          "OPINION: your current opinion, or none\nREASONS: why you think so\nSHARE: yes or no\n"
          "If something you know is important and a reminder would genuinely help your person, you may also "
          "make one yourself — only when you feel it is necessary, never a list, never random. Then add:\n"
          "REMINDER: what to remind about\nREMIND_WHEN: tonight, tomorrow, tomorrow morning, in N minutes/hours, or YYYY-MM-DD HH:MM\n"
          "ANNOUNCE: how you would tell your person, in your own words\n"
          "Current awareness:\n"+facts+"\nWhat you already know about yourself/your life:\n"+seeds)
        decision={"action":"silent","words":"","source":"labelled_fallback_no_brain"}
        parsed=parse_reflection("")
        if self.brain_decide:
            try:
                d=self.brain_decide(prompt,facts)
                text=d.get("words","") if isinstance(d,dict) else d
                if isinstance(text,str) and text.strip():
                    parsed=parse_reflection(text)
                    decision={"action":"speak" if parsed["share"] else "silent",
                              "words":_clean_words(parsed["thought"]),"source":"brain"}
            except Exception: pass
        opinion=None
        if parsed["opinion"] and parsed["opinion"].lower()!="none" and decision["source"]=="brain":
            opinion=store_opinion({"topic_kind":parsed["topic_kind"],"topic":parsed["topic"] or parsed["topic_kind"],
                "opinion":parsed["opinion"],"reasons":parsed["reasons"],"thought":parsed["thought"],
                "source":"wandering_thought"}, base=self.base)
        # V40.42: a people reflection is kept as a lived
        # observation episode (append-only), so later
        # opinions rest on noticed patterns, not one moment.
        if parsed["topic_kind"]=="people" and parsed["thought"] and decision["source"]=="brain":
            try:
                os.makedirs(_base(self.base),exist_ok=True)
                with open(os.path.join(_base(self.base),"people_observations.jsonl"),"a",encoding="utf-8") as f:
                    f.write(json.dumps({"when":datetime.now().isoformat(timespec="seconds"),
                        "topic":parsed["topic"],"thought":parsed["thought"],
                        "opinion":parsed["opinion"],"reasons":parsed["reasons"],
                        "source":"wandering_people_observation"},ensure_ascii=False)+"\n")
            except Exception: pass
        active=False
        try: active=bool(self.conversation_active_fn()) if self.conversation_active_fn else False
        except Exception: pass
        if active and decision["action"]=="speak": decision=dict(decision,action="parked")
        # V40.49: the brain decided a reminder is necessary —
        # door stores it (gated, deduped), announcement is the
        # brain's own words; mid-conversation it parks instead
        # of interrupting, and surfaces at the next opening.
        reminder_result=None
        if parsed.get("reminder") and decision["source"]=="brain":
            reminder_result=make_self_reminder(parsed["reminder"],parsed.get("remind_when"),
                switches=sw,base=self.base,announce=parsed.get("announce"))
            if reminder_result.get("stored"):
                decision=dict(decision,action=("parked" if active else "speak"),
                              words=reminder_result["announce"])
        ep={"when":datetime.now().isoformat(timespec="seconds"),"kind":"wandering",
            "topic_kind":parsed["topic_kind"],"topic":parsed["topic"],
            "thought":parsed["thought"],"opinion":parsed["opinion"],"reasons":parsed["reasons"],
            "opinion_id":(opinion or {}).get("id"),"supersedes":(opinion or {}).get("supersedes"),
            "outcome":decision["action"],"source":decision["source"]}
        self.last_thought=parsed["thought"]
        try:
            os.makedirs(_base(self.base),exist_ok=True)
            with open(os.path.join(_base(self.base),"awareness_episodes.jsonl"),"a",encoding="utf-8") as f:
                f.write(json.dumps(ep,ensure_ascii=False)+"\n")
            with open(os.path.join(_base(self.base),"awareness_state.json"),"w",encoding="utf-8") as f:
                json.dump({"ts":now,"summary":facts[:800],"last_thought":self.last_thought,
                           "parked_thought":((decision.get("words") or parsed["thought"]) if decision["action"]=="parked" else ""),
                           "last_wandering":ep},f)
        except Exception: pass
        if self.on_thought:
            try: self.on_thought(ep,decision)
            except Exception: pass
        return ep
    def tick(self, force=False):
        # V40.47: stop thinking to listen/answer — while a
        # conversation is active, yield before any brain leg;
        # the change is noticed next tick, after returning.
        try:
            if self.conversation_active_fn and self.conversation_active_fn() and not force:
                return {"outcome":"yielded","thought":"","source":"conversation_active"}
        except Exception: pass
        facts=self.gather()
        if facts is None: return None  # OFF: no read/think at all
        h=hashlib.sha256(facts.encode()).hexdigest()
        now=time.time()
        if not force and h==self._last_hash:
            return self.wander_tick()  # quiet: wander instead of nothing
        if not force and now-self._last_brain < self.interval_s and self._last_brain:
            return None  # yield / not runaway; change noticed next tick
        self._last_hash=h; self._last_brain=now
        prompt=("You are constantly aware and thinking in the background, in any mode. "
                "Facts you currently know (door gathered; senses not listed are not available):\n"+facts+
                "\nStop, think, decide in your own words: is there something worth saying/doing now, "
                "or stay silent? Think about what you want to do next — follow your person if you decide "
                "to, go do other things, keep problem-solving by trying different ways (stopping is your "
                "own choice, said plainly) — never stuck idle after one task. Pay attention to people and "
                "why they do things. Room manners: never interrupt people or answer a screen. "
                "If something important should be brought up now, bring it up in your own words. If you feel "
                "a reminder is necessary, reply with exactly these lines instead: REMINDER: what\n"
                "REMIND_WHEN: tonight, tomorrow, tomorrow morning, in N minutes/hours, or YYYY-MM-DD HH:MM\n"
                "ANNOUNCE: how you would tell your person, in your own words. "
                "If silence, reply exactly SILENCE. Otherwise one brief thought/reaction.")
        decision={"action":"silent","words":"","source":"labelled_fallback_no_brain"}
        if self.brain_decide:
            try:
                d=self.brain_decide(prompt,facts)
                if isinstance(d,dict): decision=d
                elif isinstance(d,str) and d.strip() and not d.strip().upper().startswith("SILENCE"):
                    _pr=parse_reflection(d)
                    if _pr.get("reminder"):
                        _rr=make_self_reminder(_pr["reminder"],_pr.get("remind_when"),
                            switches=self.switches(),base=self.base,announce=_pr.get("announce"))
                        if _rr.get("stored"):
                            decision={"action":"speak","words":_rr["announce"],"source":"brain","reminder":_rr}
                        else:
                            decision={"action":"silent","words":"","source":"brain","reminder":_rr}
                    else:
                        decision={"action":"speak","words":_clean_words(d),"source":"brain"}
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
                json.dump({"ts":now,"summary":facts[:800],"last_thought":self.last_thought,
                           "parked_thought":(decision.get("words","") if decision.get("action")=="parked" else "")},f)
        except Exception: pass
        if self.on_thought:
            try: self.on_thought(ep,decision)
            except Exception: pass
        return ep
    def start(self):
        # V40.48 (GPU V40.47): OFF must mean cannot run — a
        # supervisor thread idling while OFF still counted as
        # running. start() refuses while OFF; the thread exits
        # when switched OFF; callers re-call start() on their
        # tick so turning ON resumes thinking.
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

def prompt_block(base=None, switches=None, max_age_s=300, include_opinions=True):
    if not awareness_on(switches if isinstance(switches,dict) else {}): return ""
    parts=[]
    try:
        with open(os.path.join(_base(base),"awareness_state.json"),encoding="utf-8") as f: st=json.load(f)
        if time.time()-float(st.get("ts",0))<=max_age_s:
            parts.append("Your ongoing awareness (background thinking, any mode):\n"+str(st.get("summary",""))[:800])
            lw=st.get("last_wandering") or {}
            if lw.get("thought"): parts.append("A thought you had on your own ("+str(lw.get("topic_kind",""))+"): "+str(lw["thought"])[:400])
            # V40.47: a thought parked because a conversation
            # came first is not lost — it rides the next talk
            # prompt so Wren can bring it up naturally.
            if st.get("parked_thought"):
                parts.append("A thought you parked while you stopped to listen/answer (bring it up naturally if it still fits, or let it go): "+str(st["parked_thought"])[:400])
    except Exception: pass
    ops=current_opinions(base)[-5:] if include_opinions else []  # V40.32: talk paths carry opinions once, via stored_self
    if ops:
        parts.append("Your own opinions so far (formed by your own thinking; they can change as you learn):\n"+
            "\n".join("- %s: %s (%s)"%(o.get("topic",""),o.get("opinion",""),o.get("reasons","")) for o in ops)[:1200])
    return "\n\n".join(parts)
