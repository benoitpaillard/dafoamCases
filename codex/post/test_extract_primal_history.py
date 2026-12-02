"""Exercise the primal history extractor on synthetic and saved solver logs."""

import csv
import io
import tempfile
import unittest
from pathlib import Path

from extract_primal_history import COLUMNS, main, parse_history, write_csv
from primal_stopping import history_print_options

ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ("stages/current_joint_run_20260901T091641Z/02_joint/remesh_validation/"
             "candidates/shape_baseline")

BLOCK = """Time = {t}

U0 initRes: {u0} finalRes: 1e-7 nIters: 2
U1 initRes: {u1} finalRes: 1e-7 nIters: 2
U2 initRes: 0.5 finalRes: 1e-7 nIters: 1
p initRes: {p} finalRes: 1e-6 nIters: 2
Time step continuity errors : sum local = {c}
                                 global = 1e-6
                             cumulative = 1e-3
nuTilda initRes: {n} finalRes: 1e-8 nIters: 2
CL: {cl} final: {cl} std: {std} slope: {sl}
CD: {cd} final: {cd}
"""

STOP = """Time = {t}
Functions max std 2e-05 satisfied the prescribed tolerance 0.0001
and their max abs(slope) 3e-07 satisfied the prescribed tolerance 1e-06

CL: {cl} final: {cl} std: 2e-05 slope: 3e-07
CD: {cd} final: {cd}
End

Primal stopping guard: {{"accepted": true}}
Printing Primal Residual Statistics.
p Residual Norm2: 22.0
"""


def synthetic():
    first = ("Running Primal Solver 001\nStarting time loop\n\n"
             + BLOCK.format(t=1, u0=1e-3, u1=2e-3, p=1e-2, c=3e-3, n=1e-6, cl=3.1, std=0, sl=0, cd=0.3)
             + BLOCK.format(t=100, u0=1e-5, u1=4e-6, p=2e-5, c=5e-6, n=2e-6, cl=3.39, std=1e-5, sl=2e-7, cd=0.29)
             + STOP.format(t=101, cl=3.395, cd=0.28))
    second = ("Running Primal Solver 002\nStarting time loop\n\n"
              + BLOCK.format(t=1, u0=1e-4, u1=3e-4, p=1e-3, c=1e-3, n=1e-6, cl=3.3, std=0, sl=0, cd=0.3)
              + STOP.format(t=289, cl=3.34, cd=0.31))
    return "preamble\nTime = 7\nCL: 9 final: 9 std: 0 slope: 0\n" + first + second


class HistoryTests(unittest.TestCase):
    def test_two_scenarios_and_stop_markers(self):
        rows = parse_history(synthetic())
        self.assertEqual([(r["scenario"], r["iteration"]) for r in rows],
                         [("high_lift", 1), ("high_lift", 100), ("high_lift", 101),
                          ("stall_probe", 1), ("stall_probe", 289)])
        self.assertEqual(rows[1]["U_initRes"], 1e-5)  # max of U0,U1; U2 excluded
        self.assertEqual(rows[1]["continuity"], 5e-6)
        self.assertEqual(rows[1]["nuTilda_initRes"], 2e-6)
        self.assertAlmostEqual(rows[2]["native_std"], 2e-5)
        self.assertNotIn("p_initRes", rows[2])  # stop block has no residuals

    def test_csv_columns(self):
        out = io.StringIO()
        write_csv(parse_history(synthetic()), out)
        table = list(csv.DictReader(io.StringIO(out.getvalue())))
        self.assertEqual(list(table[0]), COLUMNS)
        self.assertEqual(table[2]["p_initRes"], "")
        self.assertEqual(float(table[4]["CL"]), 3.34)

    def test_cli_default_location_and_empty_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "primary.log"
            log.write_text(synthetic())
            self.assertEqual(main([str(log)]), 0)
            self.assertEqual(len((Path(tmp) / "history" / "primary.csv").read_text().splitlines()), 6)
            log.write_text("no solver output\n")
            self.assertEqual(main([str(log), "-o", str(Path(tmp) / "empty.csv")]), 1)

    def test_saved_logs(self):
        expected = {  # (evidence dir, log) -> final iteration of each scenario
            ("snappy_clstop_pilot_20261007", "strict.log"): (101, 289),
            ("snappy_control_20261005", "strict.log"): (1245, None),
        }
        for (name, log), stops in expected.items():
            path = ROOT / "logs/analysis" / name / "evidence" / CANDIDATE / log
            if not path.exists():
                self.skipTest(f"{path} not available")
            rows = parse_history(path.read_text(errors="replace"))
            self.assertTrue(rows, path)
            scenarios = {r["scenario"] for r in rows}
            self.assertIn("high_lift", scenarios)
            for scenario, last in zip(("high_lift", "stall_probe"), stops):
                final = [r for r in rows if r["scenario"] == scenario][-1:]
                if last:
                    self.assertEqual(final[0]["iteration"], last)
                    self.assertGreater(final[0]["CL"], 3.0)
            if name.startswith("snappy_clstop"):
                self.assertEqual(scenarios, {"high_lift", "stall_probe"})
                self.assertIn("native_std", rows[-1])
            else:  # pre-native log: no std/slope columns, still parsed
                self.assertNotIn("native_std", rows[-1])

    def test_history_interval_option(self):
        self.assertEqual(history_print_options({}), {})
        self.assertEqual(history_print_options({"PRIMAL_HISTORY_INTERVAL": "0"}), {})
        self.assertEqual(history_print_options({"PRIMAL_HISTORY_INTERVAL": "5"}),
                         {"printInterval": 5, "printIntervalUnsteady": 5})
        for bad in ("-1", "x", "2.5"):
            with self.assertRaises(ValueError):
                history_print_options({"PRIMAL_HISTORY_INTERVAL": bad})


if __name__ == "__main__":
    unittest.main()
