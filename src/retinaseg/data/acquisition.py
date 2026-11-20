"""Dataset acquisition: registered sources, verified download, safe extraction.

Rules (docs/datasets/oct5k.md, ADR-0008):

* A download goes to ``<name>.part``, is verified (size / checksum / file signature),
  then renamed. An existing target is **never overwritten**: it is re-verified instead.
* Every acquisition writes an ``ACQUISITION.json`` record (create-only) with source
  URL, licence, commercial-use status, checksums and UTC time.
* Archive passwords are never stored in code. They are read from an environment
  variable named in the source registry.
* Extracted content is untrusted data: path traversal and links are rejected, and
  nothing extracted is ever executed.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from retinaseg.provenance.hashing import HASH_PREFIX

CommercialUse = Literal["granted", "not_granted", "unknown"]
_CHUNK = 1 << 20
_TIMEOUT_S = 60


class AcquisitionError(RuntimeError):
    """Download, verification, or extraction failed."""


class DatasetSource(BaseModel):
    """A registered external data source with its licence facts."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source_id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]*$")
    title: str
    url: str
    filename: str
    landing_page: str
    expected_size: int | None = None
    expected_md5: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    expected_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    expected_magic: bytes | None = None
    licence: str
    licence_url: str | None = None
    commercial_use: CommercialUse
    citation: str
    password_env_var: str | None = None
    notes: str = ""


class AcquisitionRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source_id: str
    url: str
    filename: str
    size: int
    md5: str
    sha256: str
    licence: str
    commercial_use: CommercialUse
    acquired_utc: str
    checksum_basis: str


# --- Registry --------------------------------------------------------------------------
# Facts below were taken from the official pages on 2026-11-21 (see docs/datasets/oct5k.md).

SOURCES: dict[str, DatasetSource] = {
    s.source_id: s
    for s in (
        DatasetSource(
            source_id="oct5k_annotations",
            title="OCT5k layer + biomarker annotations (v4)",
            url="https://ndownloader.figshare.com/files/44436359",
            filename="OCT5k.zip",
            landing_page="https://doi.org/10.5522/04/22128671.v4",
            expected_size=None,  # size verified via md5; figshare reports ~48.4 MiB
            expected_md5="e3480fb94728c8481ad20ebd54ed8e7e",  # pragma: allowlist secret (public checksum)
            expected_magic=b"PK\x03\x04",
            licence="CC0-1.0",
            licence_url="https://creativecommons.org/publicdomain/zero/1.0/",
            commercial_use="granted",
            citation=(
                "Arikan M. et al. OCT5k: A dataset of multi-disease and multi-graded "
                "annotations for retinal layers. Sci Data 12, 267 (2025). "
                "doi:10.1038/s41597-024-04259-z"
            ),
            notes="Annotations only. Images come from source 'rasti2018_images'.",
        ),
        DatasetSource(
            source_id="rasti2018_images",
            title="Rasti et al. 2018 macular OCT volumes (Heidelberg Spectralis)",
            url=(
                "https://drive.usercontent.google.com/download"
                "?id=1Rv82F7CjPveyONdy1YbRHh05emCb6_Eu&export=download&confirm=t"
            ),
            filename="Macular Dataset-Heidelberg.rar",
            landing_page=(
                "https://hrabbani.site123.me/available-datasets/"
                "dataset-for-oct-classification-50-normal-48-amd-50-dme"
            ),
            expected_magic=b"Rar!\x1a\x07",
            licence="NONE STATED (provider asks for citation only)",
            licence_url=None,
            commercial_use="not_granted",
            citation=(
                "Rasti R., Rabbani H., Mehridehnavi A., Hajizadeh F. Macular OCT "
                "classification using a multi-scale convolutional neural network "
                "ensemble. IEEE Trans Med Imaging 37(4):1024-1034 (2018)."
            ),
            password_env_var="RLS_RASTI2018_ARCHIVE_PASSWORD",  # pragma: allowlist secret (env var name)
            notes=(
                "No published checksum: integrity is trust-on-first-use (sha256 recorded "
                "at first download). Password is published on the provider's page. "
                "RESEARCH-ONLY until legal review."
            ),
        ),
        DatasetSource(
            source_id="rasti2018_images_old",
            title="Rasti et al. 2018 macular OCT volumes, original packaging (Rasti_old)",
            url=(
                "https://drive.usercontent.google.com/download"
                "?id=1y7yKlDR4sP8bJ-_updZFBtHD6Yq_FO03&export=download&confirm=t"
            ),
            filename="Macular-Dataset-R.Rasti_old.rar",
            landing_page="http://cutt.ly/wGOhQeK (link used by OCT5k Prepare_Images_Download)",
            expected_magic=b"Rar!\x1a\x07",
            licence="NONE STATED (provider asks for citation only)",
            licence_url=None,
            commercial_use="not_granted",
            citation=(
                "Rasti R., Rabbani H., Mehridehnavi A., Hajizadeh F. Macular OCT "
                "classification using a multi-scale convolutional neural network "
                "ensemble. IEEE Trans Med Imaging 37(4):1024-1034 (2018)."
            ),
            password_env_var="RLS_RASTI2018_ARCHIVE_PASSWORD",  # pragma: allowlist secret (env var name)
            notes=(
                "Packaging that OCT5k MANUAL gradings reference (manual_paths.csv). "
                "Outer RAR contains password-protected zips. Trust-on-first-use sha256. "
                "RESEARCH-ONLY until legal review."
            ),
        ),
    )
}


# --- Hashing ---------------------------------------------------------------------------


def _digests(path: Path) -> tuple[str, str]:
    md5 = hashlib.md5(usedforsecurity=False)
    sha = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            md5.update(chunk)
            sha.update(chunk)
    return md5.hexdigest(), sha.hexdigest()


def _verify(path: Path, source: DatasetSource) -> tuple[str, str, str]:
    """Verify a file against the source's expectations; return (md5, sha256, basis)."""
    if source.expected_magic is not None:
        with path.open("rb") as handle:
            head = handle.read(len(source.expected_magic))
        if head != source.expected_magic:
            raise AcquisitionError(
                f"{path.name}: unexpected file signature {head!r} "
                f"(expected {source.expected_magic!r}); possibly an HTML error page"
            )
    size = path.stat().st_size
    if source.expected_size is not None and size != source.expected_size:
        raise AcquisitionError(f"{path.name}: size {size} != expected {source.expected_size}")
    md5, sha = _digests(path)
    if source.expected_md5 and md5 != source.expected_md5:
        raise AcquisitionError(f"{path.name}: md5 {md5} != published {source.expected_md5}")
    if source.expected_sha256 and sha != source.expected_sha256:
        raise AcquisitionError(f"{path.name}: sha256 mismatch")
    if source.expected_md5 or source.expected_sha256:
        basis = "verified against publisher checksum"
    else:
        basis = "trust-on-first-use (no publisher checksum)"
    return md5, sha, basis


# --- Download --------------------------------------------------------------------------


def _download(url: str, target: Path) -> None:
    if not url.startswith(("https://", "file:")):
        raise AcquisitionError(f"refusing non-HTTPS URL: {url}")
    request = urllib.request.Request(url, headers={"User-Agent": "retinaseg-acquisition/1"})  # noqa: S310
    with urllib.request.urlopen(request, timeout=_TIMEOUT_S) as response:  # noqa: S310
        with target.open("xb") as out:
            shutil.copyfileobj(response, out, _CHUNK)


def acquire(source: DatasetSource, dest_dir: Path) -> AcquisitionRecord:
    """Download (if absent) and verify ``source`` into ``dest_dir``; never overwrite."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / source.filename
    record_path = dest_dir / "ACQUISITION.json"

    if not target.exists():
        part = target.with_name(target.name + ".part")
        if part.exists():
            part.unlink()  # stale partial download from an interrupted run
        try:
            _download(source.url, part)
            _verify(part, source)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        part.rename(target)

    md5, sha, basis = _verify(target, source)
    record = AcquisitionRecord(
        source_id=source.source_id,
        url=source.url,
        filename=source.filename,
        size=target.stat().st_size,
        md5=md5,
        sha256=HASH_PREFIX + sha,
        licence=source.licence,
        commercial_use=source.commercial_use,
        acquired_utc=datetime.now(UTC).replace(microsecond=0).isoformat(),
        checksum_basis=basis,
    )
    if record_path.exists():
        existing = AcquisitionRecord.model_validate_json(record_path.read_text("utf-8"))
        if (existing.sha256, existing.size) != (record.sha256, record.size):
            raise AcquisitionError(
                f"{target.name} differs from its first acquisition "
                f"({existing.sha256} vs {record.sha256}); refusing to continue"
            )
        return existing
    record_path.write_text(record.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return record


# --- Extraction ------------------------------------------------------------------------


def find_7zip() -> str | None:
    found = shutil.which("7z")
    if found:
        return found
    for candidate in (r"C:\Program Files\7-Zip\7z.exe", r"C:\Program Files (x86)\7-Zip\7z.exe"):
        if Path(candidate).is_file():
            return candidate
    return None


def _check_member_paths(names: list[str]) -> None:
    for name in names:
        normalised = name.replace("\\", "/")
        if (
            normalised.startswith("/")
            or ":" in normalised.split("/")[0]
            or ".." in normalised.split("/")
        ):
            raise AcquisitionError(f"unsafe archive member path: {name!r}")


def list_archive(archive: Path, password: str | None = None) -> list[str]:
    exe = find_7zip()
    if exe is None:
        raise AcquisitionError("7-Zip not found")
    args = [exe, "l", "-slt", "-ba", f"-p{password or ''}", str(archive)]
    proc = subprocess.run(args, capture_output=True, text=True, check=False)  # noqa: S603
    if proc.returncode != 0:
        raise AcquisitionError(f"cannot list {archive.name}: {proc.stderr.strip()[:300]}")
    return [
        line[len("Path = ") :] for line in proc.stdout.splitlines() if line.startswith("Path = ")
    ]


def extract(source: DatasetSource, archive: Path, out_dir: Path) -> list[Path]:
    """Extract an archive into a new, empty ``out_dir`` (never into an existing tree)."""
    if out_dir.exists() and any(out_dir.iterdir()):
        raise AcquisitionError(f"{out_dir} is not empty; refusing to extract over it")
    password = os.environ.get(source.password_env_var) if source.password_env_var else None
    if source.password_env_var and not password:
        raise AcquisitionError(
            f"set {source.password_env_var} (password is published on {source.landing_page})"
        )
    _check_member_paths(list_archive(archive, password))
    exe = find_7zip()
    if exe is None:
        raise AcquisitionError("7-Zip not found")
    out_dir.mkdir(parents=True, exist_ok=True)
    args = [exe, "x", "-y", "-snl-", f"-p{password or ''}", f"-o{out_dir}", str(archive)]
    proc = subprocess.run(args, capture_output=True, text=True, check=False)  # noqa: S603
    if proc.returncode != 0:
        raise AcquisitionError(f"extraction failed: {proc.stderr.strip()[:300]}")
    extracted = [p for p in out_dir.rglob("*") if p.is_file()]
    links = [p for p in out_dir.rglob("*") if p.is_symlink()]
    if links:
        raise AcquisitionError(f"archive contained links: {links[:3]}")
    return extracted


def summarise_tree(root: Path) -> dict[str, object]:
    """Count files by extension (for untrusted-content review)."""
    counts: dict[str, int] = {}
    total = 0
    for path in root.rglob("*"):
        if path.is_file():
            total += path.stat().st_size
            ext = path.suffix.lower() or "<none>"
            counts[ext] = counts.get(ext, 0) + 1
    return {"files_by_extension": dict(sorted(counts.items())), "total_bytes": total}


def write_json_once(path: Path, payload: object) -> None:
    """Create-only JSON write (never overwrites)."""
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
        handle.write("\n")
