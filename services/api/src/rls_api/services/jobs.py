"""GPU job worker (``rls-api worker``): runs validated retinaseg CLI jobs one at a time.

Jobs are claimed with ``FOR UPDATE SKIP LOCKED``. The worker waits while another process uses
the GPU, streams the subprocess output to a log file, parses progress, and honours
cancellation. Arguments are built from validated parameters, never from user strings passed
through a shell.
"""

from __future__ import annotations

import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from sqlalchemy import select, text

from rls_api.db import Database, audit
from rls_api.db.models import Job, Model, SystemSetting, utcnow
from rls_api.settings import Settings

EPOCH = re.compile(r"epoch\s+(\d+)/(\d+)")
REPORT = re.compile(r"(?:comparison )?report:\s*(\S.*\.md)")
CANDIDATE = re.compile(r"candidate manifest:\s*(\S.*\.json)")
GATE_REPORT = re.compile(r"gate report:\s*(\S.*\.json)")
NO_CANDIDATE = re.compile(r"no candidate:\s*(\S+)")
GATE_POLICY = Path("configs") / "governance" / "gate_policy.yaml"
CLI = [sys.executable, "-c", "from retinaseg.cli import app; app()"]
WORKER_ACTOR = (None, "job-worker")
HEARTBEAT_KEY = "worker.heartbeat"
# Absolute path of the NVIDIA driver tool (None without an NVIDIA driver).
NVIDIA_SMI = shutil.which("nvidia-smi") or ""


SECRET_ENV_PREFIXES = ("RLS_",)
SECRET_ENV_NAMES = {"PGPASSWORD", "DATABASE_URL"}


def _secret_env(name: str) -> bool:
    """Job subprocesses (training, evaluation) need no platform secrets or database access."""
    upper = name.upper()
    return upper in SECRET_ENV_NAMES or upper.startswith(SECRET_ENV_PREFIXES)


def build_argv(
    job_kind: str,
    params: dict[str, Any],
    settings: Settings,
    model_manifest: str | None,
    extra: dict[str, str] | None = None,
) -> list[str]:
    root = settings.repo_root
    extra = extra or {}
    if job_kind == "learn":
        return [
            *CLI,
            "learn",
            "run",
            extra["bundle"],
            "--champion",
            str(root / extra["champion_manifest"]),
            "--method",
            str(params["method"]),
            "--seed",
            str(int(params.get("seed", 0))),
            "--out-dir",
            str(settings.checkpoints_dir / "candidates"),
        ]
    if job_kind == "gates":
        return [
            *CLI,
            "learn",
            "gates",
            str(root / extra["candidate_manifest"]),
            "--champion",
            str(root / extra["champion_manifest"]),
            "--policy",
            str(root / GATE_POLICY),
            "--gate-runs",
            extra["gate_runs"],
        ]
    if job_kind == "train":
        return [*CLI, "train", str(root / "configs" / params["config"])]
    if job_kind == "compare":
        argv = [*CLI, "compare", *[str(root / "configs" / c) for c in params["configs"]]]
        for seed in params["seeds"]:
            argv += ["--seed", str(int(seed))]
        return argv
    if job_kind == "uncertainty":
        if model_manifest is None:
            raise ValueError("model not found")
        return [
            *CLI,
            "uncertainty",
            str(root / model_manifest),
            "--samples",
            str(int(params["samples"])),
            "--seed",
            str(int(params.get("seed", 0))),
        ]
    raise ValueError(f"unknown job kind {job_kind}")


def gpu_compute_processes() -> list[dict[str, str]] | None:
    """Processes using the GPU (None if nvidia-smi is unavailable)."""
    if not NVIDIA_SMI:
        return None
    try:
        out = subprocess.run(  # noqa: S603 - fixed argv, absolute tool path
            [
                NVIDIA_SMI,
                "--query-compute-apps=pid,process_name,used_memory",
                "--format=csv,noheader",
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    rows = []
    for line in out.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 3:
            rows.append({"pid": parts[0], "name": Path(parts[1]).name, "memory": parts[2]})
    return rows


def gpu_status() -> dict[str, Any]:
    if not NVIDIA_SMI:
        return {"available": False}
    try:
        out = (
            subprocess.run(  # noqa: S603 - fixed argv, absolute tool path
                [
                    NVIDIA_SMI,
                    "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=True,
            )
            .stdout.strip()
            .splitlines()[0]
        )
        name, util, used, total, temp = (p.strip() for p in out.split(","))
        return {
            "available": True,
            "name": name,
            "utilization_pct": float(util),
            "memory_used_mib": float(used),
            "memory_total_mib": float(total),
            "temperature_c": float(temp),
            "processes": gpu_compute_processes() or [],
        }
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return {"available": False}


def _pid_alive(pid: int) -> bool:
    if sys.platform == "win32":  # os.kill(pid, 0) would TERMINATE the process on Windows
        import ctypes

        kernel32 = getattr(ctypes, "windll").kernel32  # noqa: B009 - Windows-only attribute
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel32.CloseHandle(handle)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _worker_alive(name: str | None) -> bool:
    """Is the worker that claimed a job still running (same host only)?"""
    parts = (name or "").split(":")
    if len(parts) < 2 or not parts[1].isdigit():
        return False
    pid = int(parts[1])
    if pid == os.getpid():  # our pid but another nonce: a previous incarnation
        return False
    return _pid_alive(pid)


class Worker:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        wait_for_idle_gpu: bool = True,
        poll_seconds: float = 3.0,
    ) -> None:
        self.settings, self.db = settings, db
        self.wait_for_idle_gpu, self.poll = wait_for_idle_gpu, poll_seconds
        # host:pid:nonce - the nonce tells a restarted container (same host name, same pid)
        # from the incarnation that left a job behind
        self.name = f"{socket.gethostname()}:{os.getpid()}:{secrets.token_hex(3)}"
        self.settings.jobs_dir.mkdir(parents=True, exist_ok=True)

    def heartbeat(self, state: str, job_id: str | None = None) -> None:
        with self.db.session() as s:
            row = s.get(SystemSetting, HEARTBEAT_KEY)
            value = {
                "v": {
                    "worker": self.name,
                    "state": state,
                    "job_id": job_id,
                    "ts": utcnow().isoformat(),
                }
            }
            if row is None:
                s.add(SystemSetting(key=HEARTBEAT_KEY, value=value))
            else:
                row.value, row.updated_at = value, utcnow()

    def _note_waiting(self, message: str) -> None:
        with self.db.session() as s:
            s.execute(text("UPDATE jobs SET message = :m WHERE status = 'queued'"), {"m": message})

    def claim(self) -> Job | None:
        with self.db.session() as s:
            job = s.execute(
                select(Job)
                .where(Job.status == "queued")
                .order_by(Job.created_at)
                .with_for_update(skip_locked=True)
                .limit(1)
            ).scalar_one_or_none()
            if job is None:
                return None
            job.status, job.started_at, job.worker, job.message = (
                "running",
                utcnow(),
                self.name,
                "starting",
            )
            job.log_path = str(self.settings.jobs_dir / f"{job.id}.log")
            audit.record(s, WORKER_ACTOR, "job.started", "job", job.id, {"kind": job.kind})
            return job

    def reap_orphans(self) -> int:
        """Jobs left 'running' by a worker of this host that is gone (crash, restart)."""
        host = socket.gethostname() + ":"
        with self.db.session() as s:
            rows = (
                s.execute(select(Job).where(Job.status == "running", Job.worker.like(host + "%")))
                .scalars()
                .all()
            )
            orphans = [j.id for j in rows if j.worker != self.name and not _worker_alive(j.worker)]
        for job_id in orphans:
            shutil.rmtree(self.settings.data_dir / "learning" / job_id, ignore_errors=True)
            self._finish(job_id, "failed", None, "worker stopped while the job was running", {})
        return len(orphans)

    def run_forever(self, once: bool = False) -> None:
        self.reap_orphans()
        while True:
            busy = gpu_compute_processes() if self.wait_for_idle_gpu else []
            if busy:
                names = ", ".join(f"{p['name']} (pid {p['pid']})" for p in busy[:3])
                self._note_waiting(f"waiting for the GPU: in use by {names}")
                self.heartbeat("waiting_for_gpu")
            else:
                job = self.claim()
                if job is not None:
                    self.heartbeat("running", job.id)
                    self.execute(job)
                    continue
                self.heartbeat("idle")
            if once:
                return
            time.sleep(self.poll)

    def _prepare(self, job: Job) -> dict[str, str]:
        """Inputs of learning and gate jobs (ADR-0020), resolved from the database."""
        from rls_api.services import model_lifecycle as lifecycle
        from rls_api.services.store import BlobStore

        extra: dict[str, str] = {}
        with self.db.session() as s:
            champion = s.get(Model, job.params.get("champion_id"))
            if champion is None:
                raise ValueError("champion model not found")
            extra["champion_manifest"] = champion.manifest_path
            if job.kind == "learn":
                bundle = self.settings.data_dir / "learning" / job.id / "bundle"
                meta = lifecycle.export_bundle(
                    s,
                    BlobStore(self.settings.data_dir / "blobs", self.settings.keyring()),
                    list(job.params["entry_ids"]),
                    bundle,
                    str(job.params["snapshot_id"]),
                )
                if not meta["entries"]:
                    shutil.rmtree(bundle.parent, ignore_errors=True)
                    raise ValueError(
                        f"no exportable queue entries in the snapshot (skipped: {meta['skipped']})"
                    )
                extra["bundle"] = str(bundle)
            else:
                candidate = s.get(Model, job.params.get("model_id"))
                if candidate is None:
                    raise ValueError("candidate model not found")
                extra["candidate_manifest"] = candidate.manifest_path
                extra["gate_runs"] = str(lifecycle.gate_set_uses(s) + 1)
        return extra

    def execute(self, job: Job) -> None:
        with self.db.session() as s:
            manifest = None
            if job.kind == "uncertainty":
                model = s.get(Model, job.params.get("model_id"))
                manifest = model.manifest_path if model else None
        log_path = Path(job.log_path or self.settings.jobs_dir / f"{job.id}.log")
        try:
            extra = self._prepare(job) if job.kind in ("learn", "gates") else None
            argv = build_argv(job.kind, job.params, self.settings, manifest, extra)
        except Exception as exc:  # any preparation failure fails the job cleanly
            shutil.rmtree(self.settings.data_dir / "learning" / job.id, ignore_errors=True)
            self._finish(job.id, "failed", None, f"could not prepare the job: {exc}", {})
            return
        env = {
            **{k: v for k, v in os.environ.items() if not _secret_env(k)},
            "RETINASEG_JOB_ID": job.id,  # lands in checkpoint lineage (two-person rule)
            "PYTHONUNBUFFERED": "1",
            "MLFLOW_DISABLE_AGENT_HINT": "1",
            "PYTHONWARNINGS": "ignore",
        }
        with log_path.open("w", encoding="utf-8", errors="replace") as log:
            log.write(
                f"# job {job.id} ({job.kind}) started {utcnow().isoformat()} on {self.name}\n"
            )
            log.flush()
            proc = subprocess.Popen(  # noqa: S603 - argv built from validated parameters, no shell
                argv,
                cwd=self.settings.repo_root,
                stdout=log,
                stderr=subprocess.STDOUT,
                env=env,
            )
            status, progress, offset = None, 0.0, 0
            runs_total = len(job.params.get("configs", [None])) * len(
                job.params.get("seeds", [None])
            )
            runs_done, last_epoch = 0, 0
            report: str | None = None
            while status is None:
                time.sleep(self.poll)
                with log_path.open("r", encoding="utf-8", errors="replace") as reader:
                    reader.seek(offset)
                    chunk = reader.read()
                    offset = reader.tell()
                for match in EPOCH.finditer(chunk):
                    epoch, total = int(match.group(1)), int(match.group(2))
                    if epoch < last_epoch:
                        runs_done += 1
                    last_epoch = epoch
                    progress = min((runs_done + epoch / max(total, 1)) / max(runs_total, 1), 0.999)
                if (m := REPORT.search(chunk)) is not None:
                    report = m.group(1).strip()
                cancel = False
                with self.db.session() as s:
                    row = s.get(Job, job.id)
                    if row is not None:
                        row.progress = progress
                        row.message = f"epoch {last_epoch}" + (
                            f" (run {runs_done + 1}/{runs_total})" if runs_total > 1 else ""
                        )
                        cancel = row.cancel_requested
                self.heartbeat("running", job.id)
                if cancel and proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=60)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    status = "cancelled"
                elif proc.poll() is not None:
                    status = "succeeded" if proc.returncode == 0 else "failed"
            with log_path.open("r", encoding="utf-8", errors="replace") as reader:
                reader.seek(offset)
                tail = reader.read()
            if (m := REPORT.search(tail)) is not None:
                report = m.group(1).strip()
        result: dict[str, Any] = {"report": report} if report else {}
        message = {
            "succeeded": "finished",
            "failed": f"exit code {proc.returncode}",
            "cancelled": "cancelled by user",
        }[status]
        if job.kind in ("learn", "gates"):
            full = log_path.read_text(encoding="utf-8", errors="replace")
            if (found := NO_CANDIDATE.search(full)) is not None:
                message = f"no candidate: {found.group(1)} (see the log)"
            if status == "succeeded":
                try:
                    result |= self.register_outputs(job, full)
                except (ValueError, OSError, KeyError, TypeError) as exc:
                    status, message = "failed", f"could not register the output: {exc}"
            if job.kind == "learn":
                # The export bundle holds plaintext copies of personal data: remove it as soon
                # as the job ends (the engine keeps its own verified correction set).
                shutil.rmtree(self.settings.data_dir / "learning" / job.id, ignore_errors=True)
        self._finish(
            job.id, status, proc.returncode, message, result, 1.0 if status == "succeeded" else None
        )

    def register_outputs(self, job: Job, log_text: str) -> dict[str, Any]:
        """Register a learning job's candidate, or store a gate job's report. Never activates."""
        import json

        from rls_api.db.models import GateReport
        from rls_api.services import model_lifecycle as lifecycle

        actor = WORKER_ACTOR
        with self.db.session() as s:
            if job.kind == "learn":
                found = CANDIDATE.search(log_text)
                if found is None:
                    raise ValueError("the learning run printed no candidate manifest")
                try:
                    model = lifecycle.register_checkpoint(
                        s,
                        repo_root=self.settings.repo_root,
                        manifest_path=Path(found.group(1).strip()),
                        registered_by=job.created_by,
                        actor=actor,
                        notes=f"candidate from learning job {job.id} ({job.params['method']})",
                        status="candidate",
                        parent_model_id=job.params["champion_id"],
                        lineage={
                            "job_id": job.id,
                            "snapshot_id": job.params["snapshot_id"],
                            "queue_entries_requested": job.params["entry_ids"],
                        },
                    )
                except lifecycle.LifecycleError as exc:
                    raise ValueError(str(exc)) from exc
                audit.record(
                    s,
                    actor,
                    "model.candidate_registered",
                    "model",
                    model.id,
                    {"job_id": job.id, "parent_model_id": job.params["champion_id"]},
                )
                return {"candidate_model_id": model.id, "candidate_version": model.version}
            found = GATE_REPORT.search(log_text)
            if found is None:
                raise ValueError("the gate run printed no report")
            path = Path(found.group(1).strip())
            report = json.loads(path.read_text(encoding="utf-8"))
            challenger = s.get(Model, job.params["model_id"])
            if challenger is None:
                raise ValueError("candidate model not found")
            rel = path.resolve().relative_to(self.settings.repo_root.resolve()).as_posix()
            g = GateReport(
                model_id=challenger.id,
                champion_id=job.params["champion_id"],
                job_id=job.id,
                passed=bool(report["passed"]),
                policy_version=report["policy"]["version"],
                policy_status=report["policy"]["status"],
                policy_hash=report["policy"]["hash"],
                gate_set_uses=int(report["gate_set_uses"]),
                report_path=rel,
                report=report,
            )
            s.add(g)
            s.flush()
            current = lifecycle.champion(s)
            if challenger.status in lifecycle.CANDIDATE_STATES:
                valid = g.passed and current is not None and current.id == g.champion_id
                lifecycle.record(
                    s,
                    challenger,
                    "gates_passed" if g.passed else "gates_failed",
                    "validated" if valid else "gates_failed",
                    actor,
                    "",
                    {"gate_report_id": g.id, "champion_id": g.champion_id},
                )
            audit.record(
                s,
                actor,
                "gates.completed",
                "model",
                challenger.id,
                {"gate_report_id": g.id, "passed": g.passed, "policy": g.policy_version},
            )
            return {"gate_report_id": g.id, "gates_passed": g.passed}

    def _finish(
        self,
        job_id: str,
        status: str,
        exit_code: int | None,
        message: str,
        result: dict[str, Any],
        progress: float | None = None,
    ) -> None:
        with self.db.session() as s:
            row = s.get(Job, job_id)
            if row is None:
                return
            row.status, row.exit_code, row.message, row.result = status, exit_code, message, result
            row.finished_at = utcnow()
            if progress is not None:
                row.progress = progress
            audit.record(
                s, WORKER_ACTOR, f"job.{status}", "job", job_id, {"exit_code": exit_code, **result}
            )
