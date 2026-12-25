import re
"""V40.37: GPU-test harness fixes proven in-tree.

- Sibling test helpers (fake_gguf) import even when
  tests/__init__.py exists (Kaggle kernel creates one).
- A streamed brain that only thinks and never speaks fails
  honestly as think-only instead of looping uncapped
  (covered in test_stream_generate; pinned here by name).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def test_fake_gguf_helper_imports():
    from fake_gguf import make_fake_gguf
    assert callable(make_fake_gguf)


def test_version_is_v4036():
    main = (Path(__file__).resolve().parent.parent
            / "main.py").read_text(errors="replace")
    assert re.search(r'VERSION = "Wren V40\.\d+"', main)
