"""Runtime environment capture for reproducibility records (NFR-REP-002, ADR-0010).

Privacy rule (NFR-PRV-002): the captured record must not contain user names, host
names, home-directory paths, environment variables, or other personal data. It only
records software versions, OS family/release, CPU architecture and GPU model.
"""

from __future__ import annotations

import importlib
import importlib.util
import platform
from collections.abc import Iterable
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as dist_version
from typing import Any

ENVIRONMENT_SCHEMA_VERSION = 1

DEFAULT_PACKAGES: tuple[str, ...] = (
    "retinaseg",
    "torch",
    "torchvision",
    "monai",
    "numpy",
    "pydantic",
    "mlflow",
)


def package_versions(names: Iterable[str] = DEFAULT_PACKAGES) -> dict[str, str | None]:
    """Return installed distribution versions; ``None`` for packages not installed."""
    versions: dict[str, str | None] = {}
    for name in names:
        try:
            versions[name] = dist_version(name)
        except PackageNotFoundError:
            versions[name] = None
    return versions


def accelerator_info() -> dict[str, Any]:
    """Describe CUDA availability via PyTorch, without requiring PyTorch to be installed."""
    if importlib.util.find_spec("torch") is None:
        return {"torch_installed": False, "cuda_available": False}

    torch: Any = importlib.import_module("torch")
    cuda_available = bool(torch.cuda.is_available())
    info: dict[str, Any] = {
        "torch_installed": True,
        "cuda_available": cuda_available,
        "cuda_runtime": torch.version.cuda,
        "cudnn": torch.backends.cudnn.version() if cuda_available else None,
        "devices": [],
    }
    if cuda_available:
        for index in range(torch.cuda.device_count()):
            props = torch.cuda.get_device_properties(index)
            info["devices"].append(
                {
                    "index": index,
                    "name": str(props.name),
                    "total_memory_mib": int(props.total_memory) // (1024 * 1024),
                    "compute_capability": f"{props.major}.{props.minor}",
                }
            )
    return info


def capture_environment(packages: Iterable[str] = DEFAULT_PACKAGES) -> dict[str, Any]:
    """Capture a JSON-serialisable, PII-free description of the runtime environment."""
    return {
        "schema_version": ENVIRONMENT_SCHEMA_VERSION,
        "python": {
            "version": platform.python_version(),
            "implementation": platform.python_implementation(),
        },
        "os": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
        },
        "packages": package_versions(packages),
        "accelerator": accelerator_info(),
    }
