"""Background GPU utilisation sampler (nvidia-smi; no extra dependency)."""

from __future__ import annotations

import shutil
import subprocess
import threading
from types import TracebackType


class GpuMonitor:
    """Samples GPU utilisation (%) and memory used (MiB) every ``interval`` seconds."""

    def __init__(self, interval: float = 2.0, device_index: int = 0) -> None:
        self.interval = interval
        self.device_index = device_index
        self.exe = shutil.which("nvidia-smi")
        self._samples: list[tuple[float, float]] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def available(self) -> bool:
        return self.exe is not None

    def _sample(self) -> tuple[float, float] | None:
        if self.exe is None:
            return None
        proc = subprocess.run(  # noqa: S603 - fixed args, executable from shutil.which
            [
                self.exe,
                f"--id={self.device_index}",
                "--query-gpu=utilization.gpu,memory.used",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode != 0:
            return None
        util, mem = (float(v) for v in proc.stdout.strip().split(","))
        return util, mem

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            sample = self._sample()
            if sample is not None:
                with self._lock:
                    self._samples.append(sample)

    def __enter__(self) -> GpuMonitor:
        if self.available:
            self._thread = threading.Thread(target=self._run, daemon=True, name="gpu-monitor")
            self._thread.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=self.interval + 5)

    def pop_summary(self) -> dict[str, float]:
        """Summary of samples since the last call (empty if none were taken)."""
        with self._lock:
            samples, self._samples = self._samples, []
        if not samples:
            return {}
        utils = [u for u, _ in samples]
        mems = [m for _, m in samples]
        return {
            "gpu_util_mean_pct": sum(utils) / len(utils),
            "gpu_util_max_pct": max(utils),
            "gpu_mem_used_max_mib": max(mems),
            "gpu_samples": float(len(samples)),
        }
