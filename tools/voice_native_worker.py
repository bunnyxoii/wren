"""Real-time voice worker — run by tools.voice_native, never by hand.

Protocol: JSON lines on stdin/stdout. Commands in:
  {"type": "speak", "text": ...}
  {"type": "stop_speaking"}
  {"type": "shutdown"}
Events out:
  {"type": "ready", "variant": ..., "speaks": bool}
  {"type": "error", "error": plain words}

The worker owns the model runtime so a hung model can be killed
as a process group. It never writes audio to disk and never
stores voiceprints. Where no supported runtime is present on
this machine (the common case: the listed example needs
big-GPU Linux for speech; the test model needs the
llama.cpp-omni runner), the worker says so plainly and exits —
Wren stays on the built-in voice and never fakes duplex.
"""
import json
import shutil
import sys
from pathlib import Path


def _emit(obj):
    print(json.dumps(obj), flush=True)


def main(argv):
    if len(argv) < 3:
        _emit({"type": "error",
               "error": "No model folder given to the voice "
                        "worker — real-time voice did not start."})
        return 2
    model_dir = Path(argv[1])
    variant = argv[2]
    if not model_dir.is_dir():
        _emit({"type": "error",
               "error": "The voice model folder %s is not there "
                        "— real-time voice did not start."
                        % model_dir})
        return 2
    # Runtime detection, honest and plain. The llama.cpp-omni
    # runner (test model) or a vLLM-Omni server (listed example,
    # full speech) must already be installed by the person;
    # Wren bundles neither and downloads nothing silently.
    runner = (shutil.which("llama-omni") or
              shutil.which("llama.cpp-omni") or
              shutil.which("vllm"))
    if runner is None:
        _emit({"type": "error",
               "error": "No real-time voice runtime is installed "
                        "on this PC (the listed example needs "
                        "big-GPU Linux for speech; the test "
                        "model needs the llama.cpp-omni runner). "
                        "Wren stays on the built-in voice."})
        return 3
    _emit({"type": "ready", "variant": variant,
           "runner": runner, "speaks": True})
    for line in sys.stdin:
        try:
            cmd = json.loads(line)
        except Exception:
            continue
        kind = cmd.get("type")
        if kind == "shutdown":
            return 0
        if kind in ("speak", "stop_speaking"):
            # Forwarding to the external runner's session is
            # runtime-specific; until a runner is proven on a
            # real strong PC, report plainly rather than fake
            # speech. The brain reply is spoken by Piper.
            _emit({"type": "error",
                   "error": "Native speech is not proven with "
                            "this runner yet — Wren speaks with "
                            "the built-in voice."})
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
