"""Checks use temporary canaries only, with no changes to operating system identities."""
import os
import tempfile
import unittest
from pathlib import Path

from scripts.probe_ui_permissions import AREAS, inspect, prepare


@unittest.skipUnless(os.name == 'posix' and hasattr(os, 'O_NOFOLLOW'), 'POSIX only')
class Permissions(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)/'sample'
        self.tag = prepare(self.root)

    def test_same_identity_does_not_prove_isolation(self):
        before = {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        report = inspect(self.root, self.tag)
        self.assertEqual(report['status'], 'WRITE_EXPOSED')
        self.assertFalse(report['production_isolation_verified'])
        self.assertEqual(len(report['checks']), len(AREAS))
        self.assertTrue(all(row['open_for_write'] and row['create_in_area'] for row in report['checks']))
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()})

    def test_readonly_file_does_not_protect_writable_parent(self):
        f = self.root/'raw/probe.txt'
        f.chmod(0o444)
        report = inspect(self.root, self.tag)
        self.assertEqual(report['status'], 'WRITE_EXPOSED')
        raw, = (x for x in report['checks'] if x['area'] == 'raw')
        self.assertTrue(raw['create_in_area'])
        self.assertTrue(raw['same_owner'])

    def test_changed_identity_or_content_cannot_pass(self):
        with self.assertRaises(ValueError):
            inspect(self.root, 'mismatched')
        (self.root/'raw/probe.txt').write_bytes(b'not a sample')
        with self.assertRaises(ValueError):
            inspect(self.root, self.tag)
        with self.assertRaises(FileExistsError):
            prepare(self.root)

    def test_symlink_is_not_a_denial(self):
        path = self.root/'raw/probe.txt'
        old = self.root/'saved'
        path.rename(old)
        path.symlink_to(old)
        with self.assertRaises(ValueError):
            inspect(self.root, self.tag)
