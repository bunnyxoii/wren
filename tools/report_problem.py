"""Report a problem (V40.18, Bunny Dec 12): open the user's own
email program with a pre-filled message to zoeflapjacks@gmail.com.

The user reviews, edits and sends it themselves. Wren never sends
anything, never attaches anything, and never includes chat, memory,
code, logs or any private data. The only pre-filled facts are the
Wren version and the operating system/platform, plus plain prompts
for the user to answer. No telemetry, no network call by Wren.
"""

import platform
import urllib.parse
import webbrowser

REPORT_EMAIL = "zoeflapjacks@gmail.com"


def platform_line(system=None, release=None, machine=None):
    system = system or platform.system() or "unknown system"
    release = release if release is not None else platform.release()
    machine = machine if machine is not None else platform.machine()
    parts = [str(system)]
    if release:
        parts.append(str(release))
    if machine:
        parts.append("(%s)" % machine)
    return " ".join(parts)


def report_subject(version):
    label = (version or "Wren").strip()
    return "%s problem report" % label


def report_body(version, system=None, release=None, machine=None):
    return (
        "Hello,\n\n"
        "I found a problem with Wren and I am reporting it.\n\n"
        "Wren version: %s\n"
        "My system: %s\n\n"
        "What happened:\n"
        "(Please write what went wrong here.)\n\n"
        "What I expected to happen:\n"
        "(Please write what you expected here.)\n\n"
        "Steps to make it happen again:\n"
        "1. \n"
        "2. \n"
        "3. \n\n"
        "Anything else that might help:\n"
        "(Optional. Please do not paste private chats or "
        "passwords.)\n"
    ) % ((version or "Wren").strip(),
         platform_line(system, release, machine))


def mailto_url(version, system=None, release=None, machine=None):
    query = urllib.parse.urlencode({
        "subject": report_subject(version),
        "body": report_body(version, system, release, machine),
    }, quote_via=urllib.parse.quote)
    return "mailto:%s?%s" % (REPORT_EMAIL, query)


def open_report(version, opener=None, system=None, release=None,
                machine=None):
    """Open the user's email program. Returns a plain result dict.
    Never sends mail; opener only opens the mailto link. If opening
    fails, the result names the address to copy by hand."""
    url = mailto_url(version, system, release, machine)
    opener = opener or webbrowser.open
    try:
        opened = opener(url)
    except Exception:
        opened = False
    if opened:
        return {
            "status": "opened",
            "email": REPORT_EMAIL,
            "url": url,
            "message": (
                "Your email program should now be open with a "
                "message to %s. Please check it, write what "
                "happened, and send it yourself when you are "
                "ready. Wren has not sent anything and has "
                "attached nothing." % REPORT_EMAIL),
        }
    return {
        "status": "could_not_open",
        "email": REPORT_EMAIL,
        "url": url,
        "message": (
            "I could not open an email program on this computer. "
            "Please email %s yourself and say which Wren version "
            "you have (%s), your system (%s), what happened, what "
            "you expected, and the steps to make it happen again. "
            "Nothing has been sent."
            % (REPORT_EMAIL, (version or "Wren").strip(),
               platform_line(system, release, machine))),
    }
