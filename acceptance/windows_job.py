"""Run one trusted acceptance command and own its entire Windows process tree."""
from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
import subprocess
import sys
import tempfile
import time


class BasicLimits(c.Structure):
    _fields_ = [("process_time", c.c_int64), ("job_time", c.c_int64),
                ("flags", w.DWORD), ("minimum", c.c_size_t), ("maximum", c.c_size_t),
                ("active_limit", w.DWORD), ("affinity", c.c_size_t),
                ("priority", w.DWORD), ("scheduling", w.DWORD)]


class ExtendedLimits(c.Structure):
    _fields_ = [("basic", BasicLimits), ("io", c.c_uint64 * 6), ("memory", c.c_size_t * 4)]


class Accounting(c.Structure):
    _fields_ = [("times", c.c_int64 * 4), ("faults", w.DWORD), ("total", w.DWORD),
                ("active", w.DWORD), ("terminated", w.DWORD)]


kernel = c.WinDLL("kernel32", use_last_error=True)


def api(name, result, *args):
    fn = getattr(kernel, name)
    fn.restype, fn.argtypes = result, args
    return fn


create_job = api("CreateJobObjectW", w.HANDLE, c.c_void_p, w.LPCWSTR)
set_info = api("SetInformationJobObject", w.BOOL, w.HANDLE, c.c_int, c.c_void_p, w.DWORD)
query_info = api("QueryInformationJobObject", w.BOOL, w.HANDLE, c.c_int, c.c_void_p, w.DWORD, c.c_void_p)
assign = api("AssignProcessToJobObject", w.BOOL, w.HANDLE, w.HANDLE)
stop = api("TerminateJobObject", w.BOOL, w.HANDLE, w.UINT)
open_process = api("OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
close = api("CloseHandle", w.BOOL, w.HANDLE)


def checked(value):
    if not value:
        raise c.WinError(c.get_last_error())
    return value


@contextmanager
def _assigned(pid, flags):
    job = checked(create_job(None, None))
    try:
        limits = ExtendedLimits()
        limits.basic.flags = flags
        checked(set_info(job, 9, c.byref(limits), c.sizeof(limits)))
        process = checked(open_process(0x0101, False, pid))  # SET_QUOTA | TERMINATE
        try:
            checked(assign(job, process))
        finally:
            close(process)
        yield job
    finally:
        close(job)


@contextmanager
def owned_job(pid, *, browser=False):
    # The runner owns the only (non-inheritable) job handle. If the runner
    # itself is interrupted, Windows still terminates all nested processes.
    with _assigned(pid, 0x2000) as job:  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        try:
            if browser:
                # Model the browser's own lifetime inside the non-breakaway
                # outer job. The real native host may detach mpv from this
                # inner job only, without invoking the user's Explorer.
                with _assigned(pid, 0x0800):  # JOB_OBJECT_LIMIT_BREAKAWAY_OK
                    yield
            else:
                yield
        finally:
            # Wait for handles on the shared staged mpv and host to be released
            # before the next test or TemporaryDirectory cleanup can race them.
            info = Accounting()
            deadline = time.monotonic() + 5
            while True:
                checked(query_info(job, 1, c.byref(info), c.sizeof(info), None))
                if not info.active:
                    break
                checked(stop(job, 1))
                if time.monotonic() >= deadline:
                    raise TimeoutError("测试进程树未能完整退出")
                time.sleep(.02)


# A newly started host can spawn mpv before Popen returns. Gate the command,
# including node tests, until job assignment succeeds. No shell or interpolation.
_GATE = """import subprocess, sys
if sys.stdin.buffer.read(1) != b'1':
    sys.exit(125)
sys.exit(subprocess.call(sys.argv[1:], stdin=subprocess.DEVNULL))
"""


def run(cmd, *, cwd, env, timeout, browser=False):
    # Pipe EOF would also depend on every grandchild closing inherited stdout.
    with tempfile.TemporaryFile() as output:
        try:
            with subprocess.Popen([sys.executable, "-I", "-S", "-c", _GATE, *cmd], cwd=cwd, env=env,
                                  stdin=subprocess.PIPE, stdout=output, stderr=subprocess.STDOUT) as proc:
                try:
                    with owned_job(proc.pid, browser=browser):
                        proc.communicate(b"1", timeout=timeout)
                finally:
                    if proc.poll() is None:  # e.g. job setup denied, command never started
                        proc.kill()
                        proc.wait(timeout=5)
        except subprocess.TimeoutExpired as err:
            output.seek(0)
            err.output = output.read()
            raise
        output.seek(0)
        return subprocess.CompletedProcess(cmd, proc.returncode, output.read().decode("utf-8", "replace"))
