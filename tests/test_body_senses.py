"""Body senses (Wave B, V40.11): profile is the source of truth,
senses merge profile sensors + head hardware, switch gating, and
readings from the link.
"""

import sys
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from tools import body_senses


def _rich_profile():
    """A body with every sense type the brief names."""
    return {
        "format": "wren-body-profile", "version": 1,
        "name": "TestBody", "kind": "wheeled-dual-arm",
        "head": {
            "cameras": [
                {"type": "rgb", "where": "head", "resolution": "640x480"},
                {"type": "depth", "where": "head"},
                {"type": "stereo", "where": "head"},
                {"type": "ir", "where": "head"},
            ],
            "microphones": [{"type": "array", "where": "head"}],
            "speakers": [{"type": "speaker", "where": "torso"}],
        },
        "sensors": [
            {"type": "imu", "where": "torso", "reports": "tilt"},
            {"type": "touch", "where": "left_palm", "reports": "contact"},
            {"type": "force", "where": "left_gripper", "reports": "grip_n"},
            {"type": "torque", "where": "left_elbow", "reports": "nm"},
            {"type": "orientation", "where": "torso", "reports": "heading"},
            {"type": "depth", "where": "head", "reports": "m"},
            {"type": "encoder", "where": "left_elbow", "reports": "deg"},
            {"type": "encoder", "where": "left_wheel", "reports": "rev"},
            {"type": "proximity", "where": "front", "reports": "cm"},
            {"type": "ultrasonic", "where": "front", "reports": "cm"},
            {"type": "infrared", "where": "front", "reports": "cm"},
            {"type": "time-of-flight", "where": "front", "reports": "cm"},
            {"type": "lidar", "where": "torso", "reports": "scan"},
            {"type": "bump", "where": "front", "reports": "hit"},
            {"type": "cliff", "where": "base", "reports": "drop"},
            {"type": "temperature", "where": "motor", "reports": "c"},
            {"type": "light", "where": "head", "reports": "lux"},
            {"type": "battery", "reports": "voltage_percent"},
            {"type": "power", "where": "torso", "reports": "watts"},
            {"type": "humidity", "where": "torso", "reports": "pct"},
            {"type": "gas", "where": "torso", "reports": "ppm"},
            {"type": "smoke", "where": "torso", "reports": "ppm"},
            {"type": "gps", "where": "torso", "reports": "lat_lon"},
        ],
    }


def _types(senses):
    return {s["type"] for s in senses}


class _StubLink:
    """A link that reports readings, like the fake link does."""

    def __init__(self, readings=None, status=None):
        self._readings = readings or {}
        self._status = status or {"attached": True, "transport": "fake",
                                  "battery_percent": 78,
                                  "heartbeat_alive": True,
                                  "estop_clear": True, "last_seen_ms": 5}

    def sensor_readings(self):
        return dict(self._readings)

    def status(self):
        return dict(self._status)


def test_senses_merge_profile_sensors_and_head_hardware():
    senses = body_senses.senses_for(_rich_profile())
    types = _types(senses)
    for wanted in ("camera", "microphone", "speaker", "imu", "touch",
                   "force", "encoder", "proximity", "ultrasonic",
                   "infrared", "time-of-flight", "lidar", "bump",
                   "cliff", "temperature", "light", "battery",
                   "humidity", "gas", "gps"):
        assert wanted in types, wanted
    # Four head cameras, kept distinct by subtype.
    cameras = [s for s in senses if s["type"] == "camera"]
    assert {c["subtype"] for c in cameras} == {"rgb", "depth", "stereo", "ir"}
    assert all(c["source"] == "head" for c in cameras)
    assert any(s["source"] == "sensors" for s in senses)
    # The rgb camera keeps its profile detail.
    rgb = next(c for c in cameras if c["subtype"] == "rgb")
    assert rgb["resolution"] == "640x480"


def test_senses_cover_all_brief_types():
    # Every sense type the brief names is recognised, not dropped.
    for wanted in body_senses.KNOWN_SENSE_TYPES:
        assert wanted in body_senses.KNOWN_SENSE_TYPES  # the set itself
    senses = body_senses.senses_for(_rich_profile())
    assert body_senses.KNOWN_SENSE_TYPES <= _types(senses)


def test_unlisted_sense_is_not_available():
    profile = {"sensors": [{"type": "imu", "where": "torso"}],
               "head": {"cameras": [{"type": "rgb", "where": "head"}]}}
    senses = body_senses.senses_for(profile)
    assert _types(senses) == {"imu", "camera"}
    assert "gps" not in _types(senses)
    assert "lidar" not in _types(senses)
    assert "touch" not in _types(senses)
    readings = body_senses.read_sensors(_StubLink(), profile)
    assert "gps" not in readings
    assert "lidar" not in readings


def test_empty_profile_has_no_senses():
    assert body_senses.senses_for({}) == []
    assert body_senses.senses_for({"sensors": []}) == []
    assert body_senses.read_sensors(_StubLink(), {}) == {}


def test_switched_off_body_control_means_no_senses():
    switches = {"body_control": False, "camera": True, "voice": True}
    assert body_senses.senses_for(_rich_profile(), switches) == []
    assert body_senses.read_sensors(_StubLink(), _rich_profile(),
                                    switches) == {}


def test_switched_off_camera_means_no_vision_senses():
    switches = {"body_control": True, "camera": False, "voice": True}
    types = _types(body_senses.senses_for(_rich_profile(), switches))
    assert "camera" not in types
    assert "lidar" not in types
    assert "depth" not in types
    # Non-vision senses stay available.
    for kept in ("imu", "touch", "microphone", "speaker", "battery",
                 "gps", "temperature"):
        assert kept in types, kept
    readings = body_senses.read_sensors(_StubLink(), _rich_profile(),
                                        switches)
    assert not any(k.startswith("camera@") for k in readings)
    assert "imu@torso" in readings


def test_switched_off_voice_means_no_mic_or_speaker():
    switches = {"body_control": True, "camera": True, "voice": False}
    types = _types(body_senses.senses_for(_rich_profile(), switches))
    assert "microphone" not in types
    assert "speaker" not in types
    assert "camera" in types
    assert "imu" in types


def test_all_switches_on_means_all_senses():
    switches = {"body_control": True, "camera": True, "voice": True}
    assert _types(body_senses.senses_for(_rich_profile(), switches)) \
        == _types(body_senses.senses_for(_rich_profile()))


def test_read_sensors_returns_link_readings():
    link = _StubLink(readings={
        "battery": 78, "imu@torso": {"tilt_deg": 2.5},
        "temperature@motor": 41.0, "gps@torso": (51.5, -0.12),
    })
    readings = body_senses.read_sensors(link, _rich_profile())
    assert readings["battery"]["value"] == 78
    assert readings["imu@torso"]["value"] == {"tilt_deg": 2.5}
    assert readings["temperature@motor"]["value"] == 41.0
    # A sense the link says nothing about: present, value None.
    assert "touch@left_palm" in readings
    assert readings["touch@left_palm"]["value"] is None
    assert readings["touch@left_palm"]["available"] is True


def test_read_sensors_battery_from_status_when_no_readings_method():
    class StatusOnlyLink:
        def status(self):
            return {"attached": True, "transport": "fake",
                    "battery_percent": 63, "heartbeat_alive": True,
                    "estop_clear": True, "last_seen_ms": 5}

    readings = body_senses.read_sensors(
        StatusOnlyLink(),
        {"sensors": [{"type": "battery", "reports": "voltage_percent"},
                     {"type": "imu", "where": "torso"}]})
    assert readings["battery"]["value"] == 63
    assert readings["imu@torso"]["value"] is None


def test_read_sensors_no_link_means_no_values_not_no_senses():
    readings = body_senses.read_sensors(None, _rich_profile())
    assert "imu@torso" in readings
    assert all(r["value"] is None for r in readings.values())


def test_read_sensors_broken_link_never_crashes():
    class BrokenLink:
        def sensor_readings(self):
            raise RuntimeError("link is down")

    readings = body_senses.read_sensors(BrokenLink(), _rich_profile())
    assert "imu@torso" in readings
    assert readings["imu@torso"]["value"] is None


def test_read_sensors_fake_body_link_if_wave_a_landed():
    try:
        from tools.body_link import FakeBodyLink
    except ImportError:
        pytest.skip("Wave A tools/body_link.py not landed yet")
    link = FakeBodyLink()
    profile = {"sensors": [{"type": "battery", "reports": "voltage_percent"},
                           {"type": "imu", "where": "torso"}]}
    readings = body_senses.read_sensors(link, profile)
    assert "battery" in readings
    assert "imu@torso" in readings
    # The fake link reports its battery through status().
    assert readings["battery"]["value"] is not None


def test_capability_list_reexports_profile_capabilities():
    try:
        from tools.body_profile import profile_capabilities
    except ImportError:
        pytest.skip("Wave A tools/body_profile.py not landed yet")
    profile = _rich_profile()
    expected = profile_capabilities(profile)
    assert isinstance(expected, dict) and "senses" in expected
    assert body_senses.capability_list(profile) == expected["senses"]
    # The live CAN list never claims a sense the profile lacks.
    assert "gps" in body_senses.capability_list(profile)
    assert "gps" not in body_senses.capability_list(
        {"sensors": [{"type": "imu", "where": "torso"}]})
