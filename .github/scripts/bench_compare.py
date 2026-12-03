#!/usr/bin/env python3
# SPDX-FileCopyrightText: Samsung Electronics Co., Ltd
#
# SPDX-License-Identifier: BSD-3-Clause

"""
Compare a run of tasks/bench_io_modes.yaml with a baseline
==========================================================

'summary' reads the IOPS of every 'Total:' row xnvmeperf printed in the steps of
a cijoe output directory of 'tasks/bench_io_modes.yaml', and writes the median
of each step as JSON. 'compare' prints a Markdown table of a summary against a
baseline summary, and fails when a step fell more than --max-drop below its
baseline, or the summary lacks a step the baseline has.

  bench_compare.py summary cijoe-output/bench_io_modes -o bench.json
  bench_compare.py compare bench.json baseline/bench.json --max-drop 0.25
"""

import argparse
import json
import re
import statistics
import sys
from pathlib import Path

STEP_DIR = re.compile(r"^\d+_(.+)$")
TOTAL = re.compile(r"^\s*Total:\s+([\d.]+)\s+([\d.]+)\s+(\d+)\s*$", re.M)


def summarize(output_dir: Path) -> dict:
    """Median IOPS of each step that printed a 'Total:' row, by step name"""

    summary = {}
    for step in sorted(output_dir.iterdir()):
        match = STEP_DIR.match(step.name)
        if not step.is_dir() or not match:
            continue

        iops = [
            float(total.group(1))
            for path in sorted(step.glob("cmd_*.output"))
            for total in TOTAL.finditer(path.read_text(errors="replace"))
        ]
        if iops:
            summary[match.group(1)] = {
                "iops": iops,
                "median": statistics.median(iops),
            }

    return summary


def compare(current: dict, baseline: dict, max_drop: float) -> tuple[str, int]:
    """A Markdown table of 'current' against 'baseline', and the steps that fail"""

    lines = [
        "| Step | Baseline IOPS | IOPS | Change |",
        "| --- | ---: | ---: | ---: |",
    ]
    failed = 0
    for step in sorted(set(current) | set(baseline)):
        now = current.get(step, {}).get("median")
        then = baseline.get(step, {}).get("median")
        if now is None:
            failed += 1
            lines.append(f"| {step} | {then:,.0f} | missing | :x: |")
            continue
        if not then:
            lines.append(f"| {step} | none | {now:,.0f} | new |")
            continue

        change = now / then - 1
        mark = " :x:" if change < -max_drop else ""
        failed += bool(mark)
        lines.append(f"| {step} | {then:,.0f} | {now:,.0f} | {change:+.1%}{mark} |")

    lines.append("")
    lines.append(
        f"A step fails when it falls more than {max_drop:.0%} below the baseline."
    )
    return "\n".join(lines), failed


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    commands = parser.add_subparsers(dest="command", required=True)

    summary = commands.add_parser("summary")
    summary.add_argument("output_dir", type=Path)
    summary.add_argument("-o", "--output", type=Path, required=True)

    comparison = commands.add_parser("compare")
    comparison.add_argument("current", type=Path)
    comparison.add_argument("baseline", type=Path)
    comparison.add_argument("--max-drop", type=float, default=0.25)

    args = parser.parse_args()

    if args.command == "summary":
        result = summarize(args.output_dir)
        if not result:
            print(f"no 'Total:' rows in {args.output_dir}", file=sys.stderr)
            return 1
        args.output.write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result, indent=2))
        return 0

    table, failed = compare(
        json.loads(args.current.read_text()),
        json.loads(args.baseline.read_text()),
        args.max_drop,
    )
    print(table)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
