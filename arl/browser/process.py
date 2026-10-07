"""Run the fixed browser worker in a bounded child process; never use a shell."""

import os
import subprocess
import uuid

from ..processes import terminate

from ..contracts import InputError


def bounded_process(argv, *, timeout, env=None, owned_group=False):
    options = {"start_new_session": True} if os.name == "posix" and not owned_group else {}
    environment = dict(os.environ if env is None else env)
    token = None if owned_group else uuid.uuid4().hex
    if token:
        environment['ARL_TOOL_OWNER'] = token
    process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, env=environment, **options)
    try:
        return process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        if owned_group:
            process.kill()
            process.wait(timeout=5)
            # Outer ToolSession owns the remaining browser descendants and clears them.
        raise InputError("browser worker exceeded hard time budget") from None
    finally:
        if not owned_group:
            terminate(process, owner_token=token)
