"""Picture slot, open architectures (V40.12, Bunny Dec 9): the slot
must accept ANY image model the user points at — the listed
variants are examples only, never a limit. Flux and SD3 load with
their own pipeline classes; the family is DETECTED from the model
itself (its model_index.json or its checkpoint keys), never guessed
from the filename. A model not on the list must still work."""

import json
import struct

import pytest

from tools import image_gen as ig


def _fake_checkpoint(path, keys):
    """A minimal valid .safetensors file whose only content is the
    given tensor names (1 float each). Built by hand — no torch,
    no safetensors writer needed; safe_open reads the header."""
    header = {}
    offset = 0
    for key in keys:
        header[key] = {"dtype": "F32", "shape": [1],
                       "data_offsets": [offset, offset + 4]}
        offset += 4
    blob = json.dumps(header).encode("utf-8")
    data = b"\x00\x00\x00\x00" * len(keys)
    with open(path, "wb") as f:
        f.write(struct.pack("<Q", len(blob)))
        f.write(blob)
        f.write(data)


# --- folder detection (model_index.json) -----------------------------------


def test_detect_family_from_index(tmp_path):
    cases = {
        "StableDiffusionPipeline": "sd15",
        "StableDiffusionXLPipeline": "sdxl",
        "FluxPipeline": "flux",
        "StableDiffusion3Pipeline": "sd3",
        "FluxImg2ImgPipeline": "flux",
        "SomethingElsePipeline": None,
    }
    for class_name, family in cases.items():
        d = tmp_path / class_name
        d.mkdir()
        (d / "model_index.json").write_text(
            json.dumps({"_class_name": class_name,
                        "_diffusers_version": "0.43.0"}),
            encoding="utf-8")
        assert ig._detect_family_from_index(d) == family, class_name


def test_detect_family_from_index_missing_is_none(tmp_path):
    assert ig._detect_family_from_index(tmp_path) is None


# --- checkpoint detection (weight keys) ---------------------------------------


def test_detect_family_from_checkpoint(tmp_path):
    pytest.importorskip("safetensors")
    cases = [
        (["transformer_blocks.0.attn.to_q.weight",
          "transformer_blocks.0.mlp.0.weight"], "flux"),
        (["single_transformer_blocks.0.attn.to_q.weight"], "flux"),
        (["joint_blocks.0.attn.to_q.weight",
          "joint_blocks.0.mlp.0.weight"], "sd3"),
        (["text_encoder_2.text_model.encoder.layers.0.weight",
          "unet.down_blocks.0.weight"], "sdxl"),
        (["unet.down_blocks.0.weight",
          "text_encoder.text_model.encoder.layers.0.weight"], "sd15"),
    ]
    for i, (keys, family) in enumerate(cases):
        path = tmp_path / ("model%d.safetensors" % i)
        _fake_checkpoint(path, keys)
        assert ig._detect_family_from_checkpoint(path) == family, keys


def test_detect_family_from_checkpoint_missing_is_none(tmp_path):
    assert ig._detect_family_from_checkpoint(
        tmp_path / "nope.safetensors") is None


# --- pipeline class order --------------------------------------------------------


def test_pipeline_classes_detected_family_first(tmp_path):
    # A Flux folder: FluxPipeline first, then the rest.
    d = tmp_path / "flux-model"
    d.mkdir()
    (d / "model_index.json").write_text(
        json.dumps({"_class_name": "FluxPipeline"}),
        encoding="utf-8")
    classes = ig._pipeline_classes_for_variant("sd-1-5", d)
    assert classes[0] == "FluxPipeline"
    assert set(classes) == {"StableDiffusionPipeline",
                            "StableDiffusionXLPipeline",
                            "FluxPipeline",
                            "StableDiffusion3Pipeline"}
    # An SD3 folder: SD3 first.
    d2 = tmp_path / "sd3-model"
    d2.mkdir()
    (d2 / "model_index.json").write_text(
        json.dumps({"_class_name": "StableDiffusion3Pipeline"}),
        encoding="utf-8")
    assert ig._pipeline_classes_for_variant("sd-1-5", d2)[0] == \
        "StableDiffusion3Pipeline"


def test_pipeline_classes_undetectable_defaults_to_sd15(tmp_path):
    # No model at the path: SD 1.5 first (the default), all four
    # classes still tried — the slot never refuses for not
    # knowing the family.
    classes = ig._pipeline_classes_for_variant(
        "sd-1-5", tmp_path / "missing")
    assert classes[0] == "StableDiffusionPipeline"
    assert len(classes) == 4


def test_pipeline_classes_variant_family_before_the_rest(tmp_path):
    # A known SDXL variant with no detectable model: SDXL first.
    classes = ig._pipeline_classes_for_variant("sdxl-base", None)
    assert classes[0] == "StableDiffusionXLPipeline"
    assert classes[1] == "StableDiffusionPipeline"
