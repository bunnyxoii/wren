"""The camera-aware room pipeline (Stage 5 S6, last of
Stage 5) — video understanding across time, not single
stills.

The pieces existed separately: the looker takes single
camera stills, the screen watcher hashes frames for
change, the live-room queue is an inbox, the decider
scores candidates, the seeing loop runs vision on its own
thread, and the room is the decider live on a tick. What
did not exist was the pipeline that watches frames across
time and turns what happens in the room into triggers the
decider can score. This module is the pipeline — it does
not rebuild any of the pieces.

What it watches for, across frames:

- entering the room: a face label appears that was not
  in the last frame (the first frame is the baseline — a
  face already there when the session starts is not
  entering);
- looking at the camera: one face stays still and facing
  the camera for several frames in a row. This is a
  proxy, said plainly: the frontal face detector only
  sees faces turned toward the camera, so a stable,
  centred frontal face is the camera-facing signal. True
  gaze is the VLM route, below — the box route never
  claims to read eyes;
- a raised hand: the vision model's own words say
  someone is raising a hand, or an injected hand signal
  says so. There is no hand detector in this tree — the
  VLM is the detector here, and the keywords only read
  its answer.

A trigger lands on the board like any other candidate
(``board.visual_trigger_candidate``) and the decider
scores it through the narration filter, never by points:
it speaks only when nothing else is waiting, never while
anyone is talking, never with master off, never in quiet
hours. A visual trigger never speaks on its own.

The privacy shape, asserted in the tests:

- Faces are counted and positioned, never named. A
  trigger carries a kind, an anonymous Face label, and a
  plain sentence — never a name, never a template, never
  a picture.
- No face or voice identification, ever — no stored
  biometric templates, even privately or experimentally.
  The session tracker (``tools/people_session.py``)
  holds anonymous Face 1 / Face 2 labels in RAM only,
  cleared at session end.
- Nothing in this module writes a file. Frames live in
  a bounded rolling window in RAM and are dropped as
  they age out.

The voice half waits on the voice-separation backend
(note #36) and is NOT folded in — the camera-aware
room's text + visual half proves first; the voice room
is a second proof on top of it.

Hardware, said plainly: the pipeline needs the
``camera`` switch ON and a camera; without them it
fires nothing. Face boxes need a face detector (OpenCV
with its Haar cascade file); the VLM route needs a
vision model loaded. When either is missing the
pipeline refuses plainly and never fakes a box or a
description. A weak machine without a camera or a
vision model simply has no camera room — the rest of
the app is untouched. The numbers below (centre region,
stability, frames in a row) are starting guesses, not
measurements — the real room on her T430 replaces them
with measured numbers.

Stdlib + OpenCV-when-present only. Never raises.
"""

import re
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent

# Boxes live in a 0-1000 space, whatever the camera's
# pixels are — detect_faces normalises, scripted frames
# use the same space, so the rules never care about
# resolution.
COORD_MAX = 1000

# A face counts as centred when its centre is inside the
# middle 40% of the frame, both ways. Starting guess.
CENTER_MIN = 300
CENTER_MAX = 700

# A face counts as still when its centre moves no more
# than this between frames, and its size changes by no
# more than 20%. Starting guesses.
STABLE_MOVE_MAX = 40
STABLE_SIZE_MAX_PCT = 20

# Frames in a row a face must be still and centred
# before it counts as looking at the camera. Starting
# guess — the real room measures it.
LOOK_FRAMES = 3

# The rolling window: frames older than this are dropped.
WINDOW_SECONDS = 30
MAX_FRAMES = 120

# Triggers remembered for status, newest last.
MAX_FIRED = 50

VLM_MODEL_GLOB = "Qwen2.5-VL*.gguf"

# The VLM is the detector for raised hands and for
# looking: these phrases are how its answer is read.
# The keywords only read the model's own words — they
# never invent a hand or a look.
_HAND_PHRASES = (
    "raising a hand", "raised hand", "hand up",
    "hand raised", "raising her hand", "raising his hand",
    "raising their hand", "hand in the air",
    "waving a hand", "hand is up",
)
_LOOKING_PHRASES = (
    "looking at the camera", "looking into the camera",
    "looking at me", "looking at the viewer",
    "facing the camera", "looking toward the camera",
    "looking directly at the camera",
)


def face_detector_available():
    """True only when OpenCV imports AND its frontal-face
    cascade file exists. A missing cascade is a plain no —
    the sandbox has OpenCV but no cascade file, so this is
    False here and detect_faces refuses plainly."""
    try:
        import cv2
    except Exception:
        return False
    try:
        cascade_path = Path(cv2.data.haarcascades) / \
            "haarcascade_frontalface_default.xml"
    except Exception:
        return False
    if not cascade_path.is_file():
        return False
    try:
        if not hasattr(cv2, "CascadeClassifier"):
            return False
        classifier = cv2.CascadeClassifier(str(cascade_path))
        return not classifier.empty()
    except Exception:
        return False


def vlm_model_on_disk(models_dir=None):
    """True when a Qwen2.5-VL model file sits in models/.
    On disk is not loaded — the VLM route still refuses
    plainly when no vision model is loaded."""
    try:
        root = Path(models_dir) if models_dir else BASE / "models"
        return any(root.glob(VLM_MODEL_GLOB))
    except Exception:
        return False


def detect_faces(image_path):
    """Face boxes in one still, in the 0-1000 space.

    Returns {"ok", "boxes", "error"}: boxes is a list of
    (x, y, w, h) ints, left to right. When no detector
    exists the error says so plainly and boxes is [] —
    never faked, never guessed. Never raises."""
    if not face_detector_available():
        return {"ok": False, "boxes": [],
                "error": "No face detector is available — "
                         "OpenCV's frontal-face cascade is not "
                         "installed, so I cannot count faces in "
                         "this picture."}
    try:
        import cv2
    except Exception:
        return {"ok": False, "boxes": [],
                "error": "OpenCV is not installed, so I cannot "
                         "count faces in this picture."}
    try:
        frame = cv2.imread(str(image_path))
        if frame is None:
            return {"ok": False, "boxes": [],
                    "error": "I could not open that picture."}
        height, width = frame.shape[:2]
        if width <= 0 or height <= 0:
            return {"ok": False, "boxes": [],
                    "error": "That picture has no size I can read."}
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        cascade_path = Path(cv2.data.haarcascades) / \
            "haarcascade_frontalface_default.xml"
        classifier = cv2.CascadeClassifier(str(cascade_path))
        found = classifier.detectMultiScale(
            gray, scaleFactor=1.1, minNeighbors=5,
            minSize=(30, 30))
        boxes = []
        for (x, y, w, h) in sorted(found, key=lambda b: b[0]):
            boxes.append((
                int(round(x * COORD_MAX / width)),
                int(round(y * COORD_MAX / height)),
                int(round(w * COORD_MAX / width)),
                int(round(h * COORD_MAX / height)),
            ))
        return {"ok": True, "boxes": boxes, "error": ""}
    except Exception as e:
        return {"ok": False, "boxes": [],
                "error": "Face detection failed (%s)."
                         % e.__class__.__name__}


def describe_frame_vlm(image_path, models_dir=None):
    """Ask the vision model what is happening in one frame:
    is anyone raising a hand, looking at the camera, or
    entering the room? Returns {"ok", "text", "error"} —
    when no vision model is loaded the error says so
    plainly. Never raises."""
    try:
        from tools import vision as visionmod
    except Exception as e:
        return {"ok": False, "text": "",
                "error": "the vision module could not be loaded "
                         "(%s)." % e.__class__.__name__}
    prompt = ("Look at this one frame from a room camera. "
              "In plain words, only what you can actually see: "
              "is anyone raising a hand? Is anyone looking at "
              "the camera? Is anyone entering the room? If "
              "none of those, say so.")
    try:
        result = visionmod.describe_with_vlm(
            prompt, image_path, models_dir=models_dir)
    except Exception as e:
        return {"ok": False, "text": "",
                "error": "the vision call failed (%s)."
                         % e.__class__.__name__}
    if isinstance(result, dict) and result.get("ok"):
        return {"ok": True, "text": result.get("text") or "",
                "error": ""}
    err = ""
    if isinstance(result, dict):
        err = result.get("error") or ""
    return {"ok": False, "text": "",
            "error": err or "no vision model is loaded."}


def _centre(box):
    x, y, w, h = box
    return (x + w / 2.0, y + h / 2.0)


def _is_centred(box):
    cx, cy = _centre(box)
    return CENTER_MIN <= cx <= CENTER_MAX and \
        CENTER_MIN <= cy <= CENTER_MAX


def _is_stable(prev, box):
    """This box against the previous one: the centre moved
    a little and the size barely changed."""
    pcx, pcy = _centre(prev)
    cx, cy = _centre(box)
    if abs(cx - pcx) > STABLE_MOVE_MAX:
        return False
    if abs(cy - pcy) > STABLE_MOVE_MAX:
        return False
    for old, new in ((prev[2], box[2]), (prev[3], box[3])):
        if old <= 0:
            return False
        if abs(new - old) * 100.0 / old > STABLE_SIZE_MAX_PCT:
            return False
    return True


def _mentions(text, phrases):
    low = (text or "").lower()
    return any(p in low for p in phrases)


class RoomVision:
    """The pipeline: a rolling window of frames, and the
    across-time rules that turn the window into triggers.

    Frames are fed by the caller — the looker's stills, or
    scripted frames in tests. A frame is boxes (face boxes
    in the 0-1000 space), an optional VLM description, and
    an optional injected hand signal. The pipeline never
    touches a camera itself, never writes a file, and never
    names anyone: triggers carry a kind, an anonymous Face
    label, and a plain sentence.

    Consent lives with the caller: frames are only fed
    when the camera is on and the session allows looking.
    The pipeline itself refuses frames when the camera
    switch is OFF — the decider
    enforces both again at tick time, so a trigger that
    somehow got through still never speaks."""

    def __init__(self, tracker=None, switches=None,
                 window_seconds=WINDOW_SECONDS,
                 look_frames=LOOK_FRAMES):
        try:
            from tools import people_session as psmod
            self.tracker = tracker or psmod.SessionPeopleTracker()
        except Exception:
            self.tracker = None
        self.switches = dict(switches or {})
        self.window_seconds = window_seconds
        self.look_frames = look_frames
        self.started = False
        self.on_trigger = None
        self._frames = []
        self._fired = []
        self._baseline_done = False
        self._prev_labels = set()
        self._announced_labels = set()
        self._look_history = {}
        self._look_latched = set()
        self._hand_latched = False
        self._looking_vlm_latched = False
        self._last_refusal = ""

    # --- Session ---------------------------------------------------

    def start_session(self):
        """Begin a room-vision session: the tracker starts,
        the window and the latches clear. Returns True."""
        try:
            if self.tracker is not None:
                self.tracker.start()
        except Exception:
            pass
        self.started = True
        self._frames = []
        self._fired = []
        self._baseline_done = False
        self._prev_labels = set()
        self._announced_labels = set()
        self._look_history = {}
        self._look_latched = set()
        self._hand_latched = False
        self._looking_vlm_latched = False
        self._last_refusal = ""
        return True

    def end_session(self):
        """End the session: every label, every frame, every
        latch is forgotten. Returns True."""
        try:
            if self.tracker is not None:
                self.tracker.end_session()
        except Exception:
            pass
        self.started = False
        self._frames = []
        self._fired = []
        self._baseline_done = False
        self._prev_labels = set()
        self._announced_labels = set()
        self._look_history = {}
        self._look_latched = set()
        self._hand_latched = False
        self._looking_vlm_latched = False
        self._last_refusal = ""
        return True

    # --- Feeding ---------------------------------------------------

    def feed_frame(self, boxes=None, vlm_text=None,
                   hand_raised=None, at=None, switches=None):
        """One frame: face boxes in the 0-1000 space, an
        optional VLM description, an optional injected hand
        signal (True = a hand is raised in this frame, False
        = no hand is raised, None = no hand information).
        Returns the triggers this frame fired, each
        {"kind", "label", "text", "reason", "at"} — or []
        when nothing fired, or when the frame was refused
        (camera OFF). Never raises."""
        try:
            return self._feed_frame(boxes=boxes, vlm_text=vlm_text,
                                    hand_raised=hand_raised, at=at,
                                    switches=switches)
        except Exception:
            return []

    def _feed_frame(self, boxes=None, vlm_text=None,
                    hand_raised=None, at=None, switches=None):
        sw = dict(switches) if switches is not None \
            else self.switches
        if not sw.get("camera", False):
            self._last_refusal = ("The camera switch is OFF — " "the room vision takes no frames. Turn the Camera switch on in the Switches tab to use it.")
            return []
        self._last_refusal = ""
        if not self.started:
            self.start_session()
        at = at if at is not None else time.time()
        boxes = list(boxes or [])
        labels = {}
        # Audit gap W4/W5: the people_tracker switch gates the
        # tracker — OFF skips tracker.update and the labels
        # stay empty, so no face is tracked at all.
        if self.tracker is not None and sw.get("people_tracker", False):
            try:
                labels = self.tracker.update(boxes)
            except Exception:
                labels = {}
        frame = {"at": at, "boxes": boxes, "labels": labels,
                 "vlm_text": vlm_text, "hand_raised": hand_raised}
        self._frames.append(frame)
        cutoff = at - self.window_seconds
        self._frames = [f for f in self._frames
                        if f["at"] >= cutoff][-MAX_FRAMES:]
        fired = []
        fired.extend(self._entered(labels, at))
        fired.extend(self._looking(labels, at))
        fired.extend(self._raised_hand(vlm_text, hand_raised, at))
        fired.extend(self._looking_vlm(vlm_text, at))
        for trigger in fired:
            self._fired.append(trigger)
            self._fired = self._fired[-MAX_FIRED:]
            if self.on_trigger is not None:
                try:
                    self.on_trigger(trigger)
                except Exception:
                    pass
        return fired

    def feed_image(self, image_path, vlm_text=None, at=None,
                   switches=None):
        """One camera still through the pipeline: detect the
        faces in it, then feed one frame. Returns
        (triggers, error) — the error is plain when the
        detector is missing; the frame is still fed with no
        boxes, so a missing detector means no triggers,
        never a guessed face. Never raises."""
        try:
            found = detect_faces(image_path)
        except Exception:
            found = {"ok": False, "boxes": [],
                     "error": "Face detection could not run."}
        triggers = self.feed_frame(
            boxes=found.get("boxes") or [], vlm_text=vlm_text,
            at=at, switches=switches)
        return triggers, found.get("error") or ""

    # --- Rules -----------------------------------------------------

    def _entered(self, labels, at):
        """A label in this frame that was not in the last
        one — someone came into the room. The very first
        frame is the baseline: a face already there when
        the session starts is not entering."""
        current = set(labels or {})
        if not self._baseline_done:
            self._baseline_done = True
            self._prev_labels = current
            return []
        new = sorted(current - self._prev_labels)
        self._prev_labels = current
        fired = []
        for label in new:
            if label in self._announced_labels:
                continue
            self._announced_labels.add(label)
            fired.append({
                "kind": "entered",
                "label": label,
                "text": "%s just came into the room." % label,
                "reason": "a new face appeared that was not "
                          "in the last frame",
                "at": at,
            })
        # A label that left can enter again later.
        self._announced_labels &= current
        return fired

    def _looking(self, labels, at):
        """One face, still and centred for several frames in
        a row — looking at the camera. The box route is a
        proxy (the frontal detector only sees faces turned
        toward the camera); true gaze is the VLM route."""
        fired = []
        present = set(labels or {})
        for label in sorted(present - set(self._look_history)):
            self._look_history[label] = []
        for label in list(self._look_history):
            if label not in present:
                self._look_history.pop(label, None)
                self._look_latched.discard(label)
                continue
            box = labels[label]
            history = self._look_history[label]
            history.append(box)
            history = history[-self.look_frames:]
            self._look_history[label] = history
            if len(history) < self.look_frames:
                continue
            if not all(_is_centred(b) for b in history):
                self._look_latched.discard(label)
                continue
            stable = all(
                _is_stable(history[i], history[i + 1])
                for i in range(len(history) - 1))
            if not stable:
                self._look_latched.discard(label)
                continue
            if label in self._look_latched:
                continue
            self._look_latched.add(label)
            fired.append({
                "kind": "looking",
                "label": label,
                "text": "%s is looking at the camera." % label,
                "reason": ("a face stayed still, facing the "
                           "camera, for %d frames in a row"
                           % self.look_frames),
                "at": at,
            })
        return fired

    def _raised_hand(self, vlm_text, hand_raised, at):
        """A raised hand, from the VLM's own words or an
        injected hand signal. Fires once per raising — the
        latch clears only on a frame that positively says
        no hand, so a held-up hand never retriggers."""
        signal = bool(hand_raised) or _mentions(vlm_text,
                                                _HAND_PHRASES)
        said_something = vlm_text is not None or \
            hand_raised is not None
        if signal:
            if self._hand_latched:
                return []
            self._hand_latched = True
            return [{
                "kind": "raised_hand",
                "label": "",
                "text": "Someone in the room raised a hand.",
                "reason": ("the vision model said a hand is "
                           "raised" if _mentions(
                               vlm_text, _HAND_PHRASES)
                           else "a hand detector said a hand "
                                "is raised"),
                "at": at,
            }]
        if said_something:
            self._hand_latched = False
        return []

    def _looking_vlm(self, vlm_text, at):
        """The VLM route for looking: its own words say
        someone is looking at the camera. No label — the
        words do not say which face. Same latch rule as a
        raised hand."""
        if vlm_text is None:
            return []
        if _mentions(vlm_text, _LOOKING_PHRASES):
            if self._looking_vlm_latched:
                return []
            self._looking_vlm_latched = True
            return [{
                "kind": "looking",
                "label": "",
                "text": "Someone in the room is looking at "
                        "the camera.",
                "reason": ("the vision model said someone is "
                           "looking at the camera"),
                "at": at,
            }]
        self._looking_vlm_latched = False
        return []

    # --- Reading ---------------------------------------------------

    def faces_now(self):
        """The anonymous labels in the room right now. Empty
        when the people_tracker switch is OFF — no faces are
        tracked at all then, including ones seen before the
        switch went off."""
        try:
            if not self.switches.get("people_tracker", False):
                return []
            if self.tracker is not None:
                return sorted(self.tracker.labels())
        except Exception:
            pass
        return []

    def display_faces_now(self):
        """The faces in the room right now as display labels:
        the owner face (Stage 5 S7) shows as 'Face N — Owner
        (this session)', the rest as plain Face labels. The
        triggers themselves keep the raw labels — only the
        display changes. Empty when the people_tracker switch
        is OFF."""
        try:
            if not self.switches.get("people_tracker", False):
                return []
            if self.tracker is not None:
                return [self.tracker.display_label(label)
                        for label in sorted(self.tracker.labels())]
        except Exception:
            pass
        return []

    def status(self):
        """The pipeline in one place, in plain words. Never
        raises."""
        try:
            camera_on = bool(self.switches.get("camera", False))
            return {
                "camera_on": camera_on,
                "started": bool(self.started),
                "faces_now": self.faces_now(),
                "faces_display": self.display_faces_now(),
                "face_count": len(self.faces_now()),
                "detector_available": face_detector_available(),
                "vlm_model_on_disk": vlm_model_on_disk(),
                "window_frames": len(self._frames),
                "fired_count": len(self._fired),
                "last_refusal": self._last_refusal,
                "status": (
                    "Room vision: %s. Faces in the room now: "
                    "%s. Face detector: %s. Vision model file: "
                    "%s. %d trigger(s) fired this session."
                    % ("camera OFF — taking no frames"
                       if not camera_on else
                       "watching" if self.started else
                       "ready, no frames fed yet",
                       ", ".join(self.faces_now()) or "none",
                       "available" if face_detector_available()
                       else "not available — no face detector "
                              "here, so no face counts",
                       "on disk" if vlm_model_on_disk()
                       else "not on disk",
                       len(self._fired))),
            }
        except Exception:
            return {"camera_on": False,
                    "started": False, "faces_now": [],
                    "faces_display": [],
                    "face_count": 0, "detector_available": False,
                    "vlm_model_on_disk": False, "window_frames": 0,
                    "fired_count": 0, "last_refusal": "",
                    "status": "The room vision could not be read."}
