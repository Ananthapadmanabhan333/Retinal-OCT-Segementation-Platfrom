"""Unit tests for the Slicer module's support library (stdlib + numpy; no Slicer needed)."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import numpy as np
import pytest

from RetinaLayerSegLib import client, layers, report, synthetic

LIB = Path(__file__).resolve().parents[2] / "interfaces" / "slicer_extension" / "RetinaLayerSeg"
MAPPING = {0: "vitreous", 1: "ilm_opl", 2: "opl_isos", 3: "os", 4: "rpe", 5: "sub_rpe"}
ALLOWED_IMPORTS = set(sys.stdlib_module_names) | {"numpy", "RetinaLayerSegLib"}


def test_library_imports_only_stdlib_and_numpy() -> None:
    """Slicer's Python does not share the backend environment (no requests/torch/retinaseg)."""
    for path in (LIB / "RetinaLayerSegLib").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            for name in names:
                assert name.split(".")[0] in ALLOWED_IMPORTS, f"{path.name} imports {name}"


@pytest.mark.parametrize(
    ("name", "fmt"),
    [
        ("a.nrrd", "nrrd"),
        ("b.NII.GZ", "nii.gz"),
        ("c.nii", "nii"),
        ("d.tiff", "tiff"),
        ("e.png", "png"),
    ],
)
def test_format_of(name: str, fmt: str) -> None:
    assert client.format_of(Path(name)) == fmt


def test_segment_specs_and_ids() -> None:
    specs = layers.segment_specs(MAPPING)
    assert [s.band_id for s in specs] == list(MAPPING.values())
    assert {s.band_id for s in specs if not s.visible} == {"vitreous", "sub_rpe"}
    assert all(layers.band_of_segment(s.segment_id) == s.band for s in specs)
    assert layers.band_of_segment("Segment_1") is None
    assert len({s.colour for s in specs}) == len(specs)


def test_encode_from_masks_overlap_becomes_unlabelled() -> None:
    m0 = np.zeros((1, 4, 4), bool)
    m1 = np.zeros((1, 4, 4), bool)
    m0[0, :2] = True
    m1[0, 1:3] = True
    enc, overlap = layers.encode_from_masks({0: m0, 1: m1}, (1, 4, 4), 6)
    assert overlap == 4
    assert enc[0, 0].tolist() == [1] * 4 and enc[0, 1].tolist() == [0] * 4
    assert enc[0, 2].tolist() == [2] * 4 and enc[0, 3].tolist() == [0] * 4
    with pytest.raises(ValueError):
        layers.encode_from_masks({7: m0}, (1, 4, 4), 6)


def test_ijk_box_from_ras_with_flipped_axes() -> None:
    # IJK->RAS: i -> -R, j -> -A, k -> S, spacing (2, 1, 3), origin (10, 5, 0).
    ijk_to_ras = np.array([[-2, 0, 0, 10], [0, -1, 0, 5], [0, 0, 3, 0], [0, 0, 0, 1]], float)
    ras_to_ijk = np.linalg.inv(ijk_to_ras)
    shape = (4, 20, 10)  # k, j, i
    box = layers.ijk_box_from_ras((4, 0, 2.5), (8, 3, 3.5), ras_to_ijk, shape)
    # i from (10-8)/2=1 .. (10-4)/2=3; j from 5-3=2 .. 5; k = 1 (0.83 .. 1.17)
    assert box == (slice(1, 2), slice(2, 6), slice(1, 4))
    assert layers.ijk_box_from_ras((100, 100, 100), (101, 101, 101), ras_to_ijk, shape) is None


def test_region_stats_and_change_summary() -> None:
    _, bands, _ = synthetic.phantom(2, 64, 48, seed=1)
    enc = (bands + 1).astype(np.uint8)
    entropy = np.linspace(0, 1, enc.size, dtype=np.float32).reshape(enc.shape)
    box = (slice(0, 1), slice(0, 64), slice(0, 48))
    stats = layers.region_stats(enc, box, MAPPING, entropy)
    assert stats["pixels"] == 64 * 48
    assert sum(stats["band_pixels"].values()) == stats["pixels"]
    assert 0 <= stats["entropy_mean"] <= stats["entropy_max"] <= 1
    edited = enc.copy()
    edited[1, :2, :3] = 0
    change = layers.change_summary(enc, edited)
    assert change["changed_pixels"] == 6 and change["edited_bscans"] == [1]


def test_phantom_is_deterministic_and_labelled_synthetic() -> None:
    a, ba, info = synthetic.phantom(2, 64, 48, seed=4)
    b, bb, _ = synthetic.phantom(2, 64, 48, seed=4)
    assert np.array_equal(a, b) and np.array_equal(ba, bb)
    assert info["synthetic"] is True and "NOT annotations" in info["note"]
    assert set(np.unique(ba).tolist()) == set(range(6))


def test_report_text_distinguishes_model_uncertainty_from_clinical_certainty() -> None:
    info = {  # shape of GET /models/active
        "version": "unet@abc",
        "dataset_version": "none@untrained-test-model",
        "metrics": {"val_dice_fg": 0.5, "train_loss": 0.1},
        "research_only": True,
    }
    text = report.model_text(info)
    assert "UNTRAINED TEST MODEL" in text and "RESEARCH USE ONLY" in text
    assert "val_dice_fg = 0.5000" in text and "train_loss" not in text
    pred = {
        "prediction_id": "p",
        "metadata": {
            "per_bscan": [
                {
                    "retina_mean_entropy": 0.25,
                    "max_column_entropy": float("nan"),
                    "retina_pixels": 10.0,
                }
            ]
        },
    }
    ptext = report.prediction_text(pred, 0)
    assert "0.2500" in ptext and "n/a" in ptext and "not clinical certainty" in ptext
    assert "No annotation" in report.annotation_text(None)
    ann = {
        "annotation_id": "ann-1",
        "status": "submitted",
        "ground_truth": False,
        "revision": 2,
        "root_prediction_id": "pred-1",
        "model_version": "unet@abc",
        "author": "anna",
        "quality": {
            "warnings": [{"code": "layer_order", "message": "3 A-scan columns out of order"}]
        },
        "events": [
            {
                "status": "draft",
                "actor": "anna",
                "statement": "",
                "created_at": "2026-11-21T08:00:00Z",
            }
        ],
    }
    text_ann = report.annotation_text(ann)
    assert "not ground truth" in text_ann and "3 A-scan columns out of order" in text_ann
    assert "2026-11-21T08:00:00Z" in text_ann and "Revision:        2" in text_ann


def test_client_refuses_cleartext_tokens_to_other_hosts_and_redirects() -> None:
    with pytest.raises(ValueError, match="https"):
        client.RlsClient("http://192.168.1.20:8765", token="rls_x")  # noqa: S106 - dummy token, test input
    client.RlsClient("http://127.0.0.1:8765", token="rls_x")  # noqa: S106 - dummy token, test input  # loopback may use http
    client.RlsClient("https://rls.example.org", token="rls_x")  # noqa: S106 - dummy token, test input
    handler = client._NoRedirect()
    assert handler.redirect_request(None, None, 302, "Found", {}, "https://evil.example") is None


def test_client_accepts_an_organisational_ca_and_rejects_a_missing_one(tmp_path: Path) -> None:
    """Review M3: hospitals use internal CAs; verification stays on."""
    import ssl

    import pytest as _pytest

    from RetinaLayerSegLib.client import RlsClient

    with _pytest.raises((FileNotFoundError, ssl.SSLError, OSError)):
        RlsClient("https://rls.internal:8443", "rls_x", ca_file=str(tmp_path / "missing.pem"))
    c = RlsClient("https://rls.internal:8443", "rls_x")
    assert c.ca_file is None


def test_client_loads_a_valid_ca_file(tmp_path: Path) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "init_secrets",
        Path(__file__).resolve().parents[2] / "deploy" / "scripts" / "init_secrets.py",
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    ca, _cert, _key = mod.postgres_tls()  # any CA certificate will do
    (tmp_path / "ca.pem").write_bytes(ca)
    from RetinaLayerSegLib.client import RlsClient

    c = RlsClient("https://rls.internal:8443", "rls_x", ca_file=str(tmp_path / "ca.pem"))
    assert c.ca_file
