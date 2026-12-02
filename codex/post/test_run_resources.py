#!/usr/bin/env python3
"""Regression checks for launch memory limits and resource-stop decisions."""

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("resources", ROOT / "migration/watch_run_resources.py")
resources = importlib.util.module_from_spec(spec)
spec.loader.exec_module(resources)


class ResourceTests(unittest.TestCase):
    def test_docker_nanosecond_timestamp_on_python_310(self):
        expected = datetime(2026, 10, 5, 8, 18, 46, 202883, tzinfo=timezone.utc).timestamp()
        self.assertEqual(resources.started_timestamp('2026-10-05T08:18:46.202883959Z'), expected)

    def test_each_resource_bound_stops_the_job(self):
        good = [10, 100, 100, 10, 60, 20, 20, 80]
        self.assertIsNone(resources.guard_reason(*good))
        for index, value, expected in ((0, 60, "wall_clock_limit"), (1, 19, "filesystem_free_bytes"),
                                       (2, 19, "filesystem_free_inodes"), (3, 81, "case_size_limit")):
            values = good.copy()
            values[index] = value
            self.assertEqual(resources.guard_reason(*values), expected)

    def test_launcher_sets_a_hard_memory_and_no_swap_limit(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            shutil.copy(ROOT / "launch.sh", root / "launch.sh")
            (root / "docker").write_text('''#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
if args[:2] == ['image','inspect']: sys.exit(0)
if args[:2] == ['container','inspect']: sys.exit(1)
if args[0] == 'run' and '--rm' in args: print('dafoamuser:x:1001:')
elif args[0] == 'run':
    open(os.environ['ARGS_FILE'], 'w').write(json.dumps(args))
    print('test-container-id')
else: sys.exit(2)
''')
            (root / "docker").chmod(0o755)
            environment = dict(os.environ, PATH=str(root) + ':' + os.environ['PATH'],
                               AUTO_DASHBOARD='0', N_PROCS='1', DAFOAM_MEMORY_LIMIT='48g',
                               DAFOAM_CONTAINER_NAME='test-isolated-audit',
                               ARGS_FILE=str(root / 'args.json'))
            environment.pop('DAFOAM_MEMORY_SWAP_LIMIT', None)
            subprocess.run(['bash', str(root / 'launch.sh'), 'joint-validation-recover'],
                           env=environment, check=True, capture_output=True, text=True)
            args = json.loads((root / 'args.json').read_text())
            self.assertEqual(args[args.index('--name') + 1], 'test-isolated-audit')
            self.assertEqual(args[args.index('--memory') + 1], '48g')
            self.assertEqual(args[args.index('--memory-swap') + 1], '48g')
            environment.pop('DAFOAM_MEMORY_LIMIT')
            environment['DAFOAM_MEMORY_SWAP_LIMIT'] = '48g'
            result = subprocess.run(['bash', str(root / 'launch.sh'), 'setup'],
                                    env=environment, capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn('requires DAFOAM_MEMORY_LIMIT', result.stderr)


if __name__ == '__main__':
    unittest.main()
