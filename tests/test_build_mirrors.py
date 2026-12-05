#!/usr/bin/env python3
"""Exercise build mirror failover without running pacman or requiring root."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

HELPER = Path(__file__).resolve().parents[1] / 'build-tools/pacman.sh'

class BuildMirrorTests(unittest.TestCase):
    def run_transaction(self, failures):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            for name in ['cachyos-mirrorlist', 'cachyos-v3-mirrorlist', 'cachyos-v4-mirrorlist']:
                (tmp/name).write_text('Server = https://fallback.example/repo/$arch/$repo\n')
            env = dict(os.environ, ARTEMEVOS_MIRROR_DIR=str(tmp), ARTEMEVOS_RETRY_DELAY='0')
            script = r'''
source "$1"
count=0
# Keep the fake failure count outside pacman's own command arguments.
failures=$2
pacman() {
    count=$((count + 1))
    printf '%s|' "$(sed -n '2p' "$ARTEMEVOS_MIRROR_DIR/cachyos-mirrorlist")"
    printf '%s ' "$@"
    printf '\n'
    if [ "$count" -le "$failures" ]; then
        echo 'failed retrieving file: 404' >&2
        return 7
    fi
}
build_retry_repo pacman --noconfirm -Syyu --needed example-package
'''
            result = subprocess.run(['bash','-e','-c',script,'test',str(HELPER),str(failures)], env=env, text=True, capture_output=True)
            mirrors = {p.name:p.read_text() for p in tmp.iterdir()}
            return result,mirrors

    def test_success_uses_one_transaction_and_preserves_arch_variables(self):
        result,mirrors = self.run_transaction(0)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(len(result.stdout.splitlines()),1)
        for name,arch in [('cachyos-mirrorlist','$arch'),('cachyos-v3-mirrorlist','$arch_v3'),('cachyos-v4-mirrorlist','$arch_v4')]:
            self.assertIn(f'Server = https://mirror.cachyos.org/repo/{arch}/$repo\n',mirrors[name])
            self.assertIn('https://fallback.example',mirrors[name])

    def test_404_switches_mirror_and_repeats_full_sync_upgrade(self):
        result,_ = self.run_transaction(1)
        self.assertEqual(result.returncode,0,result.stderr)
        attempts = result.stdout.splitlines()
        self.assertEqual(len(attempts),2)
        self.assertIn('mirror.cachyos.org',attempts[0])
        self.assertIn('cdn77.cachyos.org',attempts[1])
        for line in attempts:
            self.assertTrue(line.endswith('|--noconfirm -Syyu --needed example-package '),line)

    def test_failure_is_preserved_after_three_attempts(self):
        result,_ = self.run_transaction(10)
        self.assertEqual(result.returncode,7)
        self.assertEqual(len(result.stdout.splitlines()),3)
        self.assertIn('us.cachyos.org',result.stdout.splitlines()[-1])

if __name__ == '__main__': unittest.main()
