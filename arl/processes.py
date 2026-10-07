"""Fixed-worker lifetime: process groups plus Linux ownership markers for detached browsers.

This is application containment, not an OS sandbox. Markers are inherited by our
fixed workers and Playwright; arbitrary programs that remove them are out of scope.
"""
import os
from pathlib import Path
import signal
import subprocess
import time


def owned_processes(token):
    if not token or not Path('/proc').exists():
        return []
    marker = ('ARL_TOOL_OWNER=' + token).encode()
    records, owned = {}, set()
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():
            continue
        try:
            fields = (entry/'stat').read_text().rsplit(') ', 1)[1].split()
            if fields[0] in ('Z', 'X'):
                continue
            pid = int(entry.name)
            records[pid] = (int(fields[1]), fields[19])
            try:
                with (entry/'environ').open('rb') as stream:
                    environment = stream.read(1024 * 1024)
                if marker in environment.split(b'\0'):
                    owned.add(pid)
            except OSError:
                pass  # A sandboxed descendant can hide environ; ancestry still proves ownership.
        except (OSError, ValueError, IndexError):
            continue
    while True:
        expanded = owned | {pid for pid, (parent, _) in records.items() if parent in owned}
        if expanded == owned:
            break
        owned = expanded
    return [(pid, records[pid][1]) for pid in owned]


def kill_owned(token):
    depth = 1
    try:
        line = next(line for line in Path('/proc/self/status').read_text().splitlines() if line.startswith('NSpid:'))
        depth = len(line.split()) - 1
    except (OSError, StopIteration):
        pass
    for pid, start in owned_processes(token):
        try:
            fields = Path(f'/proc/{pid}/stat').read_text().rsplit(') ', 1)[1].split()
            if fields[19] == start:
                status = Path(f'/proc/{pid}/status').read_text().splitlines()
                line = next((line for line in status if line.startswith('NSpid:')), None)
                ids = line.split()[1:] if line else [str(pid)]
                if len(ids) < depth:
                    continue
                signal_pid = int(ids[depth-1])
                if signal_pid != os.getpid():
                    os.kill(signal_pid, signal.SIGKILL)
        except (OSError, ValueError, IndexError):
            pass


def terminate(process, owner_token=None):
    if os.name == 'posix':
        # Detached Chromium groups retain the unique inherited ownership marker.
        kill_owned(owner_token)
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    elif process.poll() is None:
        subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False)
        process.kill()
    process.wait()
    until = time.monotonic() + 2
    while owner_token and owned_processes(owner_token):
        kill_owned(owner_token)
        if time.monotonic() >= until:
            raise RuntimeError('owned workers did not quiesce')
        time.sleep(.01)
