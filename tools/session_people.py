"""Session-only person memory (Wave B, V40.11).

Wren keeps track of who is who *within a session* — the owner first
— so it can pick its owner out of a crowd. How it works (brief,
"Finding its owner in a crowd", Dec 8, 2026):

- At the start of a session Wren learns who is in front of it right
  then (told, or it asks), and keeps a session-only label on them —
  their face and their voice — while the session lasts.
- When the session ends the labels are forgotten: call
  ``forget_all()`` on session end. Told-name memory (names, who
  people are) persists elsewhere; the face/voice *link* never does.
- If a person leaves view / earshot past the grace window, the label
  drops and Wren asks again when they come back.
- If Wren is ever unsure who someone is, it asks rather than
  guesses: ``identify()`` returns ``None`` when unsure.

Hard rules (non-negotiable, from the brief and the biometric
boundary):

- IN-MEMORY ONLY. No persistence, no file, no stored face/voice
  prints or templates, ever — not even privately or experimentally.
- The ``face`` / ``voice`` arguments are opaque session tokens
  handed in by the caller (detector label ids for this session).
  They are never written anywhere, never hashed into a stored
  template, and they die with the session.
- ``identify()`` NEVER guesses: a face and a voice that disagree,
  a token that matches nobody, or a token shared by two people all
  return ``None``.

Stdlib only.
"""

from __future__ import annotations

import time

# How long a person may be out of view / earshot before their label
# drops and Wren asks again on return. Short on purpose: a stale
# name must never point at a possibly different person.
DEFAULT_GRACE_SECONDS = 60.0


class SessionPeople:
    """Who is who, for this session only. RAM only, forgotten at end."""

    def __init__(self, grace_seconds: float = DEFAULT_GRACE_SECONDS,
                 clock=None):
        self._grace = float(grace_seconds)
        self._clock = clock or time.monotonic
        # name -> {"face": token|None, "voice": token|None,
        #          "is_owner": bool, "last_seen": float}
        # Insertion order = introduction order; owner is listed first
        # by people(), not by moving the entry.
        self._people: dict[str, dict] = {}

    # -- internals ---------------------------------------------------

    def _now(self) -> float:
        return float(self._clock())

    def _is_stale(self, entry: dict) -> bool:
        return (self._now() - entry["last_seen"]) > self._grace

    def _live(self, name: str):
        """The entry for ``name`` if it is still within its grace window.

        A stale entry is dropped on the spot — a label past its grace
        window is gone, and Wren asks again on return.
        """
        entry = self._people.get(name)
        if entry is None:
            return None
        if self._is_stale(entry):
            del self._people[name]
            return None
        return entry

    def _drop_stale(self) -> None:
        for name in list(self._people):
            self._live(name)

    # -- the contract ------------------------------------------------

    def introduce(self, name, face=None, voice=None, is_owner=False):
        """Learn (or re-learn) who someone is, for this session.

        ``name`` is the told name. ``face`` / ``voice`` are the
        caller's opaque session tokens for them, or None when that
        signal was not seen this time. Re-introducing a known name
        refreshes their label and keeps any token not given again —
        so the owner re-introducing themself after losing the item
        does not wipe what the session already knew.
        """
        name = (name or "").strip()
        if not name:
            raise ValueError("introduce() needs a name")
        if is_owner:
            # One owner. A new owner introduction demotes the old one.
            for other, entry in self._people.items():
                if other != name and entry.get("is_owner"):
                    entry["is_owner"] = False
        entry = self._people.get(name)
        if entry is None:
            entry = {"face": None, "voice": None, "is_owner": False,
                     "last_seen": self._now()}
            self._people[name] = entry
        if face is not None:
            entry["face"] = face
        if voice is not None:
            entry["voice"] = voice
        if is_owner:
            entry["is_owner"] = True
        entry["last_seen"] = self._now()
        return name

    def identify(self, face=None, voice=None):
        """Who is this? A name, or None — NEVER a guess.

        Face and voice are matched against the session labels. Both
        signals, when given, must agree on the same person; a face
        that says one person and a voice that says another (or says
        nobody) returns None. A token matching nobody, or two people
        at once, also returns None. A match refreshes that person's
        label — they are in view / earshot right now.
        """
        if face is None and voice is None:
            return None
        self._drop_stale()
        face_names = set()
        voice_names = set()
        if face is not None:
            face_names = {n for n, e in self._people.items()
                          if e.get("face") is not None
                          and e["face"] == face}
        if voice is not None:
            voice_names = {n for n, e in self._people.items()
                           if e.get("voice") is not None
                           and e["voice"] == voice}
        if face is not None and voice is not None:
            agreed = face_names & voice_names
            if len(agreed) != 1:
                return None
            name = next(iter(agreed))
        elif face is not None:
            if len(face_names) != 1:
                return None
            name = next(iter(face_names))
        else:
            if len(voice_names) != 1:
                return None
            name = next(iter(voice_names))
        self._people[name]["last_seen"] = self._now()
        return name

    def owner(self):
        """The owner's name this session, or None if not introduced."""
        self._drop_stale()
        for name, entry in self._people.items():
            if entry.get("is_owner"):
                return name
        return None

    def people(self):
        """Everyone introduced this session, owner first."""
        self._drop_stale()
        names = list(self._people)
        owner_name = self.owner()
        if owner_name in names:
            names.remove(owner_name)
            names.insert(0, owner_name)
        return names

    def forget_all(self):
        """Session end: forget every label. Nothing survives this."""
        self._people.clear()

    def drop_if_stale(self, name):
        """Drop ``name``'s label if they are past the grace window.

        Returns True when the label was dropped, False when the
        person is still within grace (or was never introduced).
        Wren asks again when they come back.
        """
        entry = self._people.get(name)
        if entry is None:
            return False
        if self._is_stale(entry):
            del self._people[name]
            return True
        return False
