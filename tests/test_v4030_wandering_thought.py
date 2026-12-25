import re
import random, sys
from pathlib import Path
BASE=Path(__file__).resolve().parent.parent; sys.path.insert(0,str(BASE))
from tools import awareness as aw

def brain_reply(topic, opinion, share="no"):
    return ("TOPIC_KIND: why\nTOPIC: %s\nTHOUGHT: I keep turning this over.\n"
            "OPINION: %s\nREASONS: from what I have lived and learned\nSHARE: %s"%(topic,opinion,share))

def test_wander_forms_opinion_own_topic(tmp_path):
    prompts=[]
    loop=aw.AwarenessLoop(switches={"awareness":True},base=str(tmp_path),
        brain_decide=lambda p,f: prompts.append(p) or brain_reply("rain","rain is comforting"),
        seed_fn=lambda:"people in your life: Bunny; interests: music",
        rng=random.Random(3))
    ep=loop.wander_tick(force=True)
    assert ep["kind"]=="wandering" and ep["opinion"]=="rain is comforting"
    assert "nobody prompted" in prompts[0] and "Bunny" in prompts[0]
    assert "do not learn" in prompts[0]
    ops=aw.current_opinions(str(tmp_path)); assert len(ops)==1
    assert "rain is comforting" in aw.prompt_block(base=str(tmp_path),switches={"awareness":True})

def test_opinion_changes_supersede_never_delete(tmp_path):
    replies=iter([brain_reply("rain","rain is comforting"),brain_reply("rain","rain is lonely now")])
    loop=aw.AwarenessLoop(switches={"awareness":True},base=str(tmp_path),
        brain_decide=lambda p,f: next(replies),seed_fn=lambda:"",rng=random.Random(1))
    loop.wander_tick(force=True); ep2=loop.wander_tick(force=True)
    assert len(aw.read_opinions(str(tmp_path)))==2  # old kept
    cur=aw.current_opinions(str(tmp_path)); assert len(cur)==1
    assert cur[0]["opinion"]=="rain is lonely now" and ep2["supersedes"]

def test_off_no_read_no_think(tmp_path):
    calls=[]
    loop=aw.AwarenessLoop(switches={"awareness":False},base=str(tmp_path),
        brain_decide=lambda p,f: calls.append(p) or brain_reply("x","y"),
        seed_fn=lambda: calls.append("seed") or "")
    assert loop.wander_tick(force=True) is None and calls==[]
    assert aw.prompt_block(base=str(tmp_path),switches={"awareness":False})==""

def test_yields_conversation_and_weak_slower(tmp_path):
    calls=[]
    loop=aw.AwarenessLoop(switches={"awareness":True},base=str(tmp_path),
        brain_decide=lambda p,f: calls.append(p) or brain_reply("x","y",share="yes"),
        conversation_active_fn=lambda:True,seed_fn=lambda:"")
    assert loop.wander_tick() is None and calls==[]  # deferred, not interrupting
    ep=loop.wander_tick(force=True); assert ep["outcome"]=="parked"
    assert aw.AwarenessLoop(switches={"awareness":True},weak=True).idle_interval_s>=900
    assert aw.AwarenessLoop(switches={"awareness":True}).idle_interval_s>=300

def test_quiet_tick_wanders_change_tick_notices(tmp_path):
    loop=aw.AwarenessLoop(switches={"awareness":True},base=str(tmp_path),
        brain_decide=lambda p,f: brain_reply("stars","stars make me curious") if "Wander" in p else "I notice.",
        context_fn=lambda:{"mode":"cli","situation":"quiet"},seed_fn=lambda:"")
    loop.interval_s=0
    first=loop.tick(); assert first["thought"]=="I notice."
    loop._last_wander=0
    second=loop.tick(); assert second["kind"]=="wandering"

def test_no_brain_no_canned_opinion(tmp_path):
    loop=aw.AwarenessLoop(switches={"awareness":True},base=str(tmp_path),seed_fn=lambda:"")
    ep=loop.wander_tick(force=True)
    assert ep["thought"]=="" and ep["source"]=="labelled_fallback_no_brain"
    assert aw.read_opinions(str(tmp_path))==[]

def test_version_parity():
    assert re.search(r'VERSION = "Wren V40\.\d+"', (BASE/"main.py").read_text())
    for f in ("main.py","gui/chat.py","tools/voice.py","gui/app.py"):
        assert "awareness" in (BASE/f).read_text(), f
    assert set(aw.TOPIC_KINDS)=={"memory","random","wants","preferences","people","world","why"}
