"""Voice — real-time: a native audio model as Wren's ears+mouth.

Bunny (Dec 12 2026): "put an example of the voice model to hear
actual sound in wren and on the GitHub and also make sure wren
can use it properly" — then: test with the censored-but-practical
model (MiniCPM-o 4.5), but the EXAMPLE listed is the uncensored
one (Huihui Qwen3-Omni abliterated); and "they won't be included
people would still have to choose their own so it doesn't matter
what one we test with as long as we prove it works and make sure
no bugs."

So: NO voice model is included or bundled with Wren, ever. The
person chooses and downloads their own compatible model folder
and points Wren at it (Models tab, "Voice — real-time" slot,
Browse… anywhere on the PC). The listed example is the
uncensored Huihui Qwen3-Omni abliterated, with its honest
limits printed plainly (very strong PC; the easy GGUF form
hears but cannot speak — speech needs the full checkpoint on
big-GPU Linux). MiniCPM-o 4.5 exists in VARIANTS as a TEST
variant only (listed=False): it is how the slot was proven, it
is never the listed example, and it is never claimed uncensored
— it is the official, censored model. If it is ever named on a
user surface it is labelled exactly that.

PERSONHOOD (the whole point): the native model is ears and
mouth, never the person. It hears actual sound — voice, tone,
room sounds — and hands Wren's brain plain facts: the words it
heard, hedged tone/non-speech observations with scores. Door
finds it, brain explains it: the brain decides what to say, in
its own words, with persona, memory, standing tasks and switch
state governing, exactly like typed chat. The brain's reply is
spoken by the native model when it can speak, else by Piper.
The audio model never acts directly; actions go through the
normal doors. Both sides of the conversation are logged as
words (runs/chat.jsonl, memory extraction like typed chat);
raw audio is never written to disk. Speaker embeddings, if a
model makes any, are session-only and never stored — a person's
voice is never stored as a fingerprint (biometric boundary).

Honest limit: spoken audio cannot be identity-guarded before it
is heard without text-first or a delay buffer. This slot is
text-first by design (brain reply -> speech), so the guard
holds; a model that forces direct speech-to-speech would need
the explicit native-session mode and that limit stated.

Switches: "voice_native" (default OFF) + "voice" + "master"
must all be ON. OFF means the worker cannot start and a running
session is killed; classic Vosk + Piper voice remains.
"""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent

SWITCH_LABEL = ("Voice — real-time — hear actual sound and tone "
                "(needs a downloaded voice model; none is "
                "included — you choose your own)")
SWITCH_EXPLANATION = (
    "Off by default. When on (with Voice and Master also on), a "
    "real-time voice model you downloaded yourself hears actual "
    "sound — your voice and tone, not just words — and speaks "
    "Wren's replies. No voice model is included with Wren; you "
    "choose your own compatible model in the Models tab. Wren's "
    "brain stays in charge: the model is ears and mouth, Wren "
    "is still Wren. Nothing is recorded — your voice becomes "
    "words for Wren's memory like typed chat, and the audio "
    "itself is dropped. Needs a strong PC; on a weaker PC Wren "
    "stays on the built-in voice and says so.")

EXPLAIN = (
    "Real-time voice: a model that hears actual sound. None is "
    "included with Wren — you choose and download your own "
    "compatible model folder and point Wren at it here. The "
    "example listed is the uncensored Huihui Qwen3-Omni "
    "abliterated (very strong PC; its easy GGUF form hears but "
    "cannot speak — speech needs the full model on big-GPU "
    "Linux). Any compatible folder for this slot works; models "
    "built for other programs will not load, and Wren will say "
    "so plainly. Off by default.")

# The variant table. "listed" variants are the example(s) shown
# to people; unlisted variants exist for testing only and must
# never be presented as the example.
VARIANTS = {
    "qwen3-omni-abliterated": {
        "name": "Huihui Qwen3-Omni abliterated",
        "plain_name": ("Huihui Qwen3-Omni abliterated — "
                       "uncensored real-time voice (example)"),
        "label": "Huihui Qwen3-Omni abliterated (uncensored example)",
        "repo": "huihui-ai/Huihui-Qwen3-Omni-30B-A3B-Instruct-abliterated",
        "dir": "qwen3-omni-abliterated",
        "form": "folder",
        "listed": True,
        "uncensored": True,
        "license": "Apache-2.0",
        # A browsed folder is accepted in either of two shapes:
        # the full safetensors checkpoint (hears AND speaks,
        # big-GPU Linux) or a GGUF + mmproj pair (hears, mute).
        "files_any_of": [
            ["config.json"],
            ["*.gguf", "mmproj*.gguf"],
        ],
        "size_approx_bytes": 70_500_000_000,
        "min_ram_gb": 32,
        "advisory": ("Very strong PC only. Full speech needs the "
                     "whole ~70 GB model on big-GPU Linux "
                     "(80 GB-class or multi-GPU). The smaller "
                     "GGUF form (~20 GB, 24 GB graphics card) "
                     "hears actual sound but cannot speak — "
                     "Wren would speak with the built-in voice."),
        "speaks": "full-checkpoint-only",
    },
    "minicpm-o-4.5-test": {
        "name": "MiniCPM-o 4.5 (test model)",
        "plain_name": ("MiniCPM-o 4.5 — censored test model, "
                       "not the example"),
        "label": "MiniCPM-o 4.5 (censored test model)",
        "repo": "openbmb/MiniCPM-o-4_5-gguf",
        "dir": "minicpm-o-4.5",
        "form": "folder",
        "listed": False,
        "uncensored": False,
        "license": "Apache-2.0",
        "files_any_of": [[
            "MiniCPM-o-4_5-*.gguf",
            "audio/MiniCPM-o-4_5-audio-*.gguf",
            "tts/MiniCPM-o-4_5-tts-*.gguf",
        ]],
        "size_approx_bytes": 8_300_000_000,
        "min_ram_gb": 16,
        "advisory": ("Test model only — official and censored, "
                     "never the listed example. Full-duplex "
                     "needs a 12 GB-class NVIDIA graphics card "
                     "and the llama.cpp-omni runner."),
        "speaks": True,
    },
}

DEFAULT_VARIANT = "qwen3-omni-abliterated"
SLOT_KEY = "voice_native"


def listed_variants():
    """Variant keys shown to people as examples."""
    return [k for k, v in VARIANTS.items() if v.get("listed")]


def _matches(folder, pattern):
    if "*" in pattern:
        return any(folder.glob(pattern))
    return (folder / pattern).is_file()


def validate_browsed_dir(path):
    """(ok, files, error) for a browsed voice-model folder.

    Accepts a folder matching any known variant shape; anything
    else is refused plainly — arbitrary speech-to-speech repos
    have incompatible codecs and will not load, and Wren says
    so instead of pretending. Never raises."""
    try:
        d = Path(path)
        if not d.exists():
            return False, [], ("There is no folder at %s — nothing "
                               "changed." % path)
        if not d.is_dir():
            return False, [], ("%s is not a folder — nothing "
                              "changed." % path)
        for key, variant in VARIANTS.items():
            for shape in variant["files_any_of"]:
                if all(_matches(d, p) for p in shape):
                    files = sorted(
                        str(p.relative_to(d))
                        for p in d.rglob("*") if p.is_file())
                    return True, files, ""
        return False, [], (
            "That folder does not look like a compatible "
            "real-time voice model for this slot — models built "
            "for other programs will not load here. Nothing "
            "changed. The listed example is the uncensored "
            "Huihui Qwen3-Omni abliterated; no voice model is "
            "included with Wren, you choose your own.")
    except Exception as e:
        return False, [], ("That folder could not be checked "
                           "(%s) — nothing changed." % e)


def dir_size_bytes(path):
    """Total bytes under a folder, or 0. Never raises."""
    total = 0
    try:
        for p in Path(path).rglob("*"):
            try:
                if p.is_file():
                    total += p.stat().st_size
            except OSError:
                pass
    except Exception:
        return 0
    return total


def detect_variant(folder):
    """Variant key whose shape a folder matches, or None."""
    d = Path(folder)
    for key, variant in VARIANTS.items():
        for shape in variant["files_any_of"]:
            if all(_matches(d, p) for p in shape):
                return key
    return None


def read_switches(switches=None, base=None):
    if switches is not None:
        return dict(switches)
    try:
        p = (Path(base) if base else BASE) / "self" / "switches.json"
        data = json.loads(p.read_text())
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def switch_off_reason(switches=None, base=None):
    """Plain reason native voice cannot run, or None."""
    s = read_switches(switches, base)
    if not s.get("master", True):
        return ("Master switch is OFF, so real-time voice "
                "cannot run.")
    if not s.get("voice", False):
        return ("Voice switch is OFF, so real-time voice "
                "cannot run. Turn Voice on in Switches first.")
    if not s.get("voice_native", False):
        return ("Voice — real-time switch is OFF. The built-in "
                "voice still works; turn the switch on in "
                "Switches to use a downloaded voice model.")
    return None


def stored_pick(base=None):
    try:
        p = (Path(base) if base else BASE) / "self" / "model_picks.json"
        data = json.loads(p.read_text())
        pick = data.get(SLOT_KEY) or ""
        return pick if isinstance(pick, str) else ""
    except Exception:
        return ""


def resolve_model_dir(pick=None, base=None):
    """(model_dir, variant_key, note) for a pick. A path pick is
    a browsed folder; a variant key means models/voice-native/
    <dir>. No pick means the listed example's folder."""
    root = Path(base) if base else BASE
    pick = stored_pick(base) if pick is None else pick
    if pick and ("/" in pick or "\\" in pick):
        d = Path(pick).expanduser()
        if not d.is_absolute():
            d = root / d
        return d, detect_variant(d), ""
    key = pick if pick in VARIANTS else DEFAULT_VARIANT
    note = ""
    if pick and pick not in VARIANTS:
        note = ("The stored voice pick %r is not a model I know, "
                "so the listed example is used instead." % pick)
    return (root / "models" / "voice-native" / VARIANTS[key]["dir"],
            key, note)


def status(switches=None, base=None, pick=None, hardware_probe=None):
    """Plain status for the Models screen. Never raises."""
    model_dir, key, note = resolve_model_dir(pick, base)
    variant = VARIANTS.get(key) or VARIANTS[DEFAULT_VARIANT]
    out = {
        "state": "missing_model", "ok": False,
        "model_repo": variant["repo"],
        "model_name": variant["plain_name"],
        "variant": key,
        "model_dir": str(model_dir),
        "detail": "", "error": "", "explain": EXPLAIN,
        "listed_example": VARIANTS[DEFAULT_VARIANT]["plain_name"],
        "included": False,
    }
    reason = switch_off_reason(switches, base)
    if reason is not None:
        out.update(state="disabled", detail=reason, error=reason)
        return out
    if not model_dir.is_dir():
        detail = (
            (note + " " if note else "") +
            "No real-time voice model is downloaded yet — none "
            "is included with Wren. Choose your own compatible "
            "model (the listed example is the uncensored "
            "Huihui Qwen3-Omni abliterated), download it "
            "yourself, and point Wren at its folder with "
            "Browse… . Until then the built-in voice works.")
        out.update(detail=detail, error=detail)
        return out
    ok, _files, error = validate_browsed_dir(model_dir)
    if not ok:
        out.update(state="damaged_model", detail=error, error=error)
        return out
    detail = ((note + " " if note else "") +
              "%s folder found. %s" % (variant["name"],
                                       variant["advisory"]))
    out.update(state="ready", ok=True, detail=detail)
    return out


# --- interruption: reuse the classic voice rules ----------------

def interruption_kind(partial, spoken_text="", headphones=None):
    """'clear_stop' (reflex: stop now, stay quiet), 'cut_in'
    (ambiguous: brain decides), or None. Echo of Wren's own
    speech is never an interruption."""
    try:
        from tools.voice import is_clear_stop, is_interruption
    except Exception:
        return None
    if not is_interruption(partial, spoken_text, headphones):
        return None
    if is_clear_stop(partial):
        return "clear_stop"
    return "cut_in"


# --- brain facts -------------------------------------------------

def brain_facts(turn):
    """Plain facts for the brain from one heard turn. Door finds
    it, brain explains it: transcript + hedged observations,
    never conclusions stated as certain."""
    facts = []
    transcript = (turn.get("transcript") or "").strip()
    if transcript:
        facts.append("Heard through the real-time voice model, "
                     "words: %r" % transcript)
    for obs in turn.get("observations") or []:
        label = str(obs.get("label") or "").strip()
        if not label:
            continue
        score = obs.get("score")
        if isinstance(score, (int, float)):
            facts.append(
                "The voice model thinks it heard %s "
                "(score %.2f — a guess, not certain)."
                % (label, float(score)))
        else:
            facts.append(
                "The voice model thinks it heard %s "
                "(unscored guess, not certain)." % label)
    return facts


def brain_prompt(turn, persona="", switch_state=""):
    """What the brain is given for a native-voice turn: facts,
    persona and switch state — Wren stays one person."""
    parts = []
    if persona:
        parts.append(persona)
    if switch_state:
        parts.append(switch_state)
    parts.extend(brain_facts(turn))
    return "\n".join(parts)


# --- session -----------------------------------------------------

class NativeVoiceSession:
    """One native-voice session: worker process lifecycle,
    switch enforcement, transcript logging, ledger.

    worker_factory(model_dir, variant_key) -> worker object with
    send(dict)/recv(timeout)/close() — injected in tests; the
    production factory spawns tools.voice_native_worker.
    brain_reply(prompt, turn) -> str — Wren's brain, injected by
    the caller so persona/memory/doors govern the reply.
    speak(text) -> bool — native speech if supported, else the
    caller falls back to Piper; injected.
    log_turn(role, text) — words-only logging; raw audio is
    never written anywhere by this class."""

    def __init__(self, switches=None, base=None, pick=None,
                 worker_factory=None, brain_reply=None,
                 speak=None, log_turn=None, ledger=None):
        self._switches = switches
        self._base = base
        self._pick = pick
        self._worker_factory = worker_factory or _spawn_worker
        self._brain_reply = brain_reply
        self._speak = speak
        self._log_turn = log_turn
        self._ledger = ledger
        self.worker = None
        self.model_dir = None
        self.variant_key = None
        self._lock = threading.Lock()
        self.speaking_text = ""

    def _record(self, action):
        try:
            if self._ledger is not None:
                self._ledger(action)
            else:
                from tools import action_ledger
                action_ledger.record(
                    base=self._base, action=action,
                    canonical="voice_native")
        except Exception:
            pass

    def start(self):
        """(ok, plain_reason). Refuses plainly when switches are
        off or no compatible model folder exists; the worker is
        never started in those cases."""
        reason = switch_off_reason(self._switches, self._base)
        if reason is not None:
            return False, reason
        st = status(self._switches, self._base, self._pick)
        if not st["ok"]:
            return False, st["detail"]
        self.model_dir = Path(st["model_dir"])
        self.variant_key = st["variant"]
        try:
            self.worker = self._worker_factory(
                self.model_dir, self.variant_key)
        except Exception as e:
            self.worker = None
            return False, ("The real-time voice model could not "
                           "start (%s). The built-in voice still "
                           "works." % e)
        self._record("voice_native session started (%s)"
                     % self.variant_key)
        return True, ("Real-time voice session started with %s."
                      % VARIANTS[self.variant_key]["name"])

    def stop(self, why="session ended"):
        with self._lock:
            worker, self.worker = self.worker, None
        if worker is not None:
            try:
                worker.close()
            except Exception:
                pass
            self._record("voice_native session stopped (%s)" % why)
        self.speaking_text = ""

    def enforce_switches(self, switches=None):
        """Kill the session if switches no longer allow it.
        Returns True while the session may continue."""
        if self.worker is None:
            return False
        if switch_off_reason(
                self._switches if switches is None else switches,
                self._base) is not None:
            self.stop("switch turned off")
            return False
        return True

    def handle_heard_turn(self, turn, persona="", switch_state="",
                          headphones=None):
        """One heard turn -> brain reply spoken. Returns dict
        with kind: clear_stop / cut_in / reply / refused."""
        if self.worker is None:
            return {"kind": "refused",
                    "reason": "No real-time voice session is "
                              "running."}
        if not self.enforce_switches():
            return {"kind": "refused",
                    "reason": "A switch was turned off, so the "
                              "real-time voice session stopped. "
                              "The built-in voice still works."}
        transcript = (turn.get("transcript") or "").strip()
        kind = interruption_kind(transcript, self.speaking_text,
                                 headphones)
        if kind == "clear_stop":
            self.speaking_text = ""
            try:
                self.worker.send({"type": "stop_speaking"})
            except Exception:
                pass
            return {"kind": "clear_stop"}
        if self._log_turn and transcript:
            self._log_turn("user", transcript)
        prompt = brain_prompt(turn, persona, switch_state)
        reply = ""
        if self._brain_reply is not None:
            reply = self._brain_reply(prompt, turn) or ""
        spoken = False
        if reply:
            if self._log_turn:
                self._log_turn("assistant", reply)
            self.speaking_text = reply
            if self._speak is not None:
                try:
                    spoken = bool(self._speak(reply))
                except Exception:
                    spoken = False
            if not spoken:
                # Native model cannot speak (e.g. mute GGUF):
                # caller speaks with Piper. Never fake it.
                try:
                    self.worker.send({"type": "speak",
                                      "text": reply})
                    spoken = True
                except Exception:
                    spoken = False
        return {"kind": "cut_in" if kind == "cut_in" else "reply",
                "reply": reply, "spoken_native": spoken,
                "prompt": prompt}


class _SubprocessWorker:
    """JSON-lines worker over stdin/stdout; killed as a process
    group so a hung model dies with it."""

    def __init__(self, model_dir, variant_key):
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "tools.voice_native_worker",
             str(model_dir), str(variant_key)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True,
            cwd=str(BASE),
            start_new_session=(os.name != "nt"))
        self._buf = []

    def send(self, obj):
        self.proc.stdin.write(json.dumps(obj) + "\n")
        self.proc.stdin.flush()

    def recv(self, timeout=30):
        import select
        if os.name == "nt":
            line = self.proc.stdout.readline()
        else:
            ready, _, _ = select.select(
                [self.proc.stdout], [], [], timeout)
            if not ready:
                raise TimeoutError(
                    "voice worker did not answer in %ss" % timeout)
            line = self.proc.stdout.readline()
        if not line:
            raise EOFError("voice worker exited")
        return json.loads(line)

    def close(self):
        try:
            self.send({"type": "shutdown"})
        except Exception:
            pass
        try:
            self.proc.wait(timeout=5)
        except Exception:
            try:
                if os.name != "nt":
                    os.killpg(os.getpgid(self.proc.pid), 9)
                else:
                    self.proc.kill()
            except Exception:
                pass


def _spawn_worker(model_dir, variant_key):
    return _SubprocessWorker(model_dir, variant_key)
