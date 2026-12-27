"""Probe disposable POSIX permission samples only. Never supply a real evidence path."""
import argparse
import errno
import json
import os
from pathlib import Path
import secrets
import stat
import sys

AREAS = ('scope', 'reviewer', 'raw', 'receipt')
DENIED = (errno.EACCES, errno.EPERM, errno.EROFS)


def marker(tag, name):
    return f'arl-ui-permission-sample-v1 {tag} {name}\n'.encode('ascii')


def prepare(root):
    root.mkdir(exist_ok=False)
    tag = secrets.token_hex(16)
    (root/'sample.id').write_text(tag, encoding='ascii')
    for name in AREAS:
        folder = root/name
        folder.mkdir()
        (folder/'probe.txt').write_bytes(marker(tag, name))
    return tag


def require_sample(path, data):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != len(data)
            or path.read_bytes() != data):
        raise ValueError('expected an intact disposable file')
    return info.st_uid


def can_open(path, *, create):
    flags = os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    if create:
        flags |= os.O_CREAT | os.O_EXCL
    try:
        fd = os.open(path, flags, 0o600)
    except OSError as error:
        if error.errno in DENIED:
            return False
        raise
    os.close(fd)  # No truncate, append or write to any existing sample.
    if create:
        path.unlink()
    return True


def inspect(root, tag):
    if (not tag or len(tag) != 32 or any(c not in '0123456789abcdef' for c in tag)
            or root.is_symlink() or not root.is_dir()):
        raise ValueError('invalid sample identity')
    uid = os.geteuid()
    require_sample(root/'sample.id', tag.encode('ascii'))
    samples = []
    for name in AREAS:
        area = root/name
        if area.is_symlink() or not area.is_dir():
            raise ValueError('unexpected sample location')
        file = area/'probe.txt'
        owner = require_sample(file, marker(tag, name))
        samples.append((name, area, file, owner))

    def create_in(folder):
        return can_open(folder/('.probe-' + secrets.token_hex(16)), create=True)

    rows = []
    for name, area, file, owner in samples:
        rows.append(dict(area=name, same_owner=uid in (owner, area.stat().st_uid),
                         open_for_write=can_open(file, create=False), create_in_area=create_in(area)))
    parent_writable = create_in(root)
    # The container of the sample could allow replacing the entire root.
    # Do not create anything outside the disposable sample.
    container = root.resolve().parent
    container_access = uid == container.stat().st_uid or os.access(container, os.W_OK)
    exposed = (uid == 0 or uid == root.stat().st_uid or parent_writable or container_access
               or any(x['same_owner'] or x['open_for_write'] or x['create_in_area'] for x in rows))
    return dict(status='WRITE_EXPOSED' if exposed else 'DENIED_ON_SAMPLE',
                root_create=parent_writable, container_access=container_access,
                checks=rows, production_isolation_verified=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=['prepare', 'check'])
    parser.add_argument('directory', type=Path)
    parser.add_argument('--sample-id')
    args = parser.parse_args()
    if os.name != 'posix' or not hasattr(os, 'O_NOFOLLOW'):
        parser.exit(2, 'POSIX probe unavailable\n')
    try:
        if args.operation == 'prepare':
            print(prepare(args.directory))
            return 0
        report = inspect(args.directory, args.sample_id)
        print(json.dumps(report))
        return 0 if report['status'] == 'DENIED_ON_SAMPLE' else 1
    except (OSError, ValueError) as error:
        print(json.dumps(dict(status='INCONCLUSIVE', reason=type(error).__name__)))
        return 2


if __name__ == '__main__':
    sys.exit(main())
