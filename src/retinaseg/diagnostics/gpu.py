"""GPU verification: real tensor computation on the CUDA device, compared to CPU.

Every numerical check compares the GPU result against a float64 CPU reference, so a
"pass" means the GPU produced correct numbers, not merely that it did not crash.
Throughput figures are informational measurements of this machine only.
"""

from __future__ import annotations

import time
from typing import Any

from retinaseg.diagnostics.results import CheckResult
from retinaseg.diagnostics.system import (
    arch_compatibility,
    cuda_runtime_supported_by_driver,
    nvidia_driver_info,
)


def _torch() -> Any:
    import torch

    return torch


def check_cuda_build() -> CheckResult:
    torch = _torch()
    cuda = torch.version.cuda
    return CheckResult(
        name="torch_cuda_build",
        passed=cuda is not None,
        detail=f"torch {torch.__version__}, CUDA runtime {cuda}"
        if cuda
        else f"torch {torch.__version__} is a CPU-only build",
        data={"torch": torch.__version__, "cuda_runtime": cuda},
    )


def check_cuda_available() -> CheckResult:
    torch = _torch()
    available = bool(torch.cuda.is_available())
    data: dict[str, Any] = {"cuda_available": available}
    if available:
        props = torch.cuda.get_device_properties(0)
        data |= {
            "device_count": torch.cuda.device_count(),
            "device0": props.name,
            "compute_capability": f"{props.major}.{props.minor}",
            "total_memory_mib": int(props.total_memory) // 2**20,
            "cudnn": torch.backends.cudnn.version(),
        }
    return CheckResult(
        name="torch_cuda_is_available",
        passed=available,
        detail="torch.cuda.is_available() == True" if available else "CUDA not available",
        data=data,
    )


def check_driver_compatibility() -> CheckResult:
    torch = _torch()
    driver = nvidia_driver_info()
    runtime = torch.version.cuda
    if not driver.get("available") or not runtime or not driver.get("driver_max_cuda"):
        return CheckResult(
            "driver_cuda_compatibility", False, "driver or CUDA runtime not detected", driver
        )
    ok = cuda_runtime_supported_by_driver(runtime, driver["driver_max_cuda"])
    return CheckResult(
        name="driver_cuda_compatibility",
        passed=ok,
        detail=f"torch CUDA runtime {runtime} vs driver max CUDA {driver['driver_max_cuda']}",
        data={"runtime": runtime, **driver},
    )


def check_arch_compatibility() -> CheckResult:
    torch = _torch()
    if not torch.cuda.is_available():
        return CheckResult("gpu_arch_compatibility", False, "CUDA not available")
    props = torch.cuda.get_device_properties(0)
    cc = f"{props.major}.{props.minor}"
    arch_list = list(torch.cuda.get_arch_list())
    ok, mode = arch_compatibility(cc, arch_list)
    return CheckResult(
        "gpu_arch_compatibility",
        ok,
        f"compute capability {cc}: {mode}",
        {"compute_capability": cc, "arch_list": arch_list, "mode": mode},
    )


def check_matmul_correctness(size: int = 1024, seed: int = 0) -> CheckResult:
    torch = _torch()
    if not torch.cuda.is_available():
        return CheckResult("gpu_matmul_fp32", False, "CUDA not available")
    previous_tf32 = torch.backends.cuda.matmul.allow_tf32
    torch.backends.cuda.matmul.allow_tf32 = False  # compare true FP32, not TF32
    try:
        gen = torch.Generator().manual_seed(seed)
        a = torch.randn(size, size, generator=gen, dtype=torch.float32)
        b = torch.randn(size, size, generator=gen, dtype=torch.float32)
        reference = (a.double() @ b.double()).float()
        gpu = (a.cuda() @ b.cuda()).cpu()
        max_err = float((gpu - reference).abs().max())
        ok = bool(torch.allclose(gpu, reference, rtol=1e-4, atol=1e-3))
    finally:
        torch.backends.cuda.matmul.allow_tf32 = previous_tf32
    return CheckResult(
        "gpu_matmul_fp32",
        ok,
        f"{size}x{size} FP32 matmul vs float64 CPU reference, max abs error {max_err:.2e}",
        {"size": size, "max_abs_error": max_err},
    )


def check_cudnn_conv(seed: int = 0) -> CheckResult:
    torch = _torch()
    if not torch.cuda.is_available():
        return CheckResult("gpu_cudnn_conv2d", False, "CUDA not available")
    previous = (torch.backends.cudnn.allow_tf32, torch.backends.cudnn.deterministic)
    torch.backends.cudnn.allow_tf32 = False
    torch.backends.cudnn.deterministic = True
    try:
        gen = torch.Generator().manual_seed(seed)
        x = torch.randn(4, 8, 128, 128, generator=gen)
        w = torch.randn(16, 8, 3, 3, generator=gen)
        reference = torch.nn.functional.conv2d(x.double(), w.double(), padding=1).float()
        gpu = torch.nn.functional.conv2d(x.cuda(), w.cuda(), padding=1).cpu()
        max_err = float((gpu - reference).abs().max())
        ok = bool(torch.allclose(gpu, reference, rtol=1e-4, atol=1e-3))
    finally:
        torch.backends.cudnn.allow_tf32, torch.backends.cudnn.deterministic = previous
    return CheckResult(
        "gpu_cudnn_conv2d",
        ok,
        f"cuDNN conv2d vs float64 CPU reference, max abs error {max_err:.2e}",
        {"max_abs_error": max_err, "cudnn": torch.backends.cudnn.version()},
    )


def check_amp_fp16(seed: int = 0) -> CheckResult:
    torch = _torch()
    if not torch.cuda.is_available():
        return CheckResult("gpu_amp_fp16", False, "CUDA not available")
    gen = torch.Generator().manual_seed(seed)
    a = torch.randn(512, 512, generator=gen)
    b = torch.randn(512, 512, generator=gen)
    reference = a.double() @ b.double()
    with torch.autocast(device_type="cuda", dtype=torch.float16):
        out = a.cuda() @ b.cuda()
    out_cpu = out.float().cpu().double()
    rel_err = float((out_cpu - reference).norm() / reference.norm())
    ok = out.dtype == torch.float16 and bool(torch.isfinite(out).all()) and rel_err < 1e-2
    return CheckResult(
        "gpu_amp_fp16",
        ok,
        f"autocast FP16 matmul dtype={out.dtype}, relative error {rel_err:.2e} (limit 1e-2)",
        {"relative_error": rel_err},
    )


def check_memory_roundtrip(mib: int = 1024) -> CheckResult:
    torch = _torch()
    if not torch.cuda.is_available():
        return CheckResult("gpu_memory_roundtrip", False, "CUDA not available")
    n = mib * 2**20 // 4
    pattern = torch.arange(n, dtype=torch.int32)
    on_gpu = pattern.cuda()
    peak = torch.cuda.max_memory_allocated() // 2**20
    back = on_gpu.cpu()
    ok = bool(torch.equal(back, pattern))
    del on_gpu
    torch.cuda.empty_cache()
    return CheckResult(
        "gpu_memory_roundtrip",
        ok,
        f"{mib} MiB host->device->host copy is bit-exact",
        {"mib": mib, "peak_allocated_mib": int(peak)},
    )


def measure_matmul_throughput(size: int = 4096, repeats: int = 10) -> dict[str, Any]:
    """Informational FP16/FP32 matmul throughput on this machine (not a check)."""
    torch = _torch()
    if not torch.cuda.is_available():
        return {}
    results: dict[str, Any] = {"size": size, "repeats": repeats}
    for label, dtype in (("fp32", torch.float32), ("fp16", torch.float16)):
        a = torch.randn(size, size, device="cuda", dtype=dtype)
        b = torch.randn(size, size, device="cuda", dtype=dtype)
        for _ in range(2):
            a @ b  # warm-up
        torch.cuda.synchronize()
        start = time.perf_counter()
        for _ in range(repeats):
            a @ b
        torch.cuda.synchronize()
        elapsed = time.perf_counter() - start
        results[f"{label}_tflops"] = round(2 * size**3 * repeats / elapsed / 1e12, 2)
    results["note"] = "Informational; laptop GPU clocks vary with power/thermal state."
    return results


def run_gpu_checks() -> list[CheckResult]:
    """Run all GPU acceptance checks in dependency order."""
    results = [check_cuda_build(), check_cuda_available()]
    if not results[-1].passed:
        return results
    results += [
        check_driver_compatibility(),
        check_arch_compatibility(),
        check_matmul_correctness(),
        check_cudnn_conv(),
        check_amp_fp16(),
        check_memory_roundtrip(),
    ]
    return results
