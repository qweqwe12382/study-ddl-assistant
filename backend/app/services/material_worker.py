"""Run untrusted document processing in short-lived, bounded workers in production."""

import json
import os
from pathlib import Path
import subprocess
import sys
from threading import BoundedSemaphore


_slots = BoundedSemaphore(1)
_backend = Path(__file__).resolve().parents[2]


class WorkerError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def run_worker(operation: str, file_type: str, content: bytes):
    if not _slots.acquire(blocking=False):
        raise WorkerError("PROCESSOR_BUSY", "资料处理器正在使用中，请稍后重试")
    try:
        executable = sys.executable
        env = {**os.environ, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "MALLOC_ARENA_MAX": "2"}
        if sys.platform == "win32":
            # Terminate the interpreter itself on timeout, not the venv launcher.
            executable = sys._base_executable
            env["__PYVENV_LAUNCHER__"] = sys.executable
        process = subprocess.run(
            [executable, "-m", "app.services.material_worker", operation, file_type],
            cwd=_backend, input=content, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=90, check=False,
            env=env,
        )
        if process.returncode:
            raise WorkerError("PROCESSING_LIMIT", "资料处理未能在资源限制内完成，请拆分文件或手动录入")
        result = json.loads(process.stdout)
        if "error" in result:
            raise WorkerError(*result["error"])
        return result["value"]
    except subprocess.TimeoutExpired as exc:
        raise WorkerError("PROCESSING_TIMEOUT", "资料处理超时，请拆分文件或手动录入") from exc
    except (OSError, ValueError, KeyError) as exc:
        raise WorkerError("PROCESSING_FAILED", "资料处理器暂不可用，请稍后重试") from exc
    finally:
        _slots.release()


def _process(operation, file_type, content):
    if operation == "rules":
        from datetime import datetime
        from app.models.material import Material
        from app.services.extraction import _compute_result
        from app.services.llm_provider import RuleBasedProvider

        data = json.loads(content)
        if data["source_time"]:
            data["source_time"] = datetime.fromisoformat(data["source_time"])
        material = Material(**data)
        return _compute_result(material, RuleBasedProvider()).model_dump(mode="json")

    from app.services.file_parser import _validate_signature, _extract_text

    if operation == "validate":
        return _validate_signature(file_type, content)
    if operation == "parse":
        from app.config import MAX_TEXT_CHARS
        from app.services.file_parser import FileProcessingError

        text = _extract_text(file_type, content)
        if len(text) > MAX_TEXT_CHARS:
            raise FileProcessingError("TEXT_TOO_LONG", "资料正文过长，请拆分文件")
        return text
    raise ValueError("Unknown operation")


def _limit_windows_memory(memory):
    import ctypes as ct
    from ctypes import wintypes as win

    class BasicLimits(ct.Structure):
        _fields_ = [("process_time", ct.c_int64), ("job_time", ct.c_int64), ("flags", win.DWORD),
                    ("min_ws", ct.c_size_t), ("max_ws", ct.c_size_t), ("active", win.DWORD),
                    ("affinity", ct.c_size_t), ("priority", win.DWORD), ("scheduling", win.DWORD)]

    class ExtendedLimits(ct.Structure):
        _fields_ = [("basic", BasicLimits), ("io_counters", ct.c_uint64 * 6),
                    ("process_memory", ct.c_size_t), ("job_memory", ct.c_size_t),
                    ("peak_process", ct.c_size_t), ("peak_job", ct.c_size_t)]

    kernel = ct.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = win.HANDLE
    kernel.SetInformationJobObject.argtypes = [win.HANDLE, ct.c_int, ct.c_void_p, win.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [win.HANDLE, win.HANDLE]
    kernel.GetCurrentProcess.restype = win.HANDLE
    job = kernel.CreateJobObjectW(None, None)
    limits = ExtendedLimits()
    limits.basic.flags = 0x100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
    limits.process_memory = memory
    if (not job or not kernel.SetInformationJobObject(job, 9, ct.byref(limits), ct.sizeof(limits))
            or not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess())):
        raise ct.WinError(ct.get_last_error())
    # The short-lived worker owns the handle until exit.


def _main():
    # Keep third-party OCR diagnostics out of the reply channel.
    with os.fdopen(os.dup(sys.stdout.fileno()), "wb") as reply:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        memory = 1536 * 1024 * 1024
        if sys.platform == "win32":
            _limit_windows_memory(memory)
        elif sys.platform.startswith("linux"):
            import resource
            _, hard = resource.getrlimit(resource.RLIMIT_AS)
            if hard != resource.RLIM_INFINITY:
                memory = min(memory, hard)
            resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
            os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:2])
        try:
            value = _process(*sys.argv[1:], sys.stdin.buffer.read())
            payload = json.dumps({"value": value}, ensure_ascii=False).encode()
            if len(payload) > 8 * 1024 * 1024:
                raise WorkerError("PROCESSING_LIMIT", "资料处理结果过大，请拆分文件")
        except Exception as exc:
            if not hasattr(exc, "code") or not hasattr(exc, "message"):
                raise
            payload = json.dumps({"error": [exc.code, exc.message]}).encode()
        reply.write(payload)


if __name__ == "__main__":
    _main()
