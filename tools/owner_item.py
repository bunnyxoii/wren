"""NOT LIVE YET (V40.28): no live caller in main/gui/chat; live owner checks do not consult this.

Owner identification by ITEM (Wave B, V40.11).

Bunny's design (brief, "How Wren knows its owner", Dec 8, 2026):
the owner is known by an ITEM, not by a device — she rejected the
device idea (phone / headband / beacon / controller), so no
device-based identification is built here, ever.

- The owner picks a visible mark — an item they put on — and Wren
  remembers it as a plain-words description, stored in
  ``self/body/owner_item.json`` (owner-only).
- The item helps Wren FIND its owner; it NEVER overrides the
  face/voice check. ``check_owner()`` needs the item AND the
  session face/voice to agree. If they disagree, the answer is
  "unsure" — Wren asks instead of obeying. Another person wearing
  the item is "unsure", never "owner".
- Losing the item NEVER locks the owner out. The item is a
  convenience, not a key. The fallback is the session face/voice
  Wren already knows, plus a secret word / PIN only the owner
  knows, plus re-introduction — ``fallback_identify()``. The secret
  is stored HASHED (never plaintext) in
  ``self/body/owner_secret.json`` (owner-only).

Command authority (trust rule, not a face rule): only the owner
can give orders, plus people the owner names; strangers are
ignored, or Wren checks with the owner first.

Stdlib only. No face/voice prints or templates are stored anywhere
here — the session face/voice check lives in
``tools/session_people.py`` (RAM only, forgotten at session end).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from pathlib import Path

BODY_DIR = Path(__file__).resolve().parent.parent / "self" / "body"
OWNER_ITEM_PATH = BODY_DIR / "owner_item.json"
OWNER_SECRET_PATH = BODY_DIR / "owner_secret.json"

_HASH_ALGORITHM = "pbkdf2-sha256"
_HASH_ITERATIONS = 100_000


# -- paths -----------------------------------------------------------

def _body_dir(base=None) -> Path:
    if base is None:
        return BODY_DIR
    return Path(base) / "self" / "body"


def _item_path(base=None) -> Path:
    return _body_dir(base) / "owner_item.json"


def _secret_path(base=None) -> Path:
    return _body_dir(base) / "owner_secret.json"


def _load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def _save_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)  # owner-only files
    except OSError:
        pass


def _norm(text) -> str:
    """Plain-words comparison: case, spacing and surrounding words aside."""
    if text is None:
        return ""
    return " ".join(str(text).split()).casefold()


# -- the owner item --------------------------------------------------

def set_owner_item(description, base=None):
    """Remember the owner's visible mark, as plain words.

    Bunny picks the item; this stores her description of it. The
    item is a convenience that helps Wren find its owner fast —
    never a key, never the only signal.
    """
    description = (description or "").strip()
    if not description:
        raise ValueError("set_owner_item() needs a description")
    _save_json(_item_path(base), {"description": description})
    return description


def owner_item(base=None):
    """The stored owner-item description, or None if none is set."""
    data = _load_json(_item_path(base))
    if not isinstance(data, dict):
        return None
    description = data.get("description")
    return description.strip() if isinstance(description, str) and description.strip() else None


def clear_owner_item(base=None):
    """Forget the owner item (owner-only). Returns True if one was set."""
    path = _item_path(base)
    try:
        path.unlink()
        return True
    except OSError:
        return False


# -- the secret word / PIN (fallback, never a lockout) ----------------

def set_owner_secret(word, base=None):
    """Store the owner's secret word / PIN — HASHED, never plaintext.

    A salted PBKDF2-SHA256 digest is stored in
    ``self/body/owner_secret.json``. The word itself never touches
    the disk.
    """
    word = (word or "").strip()
    if not word:
        raise ValueError("set_owner_secret() needs a word or PIN")
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", word.encode("utf-8"), bytes.fromhex(salt),
        _HASH_ITERATIONS).hex()
    _save_json(_secret_path(base), {
        "algorithm": _HASH_ALGORITHM,
        "iterations": _HASH_ITERATIONS,
        "salt": salt,
        "hash": digest,
    })
    return True


def owner_secret_set(base=None) -> bool:
    """True when an owner secret has been stored."""
    data = _load_json(_secret_path(base))
    return isinstance(data, dict) and bool(data.get("hash"))


def _secret_matches(word, stored: dict) -> bool:
    if not isinstance(stored, dict) or not stored.get("hash"):
        return False
    try:
        salt = bytes.fromhex(stored["salt"])
        iterations = int(stored.get("iterations") or _HASH_ITERATIONS)
        digest = hashlib.pbkdf2_hmac(
            "sha256", (word or "").encode("utf-8"), salt,
            iterations).hex()
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest, stored["hash"])


def check_secret(word, base=None) -> bool:
    """True when ``word`` matches the stored owner secret."""
    return _secret_matches(word, _load_json(_secret_path(base)))


# -- the owner check ---------------------------------------------------

def check_owner(item_seen, face=None, voice=None, session_people=None,
                base=None):
    """Is this person the owner?

    Returns ``("owner" | "unsure" | "not-owner", reason)``.

    The item AND the session face/voice must agree. Disagreement
    means "unsure" — Wren asks instead of obeying. The item never
    overrides the face/voice check, and the face/voice check never
    overrides a missing item into a yes:

    - item matches + session face/voice say owner -> "owner"
    - item matches + session says someone else -> "unsure"
      (another person wearing the item)
    - item matches + face/voice unknown this session -> "unsure"
    - session says owner + item not seen -> "unsure" (owner without
      the item — use the secret-word fallback, never lock out)
    - session says a known other person + item not seen -> "not-owner"
    - nobody recognised + item not seen -> "unsure" (ask, never guess)
    - no owner item ever set -> "unsure"
    """
    stored = owner_item(base)
    item_matches = bool(stored) and bool(item_seen) \
        and _norm(item_seen) == _norm(stored)

    identified = None
    owner_name = None
    if session_people is not None:
        identified = session_people.identify(face, voice) \
            if (face is not None or voice is not None) else None
        owner_name = session_people.owner()

    if stored is None:
        return ("unsure", "no owner item has been set yet — ask, or "
                           "confirm with the secret word")

    if identified is not None and owner_name is not None:
        if identified == owner_name:
            if item_matches:
                return ("owner", f"the owner item matches and the "
                                 f"session face/voice agree this is "
                                 f"{identified}")
            return ("unsure", f"the session face/voice say this is "
                              f"{identified}, but the owner item was "
                              f"not seen — ask, or confirm with the "
                              f"secret word")
        # Identified as a known person who is not the owner.
        if item_matches:
            return ("unsure", f"the session face/voice say this is "
                              f"{identified}, not the owner, but they "
                              f"are wearing the owner item — ask, "
                              f"never obey")
        return ("not-owner", f"the session face/voice say this is "
                             f"{identified}, not the owner, and the "
                             f"owner item was not seen")

    if identified is not None:
        # Someone known, but no owner is known this session.
        return ("unsure", f"this is {identified}, but no owner has "
                          f"been introduced this session — ask")

    # Nobody recognised from the session face/voice.
    if session_people is None:
        if item_matches:
            return ("unsure", "the owner item matches but there is no "
                               "session face/voice to check it against "
                               "— ask")
        return ("not-owner", "no session identification and the owner "
                             "item was not seen")
    if item_matches:
        return ("unsure", "the owner item matches but the face/voice "
                           "are not recognised this session — ask")
    return ("unsure", "the face/voice are not recognised this session "
                       "and the owner item was not seen — ask")


def fallback_identify(name, secret, session_people, base=None) -> bool:
    """The way back in when the item is lost. Never locks the owner out.

    The owner says their name and the secret word / PIN only they
    know; when the secret matches, they are re-introduced into the
    session as the owner (keeping any face/voice the session already
    knew). Returns True on success, False when the secret is wrong
    or no secret was ever set.
    """
    if not _secret_matches(secret, _load_json(_secret_path(base))):
        return False
    name = (name or "").strip()
    if not name:
        return False
    if session_people is not None:
        session_people.introduce(name, is_owner=True)
    return True
