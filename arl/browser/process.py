"""Run the fixed browser worker in a bounded child process; never use a shell."""

import os
import signal
import subprocess

from ..contracts import InputError


def bounded_process(argv, *, timeout, env=None):
    options = {"start_new_session": True} if os.name == "posix" else {}
    process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, env=env, **options)
    try:
        return process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name == "posix":
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        else:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        process.kill()
        process.wait(timeout=5)
        raise InputError("browser worker exceeded hard time budget") from None
