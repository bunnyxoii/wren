import re
import sys, time
from pathlib import Path
BASE=Path(__file__).resolve().parent.parent; sys.path.insert(0,str(BASE))
from tools import body_awareness as ba
from tools.body_link import FakeBodyLink

SW={"body_control":True,"camera":True,"voice":True,"master":True}
def setup_aw(tmp_path, brain=None):
    profile=None
    # use a template that validates; discover via body_profile helpers in test below fallback
    from tools import body_profile as bp
    for name in ("XLeRobot","xlerobot","LeKiwi","SO-101"):
        try:
            profile=bp.known_body_template(name); break
        except Exception: pass
    if not profile:
        profile={"name":"SimBody","safety":{"max_tilt_deg":20},"sensors":[
            {"type":"bump","where":"base"},{"type":"imu","where":"torso"},
            {"type":"force","where":"wrist_3"},{"type":"touch","where":"left_palm"},
            {"type":"proximity","where":"base"},{"type":"temperature","where":"torso"}],
            "limbs":[{"name":"arm","joints":[{"name":"elbow","home_deg":0}]}],
            "home":{"gripper":"open"}}
    link=FakeBodyLink(switches=SW)
    # attach if profile valid else mark attached manually for awareness unit
    res=link.attach(profile, switches=SW)
    if not res.get("ok"):
        link._attached=True; link._profile=profile; link._positions={"elbow":0}
    aw=ba.BodyAwareness(link, profile, switches=SW, base=str(tmp_path),
        brain_decide=brain, context_fn=lambda:{"who":"Bunny","situation":"kitchen, talking"})
    aw.poll_once()  # baseline
    return link,profile,aw

def test_bump_memory_recall_brain_words(tmp_path):
    seen=[]
    def brain(facts,event): seen.append(facts); return {"action":"speak","words":"Whoa, I felt that bump.","source":"brain"}
    link,profile,aw=setup_aw(tmp_path,brain)
    link.simulate_bump(); eps=aw.poll_once()
    assert any(e["kind"]=="bump" for e in eps)
    assert seen and "door found" in seen[0]
    block=ba.recall_block("remember when you got bumped in your body?", base=str(tmp_path))
    assert "Bunny" in block and "kitchen" in block and "bump" in block.lower()

def test_push_tilt_external_joint_battery_link(tmp_path):
    link,profile,aw=setup_aw(tmp_path)
    link.simulate_push(12); assert any(e["kind"] in("push","force_spike") for e in aw.poll_once())
    link.simulate_calm(); aw.poll_once()
    link.simulate_tilt(35); assert any(e["kind"]=="tilt_fall" for e in aw.poll_once())
    link.simulate_calm(); aw.poll_once()
    joint=next(iter(link.positions()),"elbow"); link.simulate_external_joint(joint,40)
    assert any(e["kind"]=="joint_moved_externally" for e in aw.poll_once())
    link.simulate_battery(10); assert any(e["kind"]=="battery_low" for e in aw.poll_once())
    link.simulate_drop(); assert any(e["kind"]=="link_loss" for e in aw.poll_once())

def test_off_means_no_reading(tmp_path):
    class Counting:
        calls=0
        def status(self): self.calls+=1; return {}
        def positions(self): self.calls+=1; return {}
        def sensor_readings(self): self.calls+=1; return {}
    link=Counting(); aw=ba.BodyAwareness(link,{},switches={"body_control":False},base=str(tmp_path))
    assert aw.poll_once()==[] and link.calls==0
    assert ba.prompt_block(base=str(tmp_path),switches={"body_control":False})==""

def test_no_brain_labelled_fallback_no_canned(tmp_path):
    link,profile,aw=setup_aw(tmp_path,brain=None)
    link.simulate_bump(); eps=aw.poll_once()
    assert eps and eps[0]["reaction"]=="" and eps[0]["outcome"]=="silent"

def test_prompt_block_and_weak_rate(tmp_path):
    link,profile,aw=setup_aw(tmp_path)
    block=ba.prompt_block(base=str(tmp_path),switches=SW)
    assert "Your body right now" in block
    weak=ba.BodyAwareness(link,profile,switches=SW,base=str(tmp_path),weak=True)
    assert weak.poll_s>=2.0

def test_thread_loop_detects(tmp_path):
    link,profile,aw=setup_aw(tmp_path); aw.poll_s=0.05; aw.start()
    try:
        link.simulate_bump(); time.sleep(0.3)
        assert any(e["kind"]=="bump" for e in ba.read_episodes(base=str(tmp_path)))
    finally: aw.stop()

def test_version_and_parity_wiring():
    assert re.search(r'VERSION = "Wren V40\.\d+"', (BASE/"main.py").read_text())
    for f in ("main.py","gui/chat.py","tools/voice.py","gui/app.py"):
        assert "body_awareness" in (BASE/f).read_text(), f

def test_awareness_switch_any_mode(tmp_path):
    from tools import awareness as aw
    calls=[]
    loop=aw.AwarenessLoop(switches={"awareness":False,"master":True},base=str(tmp_path),
        brain_decide=lambda p,f: calls.append(p) or "hi",
        context_fn=lambda: {"mode":"cli","situation":"talking"})
    assert loop.tick(force=True) is None and calls==[] and loop.start() is False
    for mode in ("cli","gui","voice","body","no-body"):
        loop=aw.AwarenessLoop(switches={"awareness":True,"master":True},base=str(tmp_path),
            brain_decide=lambda p,f: "I notice things.",
            context_fn=lambda m=mode: {"mode":m,"situation":"here"})
        ep=loop.tick(force=True); assert ep and ep["thought"]=="I notice things."
    # yields to conversation
    loop=aw.AwarenessLoop(switches={"awareness":True},base=str(tmp_path),
        brain_decide=lambda p,f:"speak",conversation_active_fn=lambda:True,
        context_fn=lambda:{"mode":"gui"})
    assert loop.tick(force=True)["outcome"]=="parked"
    assert aw.AwarenessLoop(switches={"awareness":True},weak=True).interval_s>=60
    # switch defaults + label
    assert '"awareness": True' in (BASE/"main.py").read_text()
    assert '"awareness": True' in (BASE/"gui/switches_info.py").read_text()
    assert "Awareness (always thinking, any mode)" in (BASE/"gui/switches_info.py").read_text()
    # body loop respects awareness OFF
    link,profile,body=setup_aw(tmp_path)
    body._switches=dict(SW,awareness=False)
    link.simulate_bump(); assert body.poll_once()==[]
