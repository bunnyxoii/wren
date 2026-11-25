"""People session tracker + session name binding for Wren PC
(V15, #18).

RAM-only anonymous Face 1 / Face 2 labels by bounding-box
position, cleared at session end, never linked to a name or a
biometric. A told name binds to a Face label for that session
only, after confirmation — the binding dies with the session,
and nothing about a face is ever written to disk.

Needs a camera (#17's gate): without one, the tracker refuses
plainly. Faces come from the caller's detector (OpenCV when
present); this module is the labels, the session, and the
binding — it never touches a camera itself.

Stdlib only. Never raises.
"""

import re


class SessionPeopleTracker:
    """Anonymous faces in this session only. A face is a
    bounding box; the label is its position (left to right).
    start() begins a session, end_session() clears every label.
    Nothing is stored anywhere else."""

    def __init__(self):
        self.active = False
        self.faces = {}  # label -> {"box": (x, y, w, h), "seen": n}
        self._owner_label = None  # a session label, or None

    def start(self):
        self.active = True
        self.faces = {}
        self._owner_label = None
        return True

    def end_session(self):
        self.active = False
        self.faces = {}
        self._owner_label = None
        return True

    def update(self, boxes):
        """Feed the detected face boxes [(x, y, w, h), ...].
        Labels follow position: the leftmost face is Face 1.
        Returns {label: box}. A face that moved stays its label
        when its box still overlaps the old one; otherwise it is
        a new face in order."""
        if not self.active:
            return {}
        boxes = sorted(boxes or [], key=lambda b: b[0])
        new_faces = {}
        for i, box in enumerate(boxes):
            label = "Face %d" % (i + 1)
            seen = 1
            for old_label, old in self.faces.items():
                if _overlaps(box, old["box"]):
                    seen = old.get("seen", 0) + 1
                    break
            new_faces[label] = {"box": box, "seen": seen}
        self.faces = new_faces
        return {label: info["box"]
                for label, info in self.faces.items()}

    def labels(self):
        return sorted(self.faces.keys())

    def count(self):
        return len(self.faces)

    @property
    def owner_label(self):
        """The face label marked as the owner this session,
        or None. A session label only — never a name, never
        a template, never stored anywhere."""
        return self._owner_label

    def mark_owner(self, label):
        """Explicit in-session owner mark only, mirroring
        the voice separator's mark_owner (Stage 5 S7).
        Returns True if the label is a real face in this
        session and was marked, else False (no session,
        unknown label). Never called automatically by
        anything in this module — the caller says "it's me"
        and the owner-recognition coordinator calls this.
        Clears with end_session()."""
        if not self.active or label is None:
            return False
        if label not in self.faces:
            return False
        self._owner_label = label
        return True

    def display_label(self, label):
        """What the UI shows for a session label: the owner
        face shows as 'Face N — Owner (this session)',
        everything else as its plain Face label."""
        if label is not None and label == self._owner_label:
            return "%s — Owner (this session)" % label
        return label


def _overlaps(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return (ax < bx + bw and bx < ax + aw and
            ay < by + bh and by < ay + ah)


BIND_RE = re.compile(
    r"^\s*(?:that(?:'s| is)|this is|call)\s+(face\s*\d+),?\s+"
    r"([A-Z][\w'’\-]*(?: [A-Z][\w'’\-]*){0,2})\s*$", re.I)


class BindingChatFlow:
    """Bind a told name to a Face label for this session only,
    after confirmation. The binding is a dict label -> name in
    RAM; end_session() clears it with the tracker. A name is
    never a biometric and never leaves the session."""

    def __init__(self, tracker):
        self.tracker = tracker
        self.bindings = {}  # label -> name
        self._pending = None  # (label, name) awaiting confirmation

    def handle(self, text):
        """Handle a binding turn. Returns (handled, reply).
        Two steps: "that is Face 1, Violet" asks for
        confirmation; "yes" confirms it."""
        text = (text or "").strip()
        low = text.lower()
        if self._pending is not None and low in ("yes", "yeah", "yes please",
                                                 "confirm", "that's right"):
            label, name = self._pending
            self._pending = None
            self.bindings[label] = name
            return True, ("Got it — %s is %s for this session only. "
                          "I will forget the link when the session ends."
                          % (label, name))
        if self._pending is not None and low in ("no", "nope", "never mind"):
            self._pending = None
            return True, "Understood — no name linked."
        m = BIND_RE.match(text)
        if not m:
            return False, ""
        num = re.search(r"(\d+)", m.group(1))
        label = "Face %s" % num.group(1) if num else m.group(1).strip()
        name = m.group(2).strip()
        if label not in self.tracker.labels():
            return True, ("I do not see %s right now — I only link a "
                          "name to a face I can see in this session."
                          % label)
        self._pending = (label, name)
        return True, ("Is %s %s? Say yes to link the name for this "
                      "session only." % (label, name))

    def name_for(self, label):
        return self.bindings.get(label)

    def end_session(self):
        self.bindings = {}
        self._pending = None
        return True
