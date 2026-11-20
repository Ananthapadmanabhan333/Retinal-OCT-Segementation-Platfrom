"""Acquisition (verified, non-overwriting download) and metadata schema tests."""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

import pytest
from pydantic import ValidationError

from retinaseg.data.acquisition import (
    SOURCES,
    AcquisitionError,
    DatasetSource,
    _check_member_paths,
    acquire,
    extract,
    find_7zip,
    summarise_tree,
    write_json_once,
)
from retinaseg.data.schema import (
    AnnotationRecord,
    DatasetIndex,
    ImageRecord,
    SourceRecord,
    SpatialCalibration,
)

PAYLOAD = b"PK\x03\x04synthetic archive bytes"


def _source(
    tmp_path: Path, md5: str | None = None, magic: bytes | None = b"PK\x03\x04"
) -> DatasetSource:
    origin = tmp_path / "origin.zip"
    origin.write_bytes(PAYLOAD)
    return DatasetSource(
        source_id="synthetic",
        title="synthetic",
        url=origin.as_uri(),
        filename="data.zip",
        landing_page="n/a",
        expected_md5=md5,
        expected_magic=magic,
        licence="SYNTHETIC",
        commercial_use="unknown",
        citation="n/a",
    )


def test_registry_records_licence_facts() -> None:
    assert SOURCES["oct5k_annotations"].commercial_use == "granted"
    assert SOURCES["oct5k_annotations"].licence == "CC0-1.0"
    for sid in ("rasti2018_images", "rasti2018_images_old"):
        assert SOURCES[sid].commercial_use == "not_granted"
        assert SOURCES[sid].password_env_var  # password never stored in code


def test_acquire_verifies_and_never_overwrites(tmp_path: Path) -> None:
    src = _source(tmp_path, md5=hashlib.md5(PAYLOAD, usedforsecurity=False).hexdigest())
    dest = tmp_path / "dest"
    rec = acquire(src, dest)
    assert rec.checksum_basis == "verified against publisher checksum"
    assert (dest / "data.zip").read_bytes() == PAYLOAD
    assert acquire(src, dest) == rec  # second run re-verifies, returns first record
    (dest / "data.zip").write_bytes(PAYLOAD + b"tampered")
    with pytest.raises(AcquisitionError):
        acquire(src, dest)


def test_bad_checksum_leaves_no_file(tmp_path: Path) -> None:
    src = _source(tmp_path, md5="0" * 32)
    with pytest.raises(AcquisitionError, match="md5"):
        acquire(src, tmp_path / "dest")
    assert not any((tmp_path / "dest").iterdir())


def test_html_error_page_is_rejected_by_signature(tmp_path: Path) -> None:
    src = _source(tmp_path, magic=b"Rar!\x1a\x07")
    with pytest.raises(AcquisitionError, match="signature"):
        acquire(src, tmp_path / "dest")


def test_tofu_recorded_without_publisher_checksum(tmp_path: Path) -> None:
    rec = acquire(_source(tmp_path), tmp_path / "dest")
    assert rec.checksum_basis.startswith("trust-on-first-use")
    assert rec.sha256.startswith("sha256:")


def test_non_https_refused(tmp_path: Path) -> None:
    src = _source(tmp_path).model_copy(update={"url": "http://example.invalid/x.zip"})
    with pytest.raises(AcquisitionError, match="non-HTTPS"):
        acquire(src, tmp_path / "dest")


@pytest.mark.parametrize("name", ["../evil.txt", "/abs/path", "C:/win", "a/../../b"])
def test_unsafe_archive_paths_rejected(name: str) -> None:
    with pytest.raises(AcquisitionError, match="unsafe"):
        _check_member_paths([name])


def test_write_json_once(tmp_path: Path) -> None:
    write_json_once(tmp_path / "a.json", {"x": 1})
    with pytest.raises(FileExistsError):
        write_json_once(tmp_path / "a.json", {"x": 2})


# --- schema -------------------------------------------------------------------------

CAL = SpatialCalibration(source="dataset_documentation_nominal", verified=False)


def _image(i: int = 0) -> ImageRecord:
    return ImageRecord(
        image_id=f"ds/v/{i}",
        dataset="ds",
        subject_id="v",
        volume_id="v",
        diagnosis_group="A",
        bscan_index=i,
        relpath=f"raw/{i}.tif",
        sha256="sha256:" + "1" * 64,
        height=4,
        width=4,
        dtype="uint8",
        device="synthetic",
        calibration=CAL,
        commercial_use="not_granted",
        research_only=True,
    )


def _ann(image_id: str, **kw: object) -> AnnotationRecord:
    fields: dict[str, object] = dict(  # noqa: C408 - keyword form reads best here
        annotation_id=f"{image_id}/g1",
        image_id=image_id,
        grading_slot="g1",
        origin="manual",
        is_reference_standard=True,
        format="boundary_csv",
        relpath="a.csv",
        sha256="sha256:" + "2" * 64,
        space_height=4,
        space_width=4,
        commercial_use="granted",
    )
    fields.update(kw)
    return AnnotationRecord.model_validate(fields)


def _index(**kw: object) -> DatasetIndex:
    fields: dict[str, object] = dict(  # noqa: C408 - keyword form reads best here
        dataset="ds",
        ontology_version="0.2.0-draft",
        label_mapping={0: "vitreous"},
        sources=(SourceRecord(source_id="s", sha256="x", licence="l", commercial_use="unknown"),),
        images=(_image(),),
        annotations=(_ann("ds/v/0"),),
    )
    fields.update(kw)
    return DatasetIndex.model_validate(fields)


def test_calibration_gating_and_scaling() -> None:
    assert not CAL.measurements_allowed
    ok = SpatialCalibration(
        axial_um_per_px=3.9, lateral_um_per_px=11.0, source="vendor_metadata", verified=True
    )
    assert ok.measurements_allowed
    half = ok.scaled(0.5, 0.5)
    assert half.axial_um_per_px == pytest.approx(7.8) and half.lateral_um_per_px == pytest.approx(
        22.0
    )


def test_model_output_can_never_be_reference_standard() -> None:
    with pytest.raises(ValidationError, match="never be a reference"):
        _ann("ds/v/0", origin="automatic_model_output", is_reference_standard=True)


def test_index_integrity_and_version(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="unknown images"):
        _index(annotations=(_ann("ds/v/9"),))
    with pytest.raises(ValidationError, match="duplicate image_id"):
        _index(images=(_image(), _image()))
    idx = _index()
    assert idx.version_id == _index().version_id
    assert idx.version_id != _index(label_mapping={0: "rnfl"}).version_id
    assert idx.research_only
    idx.write(tmp_path / "i.json")
    assert DatasetIndex.read(tmp_path / "i.json").version_id == idx.version_id
    with pytest.raises(FileExistsError):
        idx.write(tmp_path / "i.json")


# --- extraction (needs 7-Zip) ---------------------------------------------------------

needs_7z = pytest.mark.skipif(find_7zip() is None, reason="7-Zip not installed")


def _zip(path: Path, members: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return path


@needs_7z
def test_extract_into_new_directory_and_summarise(tmp_path: Path) -> None:
    archive = _zip(tmp_path / "a.zip", {"vol/Image 1.TIFF": b"x" * 10, "vol/notes.txt": b"y"})
    src = _source(tmp_path)
    files = extract(src, archive, tmp_path / "out")
    assert sorted(p.name for p in files) == ["Image 1.TIFF", "notes.txt"]
    summary = summarise_tree(tmp_path / "out")
    assert summary["files_by_extension"] == {".tiff": 1, ".txt": 1}
    with pytest.raises(AcquisitionError, match="not empty"):
        extract(src, archive, tmp_path / "out")


@needs_7z
def test_extract_rejects_path_traversal_archive(tmp_path: Path) -> None:
    archive = _zip(tmp_path / "evil.zip", {"../escape.txt": b"bad"})
    with pytest.raises(AcquisitionError, match="unsafe"):
        extract(_source(tmp_path), archive, tmp_path / "out")
    assert not (tmp_path / "escape.txt").exists()


@needs_7z
def test_extract_requires_password_env_when_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = _zip(tmp_path / "a.zip", {"f.txt": b"x"})
    src = _source(tmp_path).model_copy(update={"password_env_var": "RLS_TEST_ARCHIVE_PW"})
    monkeypatch.delenv("RLS_TEST_ARCHIVE_PW", raising=False)
    with pytest.raises(AcquisitionError, match="RLS_TEST_ARCHIVE_PW"):
        extract(src, archive, tmp_path / "out")
