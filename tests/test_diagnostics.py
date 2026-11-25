"""Tests for Diagnostics (Stage 4 S1: retrieval-only timing).

The timing item measures the retrieval legs alone — no brain —
so a slowdown can be blamed on retrieval or on the brain. The
numbers are machine-dependent, so the tests assert shape, not
speed.
"""

import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from tools import diagnostics as diag


def test_check_all_has_retrieval_timing():
    items = diag.check_all()
    timing = [i for i in items if i["name"] == "Retrieval timing"]
    assert len(timing) == 1
    assert timing[0]["ok"], timing[0]["detail"]
    assert re.search(r"\d+\.\d ms", timing[0]["detail"]), timing[0]["detail"]


def test_retrieval_timing_names_its_probe_count_and_rows():
    items = diag.check_all()
    timing = [i for i in items if i["name"] == "Retrieval timing"][0]
    assert "median of 3 probes" in timing["detail"] \
        or "empty store" in timing["detail"], timing["detail"]
