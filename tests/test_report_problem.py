"""Report a problem (V40.18, Bunny Dec 12).

The button opens the user's own email program (mailto) with
version + system and plain prompts. The user sends it
themselves: nothing auto-sends, nothing is attached, and no
chat/memory/code/logs or other private data is pre-filled.
"""

import inspect
import sys
import urllib.parse
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from tools import report_problem as rp


def _parsed(version="Wren V40.18"):
    url = rp.mailto_url(version, system="Linux",
                        release="6.8", machine="x86_64")
    assert url.startswith("mailto:zoeflapjacks@gmail.com?")
    query = urllib.parse.parse_qs(
        urllib.parse.urlparse(url).query)
    return url, query["subject"][0], query["body"][0]


def test_mailto_address_subject_version_and_os():
    _url, subject, body = _parsed()
    assert subject == "Wren V40.18 problem report"
    assert "Wren version: Wren V40.18" in body
    assert "My system: Linux 6.8 (x86_64)" in body


def test_body_has_plain_prompts():
    _url, _subject, body = _parsed()
    assert "What happened:" in body
    assert "What I expected to happen:" in body
    assert "Steps to make it happen again:" in body


def test_no_private_data_prefilled():
    _url, _subject, body = _parsed()
    low = body.lower()
    for forbidden in ("memories.json", "standing_tasks",
                      "chat history", "password:",
                      "api key", "/home/", "c:\\users"):
        assert forbidden not in low
    # Only version/system facts plus prompts: no attachment
    # mechanism exists in a mailto at all.
    assert "attach" not in _url.lower()


def test_open_report_only_opens_never_sends():
    opened = []
    result = rp.open_report(
        "Wren V40.18",
        opener=lambda url: opened.append(url) or True,
        system="Windows", release="11", machine="AMD64")
    assert result["status"] == "opened"
    assert len(opened) == 1
    assert opened[0].startswith(
        "mailto:zoeflapjacks@gmail.com?")
    assert "send it yourself" in result["message"]
    assert "has not sent anything" in result["message"]
    assert "attached nothing" in result["message"]


def test_no_mail_program_shows_address_to_copy():
    result = rp.open_report(
        "Wren V40.18", opener=lambda url: False,
        system="Linux", release="6.8", machine="x86_64")
    assert result["status"] == "could_not_open"
    assert "zoeflapjacks@gmail.com" in result["message"]
    assert "Nothing has been sent" in result["message"]

    def boom(url):
        raise OSError("no mail program")

    result = rp.open_report("Wren V40.18", opener=boom)
    assert result["status"] == "could_not_open"
    assert "zoeflapjacks@gmail.com" in result["message"]


def test_module_has_no_sending_or_network_code():
    src = inspect.getsource(rp)
    for forbidden in ("smtplib", "sendmail", "urllib.request",
                      "socket", "requests."):
        assert forbidden not in src


def test_gui_button_beside_updates_plain_words():
    from gui.app import WrenGui
    src = inspect.getsource(WrenGui._build_licenses)
    assert 'text="Report a problem"' in src
    assert "zoeflapjacks@gmail.com" in src
    assert "send it yourself" in src
    assert "nothing is attached" in src
    assert "no chat, no memory, no code and no logs" in src
    # After the Updates panel, on the same Licenses tab.
    assert src.index('text="Check for updates"') < \
        src.index('text="Report a problem"')
    handler = inspect.getsource(
        WrenGui._report_problem_clicked)
    assert "open_report" in handler
