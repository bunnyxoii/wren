"""Random camera look-and-talk for Wren PC (V15, #17).

Looks on its own every 3-15 minutes (the same random roller
as thinking — Bunny confirmed 2026-11-10 ~20:14 that 3-15 min
is fine for looking too), never while the owner types or
speaks, a "Looking now" indicator, per-session consent,
Master switch kill. NO quiet hours (Bunny, Nov 13 ~23:11 —
fixed 22:00-07:00 windows are gone everywhere; the owner
tells Wren, and Wren decides for itself from live context).
NO 24-hour view cooldown (Bunny, Nov 13 ~21:53): the same
view is not repeated because its CONTENT matches the last
description spoken (content-word overlap over 70% = the
same scene, already said), never because a day has not passed.

Hardware-gated: when no camera is found it refuses plainly,
like the image-gen hardware gate. Capture is OpenCV when
installed, otherwise a plain refusal — no fake camera. A look
is described by the VLM (#16) or, when no vision model is
loaded, by the built-in analyse — only what was actually
seen, never guessed.

Stdlib + OpenCV-when-present only. Never raises.
"""

import random
import time

MIN_DELAY_SECONDS = 3 * 60
MAX_DELAY_SECONDS = 15 * 60
# Content overlap over this with the last description spoken
# is the same view, already said (§12.1).
REPEAT_OVERLAP = 0.7


def camera_available():
    """True when OpenCV is importable AND a camera opens.
    A missing camera is a plain no, never a guess."""
    try:
        import cv2
    except Exception:
        return False
    cap = None
    try:
        cap = cv2.VideoCapture(0)
        ok = cap.isOpened()
        return bool(ok)
    except Exception:
        return False
    finally:
        try:
            if cap is not None:
                cap.release()
        except Exception:
            pass


def capture_once(path):
    """Grab one frame from the camera to path. Returns
    (ok, error) — the error is plain when there is no camera."""
    try:
        import cv2
    except Exception:
        return False, "OpenCV is not installed, so I cannot use the camera."
    cap = None
    try:
        cap = cv2.VideoCapture(0)
        if not cap.isOpened():
            return False, "No camera was found — I cannot look."
        ok, frame = cap.read()
        if not ok or frame is None:
            return False, "The camera did not give me a picture."
        cv2.imwrite(str(path), frame)
        return True, ""
    except Exception as e:
        return False, "The camera failed (%s)." % e
    finally:
        try:
            if cap is not None:
                cap.release()
        except Exception:
            pass


def next_delay(rng=None):
    rng = rng or random
    return rng.randint(MIN_DELAY_SECONDS, MAX_DELAY_SECONDS)


def is_repeat(description, last_description):
    """True when this description is the same view already
    spoken: its content words overlap the last description by
    more than 70%. Repetition is prevented by content, not the
    clock. Never raises."""
    try:
        from tools import senses_stream as streammod
        return streammod.content_overlap(
            description or "", last_description or "") > REPEAT_OVERLAP
    except Exception:
        return False


def has_something_to_say(description):
    """A look is worth speaking about only when the description
    says something real — not "nothing", not an error, not
    empty."""
    text = (description or "").strip().lower()
    if not text:
        return False
    if text.startswith(("i could not", "no camera", "the camera",
                        "nothing", "i cannot")):
        return False
    return True


class Looker:
    """The look loop: per-session consent, random cadence,
    busy guard. The caller gives describe_fn(path) ->
    description text and on_look(text). All state is plain
    data."""

    def __init__(self, describe_fn=None, on_look=None,
                 on_looking=None, is_busy=None, on_frame=None):
        self.describe_fn = describe_fn
        self.on_look = on_look
        self.on_looking = on_looking
        self.is_busy = is_busy
        # Stage 5 S6: the camera-aware room pipeline reads
        # the still after a successful capture — on_frame is
        # called with the still's path, whether or not the
        # description was worth saying. The pipeline needs
        # frames even when nothing is worth saying, because
        # entering is about faces, not descriptions.
        self.on_frame = on_frame
        self.consent = False
        self.active = False
        self.last_look_at = None
        self.next_at = None
        # The last description spoken — the content dedupe
        # reads this, not a clock.
        self.last_description = None

    def start_session(self):
        """Per-session consent: the owner said yes to looking
        for THIS session. Returns (ok, error)."""
        if not camera_available():
            return False, ("No camera was found on this machine — "
                           "I cannot look, and I will not pretend I can.")
        self.consent = True
        self.active = True
        self.next_at = time.time() + next_delay()
        return True, ""

    def end_session(self):
        self.consent = False
        self.active = False
        return True

    def should_look(self, now=None, hour=None):
        now = now if now is not None else time.time()
        if not self.active or not self.consent:
            return False, "looking is not on for this session"
        if self.is_busy is not None:
            try:
                if self.is_busy():
                    return False, "busy"
            except Exception:
                pass
        if self.next_at is not None and now < self.next_at:
            return False, "not time yet"
        return True, ""

    def look_once(self, path="/tmp/wren_look.jpg", now=None):
        """One look: capture, describe, deliver when there is
        something to say. Returns (delivered, text_or_error)."""
        now = now if now is not None else time.time()
        ok, reason = self.should_look(now=now)
        if not ok:
            return False, reason
        self.next_at = now + next_delay()
        try:
            if self.on_looking:
                self.on_looking()
        except Exception:
            pass
        ok, err = capture_once(path)
        if not ok:
            return False, err
        try:
            if self.on_frame is not None:
                self.on_frame(path)
        except Exception:
            pass
        description = ""
        if self.describe_fn is not None:
            try:
                description = self.describe_fn(path) or ""
            except Exception as e:
                description = ""
        if not has_something_to_say(description):
            return False, "nothing worth saying in this view"
        if is_repeat(description, self.last_description):
            return False, "already talked about this view — same scene"
        self.last_description = description
        self.last_look_at = now
        text = "I looked around: %s" % description
        try:
            if self.on_look:
                self.on_look(text)
        except Exception:
            pass
        return True, text
