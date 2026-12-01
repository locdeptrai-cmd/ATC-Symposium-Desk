"""Chọn một device/compute cho Whisper. Chạy: python test_whisper_runtime.py"""
from __future__ import annotations

import os
import sys


def _pairs(plans):
    return [(device, compute) for device, compute, _threads in plans]


def main() -> int:
    import app_paths
    import media_transcribe as mt

    failures: list[str] = []
    saved = {
        "ATC_WHISPER_DEVICE": os.environ.get("ATC_WHISPER_DEVICE"),
        "ATC_WHISPER_COMPUTE": os.environ.get("ATC_WHISPER_COMPUTE"),
    }
    original_frozen = app_paths.frozen

    def check(name: str, got, expected) -> None:
        if got != expected:
            failures.append("%s: got %r expected %r" % (name, got, expected))
            print("FAIL", name, got)
            return
        print("OK", name)

    try:
        os.environ.pop("ATC_WHISPER_DEVICE", None)
        os.environ.pop("ATC_WHISPER_COMPUTE", None)
        app_paths.frozen = lambda: False
        check("source+cuda", mt.resolve_whisper_runtime(1), ("cuda", "int8_float16"))
        check("source+0cuda", mt.resolve_whisper_runtime(0), ("cpu", "int8"))

        app_paths.frozen = lambda: True
        check("frozen+cuda", mt.resolve_whisper_runtime(1), ("cpu", "int8"))

        app_paths.frozen = lambda: False
        os.environ["ATC_WHISPER_DEVICE"] = "cpu"
        check("explicit-cpu", mt.resolve_whisper_runtime(1), ("cpu", "int8"))
        os.environ.pop("ATC_WHISPER_DEVICE", None)

        os.environ["ATC_WHISPER_COMPUTE"] = "float16"
        check("compute-only-cuda", mt.resolve_whisper_runtime(1), ("cuda", "float16"))
        check("compute-only-cpu", mt.resolve_whisper_runtime(0), ("cpu", "float16"))
        os.environ.pop("ATC_WHISPER_COMPUTE", None)

        app_paths.frozen = lambda: True
        os.environ["ATC_WHISPER_DEVICE"] = "cuda"
        os.environ["ATC_WHISPER_COMPUTE"] = "float16"
        check("frozen-explicit", mt.resolve_whisper_runtime(0), ("cuda", "float16"))

        check(
            "plans-cuda",
            _pairs(mt._load_plans("cuda", "int8_float16")),
            [("cuda", "int8_float16"), ("cuda", "float16"), ("cpu", "int8")],
        )
        check("plans-cpu", _pairs(mt._load_plans("cpu", "int8")), [("cpu", "int8")])
        check(
            "plans-cuda-float16",
            _pairs(mt._load_plans("cuda", "float16")),
            [("cuda", "float16"), ("cpu", "int8")],
        )

        app_paths.frozen = lambda: True
        before = os.environ.get("PATH") or ""
        mt._prepare_windows_cuda_dlls()
        check("frozen-skips-dll-path", os.environ.get("PATH") or "", before)

        app_paths.frozen = lambda: False
        mt._prepare_windows_cuda_dlls()
        mt._prepare_windows_cuda_dlls()
        torch_lib = (
            __import__("pathlib").Path(sys.executable).resolve().parent.parent
            / "Lib"
            / "site-packages"
            / "torch"
            / "lib"
        )
        if (torch_lib / "cublas64_12.dll").is_file():
            parts = [part.lower() for part in (os.environ.get("PATH") or "").split(os.pathsep)]
            check("torch-cublas-on-path", parts.count(str(torch_lib).lower()), 1)
        else:
            print("OK torch-cublas-absent")
    finally:
        app_paths.frozen = original_frozen
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    if failures:
        print("FAILED", len(failures))
        for item in failures:
            print(item)
        return 1
    print("ALL OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
