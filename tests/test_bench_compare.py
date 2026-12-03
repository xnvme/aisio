#!/usr/bin/env python3
# SPDX-FileCopyrightText: Samsung Electronics Co., Ltd
#
# SPDX-License-Identifier: BSD-3-Clause
"""
.github/scripts/bench_compare.py, which reads the IOPS of a run of
tasks/bench_io_modes.yaml from its cijoe output and holds them to a baseline.

    python3 tests/test_bench_compare.py
"""

import importlib.util
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

spec = importlib.util.spec_from_file_location(
    "bench_compare", ROOT / ".github/scripts/bench_compare.py"
)
bench_compare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench_compare)

# As xnvmeperf v0.8.1 prints it
XNVMEPERF = """
====================================================================
 xnvme perf run (v0.8.1) (elapsed: 10.00s)
====================================================================
 Device                  CPUs          IOPS      MiB/s   Failed
 0000:01:00.0               2     {iops:12.2f}    2343.75        0
--------------------------------------------------------------------
 Total:                        {iops:12.2f}    2343.75        0
====================================================================
"""


def write_run(root: Path, steps: dict):
    for number, (step, runs) in enumerate(steps.items(), start=1):
        directory = root / f"{number:03d}_{step}"
        directory.mkdir()
        for index, iops in enumerate(runs, start=1):
            text = XNVMEPERF.format(iops=iops) if iops else "no table here\n"
            (directory / f"cmd_{index:02d}.output").write_text(text)


def test_summary_takes_the_median_of_each_step():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        write_run(
            root,
            {
                "stack_check": [None],
                "p2p": [500000.0, 600000.0, 550000.0],
                "gpu_initiated": [None, 300000.0, 310000.0, 320000.0],
            },
        )
        (root / "report.html").write_text("")

        summary = bench_compare.summarize(root)

    assert sorted(summary) == ["gpu_initiated", "p2p"], summary
    assert summary["p2p"]["median"] == 550000.0
    assert summary["gpu_initiated"]["iops"] == [300000.0, 310000.0, 320000.0]


def test_compare_fails_a_drop_past_the_limit_only():
    baseline = {"p2p": {"median": 1000.0}, "gpu_initiated": {"median": 1000.0}}

    _, failed = bench_compare.compare(
        {"p2p": {"median": 760.0}, "gpu_initiated": {"median": 1300.0}}, baseline, 0.25
    )
    assert failed == 0

    table, failed = bench_compare.compare(
        {"p2p": {"median": 740.0}, "gpu_initiated": {"median": 1000.0}}, baseline, 0.25
    )
    assert failed == 1
    assert "| p2p | 1,000 | 740 | -26.0% :x: |" in table, table


def test_compare_fails_a_missing_step_and_passes_a_new_one():
    table, failed = bench_compare.compare(
        {"p2p": {"median": 1000.0}},
        {"gpu_initiated": {"median": 1000.0}},
        0.25,
    )
    assert failed == 1
    assert "| gpu_initiated | 1,000 | missing | :x: |" in table, table
    assert "| p2p | none | 1,000 | new |" in table, table


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print(f"ok {name}")
