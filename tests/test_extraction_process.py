import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from maru_lang.services.extraction import run_parser


class ParserProcessTests(unittest.TestCase):
    def test_cpu_affinity_and_success(self):
        with tempfile.TemporaryDirectory() as d:
            result = run_parser([sys.executable, '-c',
                'import os; assert 1 <= len(os.sched_getaffinity(0)) <= 2'],
                cwd=Path(d), env=os.environ.copy(), timeout=5)
            self.assertEqual(result, 0)

    def test_timeout_kills_child_group(self):
        with tempfile.TemporaryDirectory() as d:
            marker = Path(d) / 'child-finished'
            script = ('import subprocess,sys,time; '
                      'subprocess.Popen([sys.executable,"-c",'
                      '"import time,pathlib;time.sleep(1);pathlib.Path(\'child-finished\').touch()"]); '
                      'time.sleep(30)')
            with self.assertRaises(subprocess.TimeoutExpired):
                run_parser([sys.executable, '-c', script], cwd=Path(d),
                           env=os.environ.copy(), timeout=0.3)
            import time
            time.sleep(1.2)
            self.assertFalse(marker.exists())
