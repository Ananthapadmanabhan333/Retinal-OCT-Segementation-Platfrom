"""Annotation analysis on hand-built label volumes with known answers (ADR-0019)."""

from __future__ import annotations

import numpy as np

from rls_api.services import annotation_qc as qc

N_BANDS = 6
FG = [1, 2, 3, 4]


def column_volume(z: int = 2, h: int = 30, w: int = 8) -> np.ndarray:
    """Ordered layers: rows 0-4 band0, 5-9 band1, 10-14 band2, 15-17 band3, 18-20 band4, 21+."""
    edges = [0, 5, 10, 15, 18, 21, h]
    vol = np.zeros((z, h, w), np.uint8)
    for b in range(N_BANDS):
        vol[:, edges[b] : edges[b + 1], :] = b + 1
    return vol


def test_boundaries_are_first_row_of_the_deeper_band() -> None:
    b = qc.boundaries(column_volume(), N_BANDS)
    assert b.shape == (2, 5, 8)
    assert b[0, :, 0].tolist() == [5, 10, 15, 18, 21]
    vol = column_volume()
    vol[0, :, 3] = 0  # a fully unlabelled column has no boundaries
    assert np.isnan(qc.boundaries(vol, N_BANDS)[0, :, 3]).all()


def test_clean_volume_has_no_warnings() -> None:
    report = qc.quality_report(column_volume(), N_BANDS, FG)
    assert report["warnings"] == [] and report["blocking"] == []
    assert qc.blocking_issues(column_volume(), N_BANDS) == []


def test_order_violation_fragment_and_hole_are_found_exactly() -> None:
    vol = column_volume()
    vol[1, 6, 2] = 5  # band4 above band1 in column 2 of B-scan 1: out of order + fragments band1
    vol[0, 12, 5] = 0  # one unlabelled pixel inside the retina
    report = qc.quality_report(vol, N_BANDS, FG)
    codes = {w["code"]: w for w in report["warnings"]}
    assert codes["layer_order"]["count"] == 1 and codes["layer_order"]["bscans"] == [1]
    # Column 2: band1 interrupted by band4. The hole in column 5 is a hole, not a fragment.
    assert codes["fragmented_band"]["count"] == 1 and codes["fragmented_band"]["bscans"] == [1]
    assert codes["unlabelled_inside_retina"]["count"] == 1 and codes["unlabelled_inside_retina"][
        "bscans"
    ] == [0]


def test_unlabelled_vitreous_is_not_a_hole() -> None:
    vol = column_volume()
    vol[:, :5, :] = 0  # erasing above the retina is allowed
    assert qc.unlabelled_inside_retina(vol, FG).sum() == 0


def test_blocking_issues() -> None:
    assert qc.blocking_issues(np.zeros((1, 20, 20), np.uint8), N_BANDS) == [
        "the annotation is empty (no labelled pixels)"
    ]
    bad = column_volume()
    bad[0, 0, 0] = 9
    assert "outside 0..6" in qc.blocking_issues(bad, N_BANDS)[0]


def test_compare_counts_changes_dice_and_boundary_shift() -> None:
    parent = column_volume()
    child = parent.copy()
    child[0, 10:12, :] = 2  # move the band1/band2 boundary down by 2 rows on B-scan 0 (8 columns)
    cmp_ = qc.compare(parent, child, N_BANDS)
    assert cmp_["changed_pixels"] == 16 and cmp_["per_bscan_changed"] == {"0": 16}
    assert sum(cmp_["per_bscan_changed"].values()) == cmp_["changed_pixels"]
    assert cmp_["dice_per_band"]["0"] == 1.0 and cmp_["dice_per_band"]["2"] < 1.0
    shift = {b["boundary"]: b for b in cmp_["boundary_shift"]}
    assert shift[1]["max_px"] == 2.0 and shift[1]["columns_moved"] == 8
    assert shift[0]["columns_moved"] == 0 and shift[0]["mean_px"] == 0.0
    unchanged = qc.compare(parent, parent.copy(), N_BANDS)
    assert unchanged["changed_pixels"] == 0 and all(
        v == 1.0 for v in unchanged["dice_per_band"].values()
    )


def test_review_regions_rank_by_uncertainty_and_report_findings() -> None:
    vol = column_volume(z=2, h=30, w=32)
    vol[1, 6, 20] = 5
    unc = np.zeros(vol.shape, np.float32)
    unc[1, :, 16:32] = 0.8  # second segment of B-scan 1 is the most uncertain
    unc[0, :, 0:16] = 0.3
    out = qc.review_regions(vol, unc, N_BANDS, FG, segment=16, top=3)
    top = out["uncertainty_ranking"][0]
    assert (top["bscan"], top["x0"], top["x1"]) == (1, 16, 32) and top["score"] == 0.8
    assert [r["score"] for r in out["uncertainty_ranking"]] == sorted(
        (r["score"] for r in out["uncertainty_ranking"]), reverse=True
    )
    kinds = {(f["kind"], f["bscan"], f["x0"]) for f in out["anatomical_findings"]}
    assert ("layer_order", 1, 20) in kinds
    assert "not a validated threshold" in out["note"]


def test_boundaries_json_is_serialisable_with_nulls() -> None:
    import json

    vol = column_volume()
    vol[0, :, 0] = 0
    doc = qc.boundaries_json(vol, N_BANDS, {"0": "vitreous", "1": "ilm_opl"})
    text = json.dumps(doc)
    assert doc["bscans"][0][0][0] is None and doc["bscans"][0][0][1] == 5.0
    assert doc["boundaries"][0] == "vitreous|ilm_opl" and "NaN" not in text
