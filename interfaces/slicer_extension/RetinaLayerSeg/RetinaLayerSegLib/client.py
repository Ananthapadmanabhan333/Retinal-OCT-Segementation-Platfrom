"""HTTP client for the RLS API (ADR-0017 development slice). Standard library only.

Runs inside 3D Slicer's bundled Python, which does not share the backend environment.
It therefore imports nothing outside the standard library (no ``requests``, no
``retinaseg``) and exchanges image data as files (NRRD).

Error model:
* :class:`ApiError` - the server answered with an error (``status``, ``error``, ``detail``).
* :class:`TransportError` - no usable answer (connection refused, timeout, bad JSON).

Only idempotent requests are retried (GET, chunk PUT, upload create/complete, image
create, which the server de-duplicates). Inference and annotation creation are never
retried automatically, so a slow request can never run twice by accident.
"""

from __future__ import annotations

import hashlib
import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

API_PREFIX = "/api/v1"
FORMATS = {
    ".nrrd": "nrrd",
    ".nii": "nii",
    ".nii.gz": "nii.gz",
    ".mha": "mha",
    ".tif": "tif",
    ".tiff": "tiff",
    ".png": "png",
}
RETRYABLE_STATUS = {502, 503, 504}
Progress = Callable[[int, int], None]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow redirects: they would carry the Authorization header to another URL."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return None


class ApiError(Exception):
    """The server returned an error response."""

    def __init__(self, status: int, error: str, detail: Any, method: str = "", path: str = ""):
        self.status, self.error, self.detail = status, error, detail
        self.method, self.path = method, path
        super().__init__(f"{method} {path} -> HTTP {status} {error}: {detail}")

    @property
    def user_message(self) -> str:
        hints = {
            401: "The access token was rejected (wrong, expired or revoked). Create a new "
            "one in the web application under Settings > Access tokens.",
            400: "The request was rejected.",
            403: "Your role does not allow this action.",
            404: "Not found on the server (it may have been reset).",
            409: "Conflict with the current server state.",
            413: "The file is too large for the server limits.",
            422: "The server could not accept the data.",
            503: "The server is unavailable or has no model loaded.",
        }
        return f"{hints.get(self.status, 'Server error.')}\n\nDetails: {self.detail}"


class TransportError(Exception):
    """The server could not be reached or returned an unreadable response."""

    @property
    def user_message(self) -> str:
        return (
            "Could not reach the RLS server. Check that it is running and that the URL is "
            f"correct.\n\nDetails: {self}"
        )


def sha256_file(path: Path, progress: Progress | None = None) -> str:
    h = hashlib.sha256()
    total = path.stat().st_size
    done = 0
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    return "sha256:" + h.hexdigest()


def format_of(path: Path) -> str:
    name = path.name.lower()
    for suffix in sorted(FORMATS, key=len, reverse=True):
        if name.endswith(suffix):
            return FORMATS[suffix]
    raise ValueError(f"unsupported file type: {path.name} (supported: {', '.join(FORMATS)})")


class RlsClient:
    """Thin, synchronous client authenticated with a personal API token (ADR-0018).

    The token is created by the user in the web application and acts with that user's roles.
    The user identity is established by the server (``whoami``), never declared by the client.
    """

    def __init__(
        self,
        base_url: str,
        token: str,
        timeout: float = 30.0,
        retries: int = 3,
        backoff: float = 0.5,
        inference_timeout: float = 900.0,
        ca_file: str | None = None,
    ) -> None:
        parsed = urllib.parse.urlparse(base_url.strip())
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError(f"server URL must look like http://127.0.0.1:8765, got {base_url!r}")
        if parsed.scheme == "http" and parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError(
                "use https for a server on another computer: the access token must not be sent "
                "in clear text"
            )
        self.base_url = f"{parsed.scheme}://{parsed.netloc}"
        if not token.startswith("rls_"):
            raise ValueError("access tokens start with 'rls_' (create one in the web application)")
        self.token = token
        self.user: str | None = None  # filled in by whoami()
        self.timeout, self.retries, self.backoff = timeout, retries, backoff
        self.inference_timeout = inference_timeout
        # TLS: the system trust store, plus an organisation's CA file if given (a hospital's
        # internal CA). Certificate and host-name checks are always on; there is no option to
        # turn them off.
        context = ssl.create_default_context(cafile=ca_file or None)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.ca_file = ca_file or None
        # Never pick up system proxies for a local development server.
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPSHandler(context=context),
            _NoRedirect(),
        )

    # --- low level -------------------------------------------------------------------
    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
            "User-Agent": "RetinaLayerSeg-Slicer/0.1",
        }
        headers.update(extra or {})
        return headers

    def _send(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
        retry: bool = False,
    ) -> Any:
        """Send a request; returns the raw response object (caller closes it)."""
        url = self.base_url + API_PREFIX + path
        attempts = (self.retries + 1) if retry else 1
        last: BaseException | None = None
        for attempt in range(attempts):
            if attempt:
                time.sleep(self.backoff * (2 ** (attempt - 1)))
            request = urllib.request.Request(  # noqa: S310 - scheme checked in __init__
                url, data=body, method=method, headers=self._headers(headers)
            )
            try:
                return self._opener.open(request, timeout=timeout or self.timeout)
            except urllib.error.HTTPError as exc:
                err = _api_error(exc, method, path)
                if retry and exc.code in RETRYABLE_STATUS and attempt + 1 < attempts:
                    last = err
                    continue
                raise err from None
            except (urllib.error.URLError, ConnectionError, TimeoutError) as exc:
                last = exc
                if not retry:
                    break
        if isinstance(last, ApiError):
            raise last
        raise TransportError(f"{method} {url}: {_reason(last)}")

    def _json(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        retry: bool = False,
        timeout: float | None = None,
    ) -> Any:
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"} if body is not None else None
        with self._send(method, path, body, headers, timeout=timeout, retry=retry) as resp:
            raw = resp.read()
        try:
            return json.loads(raw.decode("utf-8")) if raw else None
        except ValueError as exc:
            raise TransportError(f"{method} {path}: response is not JSON") from exc

    # --- endpoints ---------------------------------------------------------------------
    def health(self) -> dict[str, Any]:
        return self._json("GET", "/health", retry=True)

    def whoami(self) -> dict[str, Any]:
        me = self._json("GET", "/auth/me", retry=True)
        self.user = me["user"]["username"]
        return me

    def model_info(self) -> dict[str, Any] | None:
        """The active model (None if no model is active)."""
        return self._json("GET", "/models/active", retry=True)

    def upload_file(
        self,
        path: Path,
        kind: str,
        progress: Progress | None = None,
        chunk_size: int | None = None,
    ) -> dict[str, Any]:
        """Chunked, resumable, hash-verified upload. Returns the completed upload record."""
        path = Path(path)
        fmt = format_of(path)
        size = path.stat().st_size
        digest = sha256_file(path)
        created = self._json(
            "POST",
            "/uploads",
            {"size": size, "sha256": digest, "kind": kind, "format": fmt},
            retry=True,
        )
        uid = created["upload_id"]
        step = min(int(chunk_size or created["chunk_size"]), int(created["max_chunk_size"]))
        offset = 0
        with path.open("rb") as handle:
            while offset < size:
                handle.seek(offset)
                data = handle.read(step)
                try:
                    with self._send(
                        "PUT",
                        f"/uploads/{uid}?offset={offset}",
                        data,
                        {"Content-Type": "application/octet-stream"},
                        retry=True,
                    ) as resp:
                        offset = int(json.loads(resp.read().decode("utf-8"))["received"])
                except (ApiError, TransportError) as exc:
                    # A lost response can leave the server ahead of us: ask and resume.
                    if isinstance(exc, ApiError) and exc.status != 409:
                        raise
                    status = self._json("GET", f"/uploads/{uid}", retry=True)
                    if status["status"] != "open" or int(status["received"]) == offset:
                        raise
                    offset = int(status["received"])
                if progress:
                    progress(offset, size)
        return self._json("POST", f"/uploads/{uid}/complete", retry=True)

    def create_image(self, upload_id: str) -> dict[str, Any]:
        return self._json("POST", "/images", {"upload_id": upload_id}, retry=True)

    def upload_image(self, path: Path, progress: Progress | None = None) -> dict[str, Any]:
        upload = self.upload_file(path, "image", progress)
        return self.create_image(upload["upload_id"])

    def get_image(self, image_id: str) -> dict[str, Any]:
        return self._json("GET", f"/images/{_q(image_id)}", retry=True)

    def predict(self, image_id: str, n_samples: int = 10, seed: int = 0) -> dict[str, Any]:
        """Run inference (synchronous on the dev backend; never retried automatically)."""
        return self._json(
            "POST",
            f"/images/{_q(image_id)}/predictions",
            {"n_samples": int(n_samples), "seed": int(seed)},
            timeout=self.inference_timeout,
        )

    def get_prediction(self, prediction_id: str) -> dict[str, Any]:
        return self._json("GET", f"/predictions/{_q(prediction_id)}", retry=True)

    def download(self, path: str, dest: Path, progress: Progress | None = None) -> Path:
        """Stream a file to ``dest`` and verify the server-declared SHA-256."""
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        h = hashlib.sha256()
        with self._send(
            "GET", path, headers={"Accept": "application/octet-stream"}, retry=True
        ) as resp:
            expected = resp.headers.get("X-RLS-Content-SHA256")
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            with tmp.open("wb") as out:
                while True:
                    chunk = resp.read(1 << 20)
                    if not chunk:
                        break
                    out.write(chunk)
                    h.update(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
        actual = "sha256:" + h.hexdigest()
        if expected and actual != expected:
            tmp.unlink()
            raise TransportError(f"download {path}: hash {actual} != declared {expected}")
        tmp.replace(dest)
        return dest

    def download_prediction_labels(self, prediction_id: str, dest: Path) -> Path:
        return self.download(f"/predictions/{_q(prediction_id)}/labels", dest)

    def download_uncertainty(self, prediction_id: str, dest: Path, kind: str = "entropy") -> Path:
        return self.download(f"/predictions/{_q(prediction_id)}/uncertainty?kind={_q(kind)}", dest)

    def create_annotation(
        self,
        image_id: str,
        labels_path: Path,
        parent_prediction_id: str | None = None,
        parent_annotation_id: str | None = None,
        note: str = "",
        progress: Progress | None = None,
    ) -> dict[str, Any]:
        """Upload an encoded label volume and create a new draft annotation version."""
        upload = self.upload_file(Path(labels_path), "annotation", progress)
        payload: dict[str, Any] = {"upload_id": upload["upload_id"], "note": note}
        if parent_prediction_id:
            payload["parent_prediction_id"] = parent_prediction_id
        if parent_annotation_id:
            payload["parent_annotation_id"] = parent_annotation_id
        return self._json("POST", f"/images/{_q(image_id)}/annotations", payload)

    def list_annotations(self, image_id: str) -> Any:
        return self._json("GET", f"/images/{_q(image_id)}/annotations", retry=True)

    def get_annotation(self, annotation_id: str) -> dict[str, Any]:
        return self._json("GET", f"/annotations/{_q(annotation_id)}", retry=True)

    def download_annotation_labels(self, annotation_id: str, dest: Path) -> Path:
        return self.download(f"/annotations/{_q(annotation_id)}/labels", dest)

    def submit_annotation(
        self, annotation_id: str, statement: str = "", acknowledge_warnings: bool = False
    ) -> dict[str, Any]:
        """Submit for review. Quality warnings must be acknowledged explicitly (ADR-0019)."""
        return self._json(
            "POST",
            f"/annotations/{_q(annotation_id)}/submit",
            {"statement": statement, "acknowledge_warnings": acknowledge_warnings},
        )

    def approve_annotation(self, annotation_id: str, statement: str) -> dict[str, Any]:
        return self._json(
            "POST", f"/annotations/{_q(annotation_id)}/approve", {"statement": statement}
        )

    def verify_audit(self) -> dict[str, Any]:
        return self._json("GET", "/audit/verify", retry=True)


def _q(value: str) -> str:
    return urllib.parse.quote(str(value), safe="")


def _reason(exc: BaseException | None) -> str:
    if isinstance(exc, urllib.error.URLError):
        return str(exc.reason)
    return str(exc) if exc else "unknown error"


def _api_error(exc: urllib.error.HTTPError, method: str, path: str) -> ApiError:
    try:
        body = json.loads(exc.read().decode("utf-8"))
        return ApiError(exc.code, str(body.get("error", "error")), body.get("detail"), method, path)
    except (ValueError, AttributeError, OSError):
        return ApiError(exc.code, "error", exc.reason, method, path)
