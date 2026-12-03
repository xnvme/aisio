# SPDX-FileCopyrightText: Samsung Electronics Co., Ltd
#
# SPDX-License-Identifier: BSD-3-Clause

"""
Collect the bounce buffer overhead results
==========================================

Reads every run 'bounce_overhead' recorded in 'results_dir' and groups the
repeats of each configuration. Writes their mean, minimum, maximum and standard
deviation to artifacts/bounce-overhead.json, one list per tool, and copies the
runs to artifacts/bounce-overhead/.

The step fails if a run has an I/O size not in 'xnvmeperf_iosizes' or
'filperf_iosizes', or if two configurations share a tool, dataset, path and
I/O size. Either means 'results_dir' holds runs of other parameters.

Retargetable: True
------------------
"""

import json
import logging as log
import shutil
from argparse import ArgumentParser
from collections import defaultdict
from pathlib import Path
from statistics import mean, stdev

MEASURED = ("iops", "mibs", "files_per_s", "total_time", "nios")


def add_args(parser: ArgumentParser):
    parser.add_argument("--results_dir", type=Path, required=True)
    parser.add_argument("--xnvmeperf_iosizes", type=str, nargs="+", required=True)
    parser.add_argument("--filperf_iosizes", type=str, nargs="+", required=True)


def configuration(run):
    """What a run was configured with"""

    return {k: v for k, v in run.items() if k not in MEASURED and k != "rep"}


def summarize(runs):
    out = configuration(runs[0])
    out["repetitions"] = len(runs)
    for key in MEASURED:
        values = [run[key] for run in runs if key in run]
        if not values:
            continue
        out[key] = mean(values)
        out[f"{key}_min"] = min(values)
        out[f"{key}_max"] = max(values)
        out[f"{key}_stdev"] = stdev(values) if len(values) > 1 else 0.0
    return out


def point(run):
    """Where a run is plotted"""

    return run["tool"], run.get("dataset", ""), run["path"], run["iosize"]


def main(args, cijoe):
    # A configuration list arrives joined into one space-separated string
    iosizes = {
        tool: {int(size) for value in values for size in value.split()}
        for tool, values in (
            ("xnvmeperf", args.xnvmeperf_iosizes),
            ("filperf", args.filperf_iosizes),
        )
    }

    groups = defaultdict(list)
    for path in sorted(args.results_dir.glob("*.json")):
        run = json.loads(path.read_text())
        if run["iosize"] not in iosizes[run["tool"]]:
            log.error(f"Failed: {path.name}; its I/O size is not configured")
            return 1
        groups[json.dumps(configuration(run), sort_keys=True)].append(run)
    if not groups:
        log.error(f"Failed: no results in {args.results_dir}")
        return 1

    collected = defaultdict(list)
    points = set()
    for runs in groups.values():
        summary = summarize(runs)
        if point(summary) in points:
            log.error(f"Failed: {point(summary)} has runs of two configurations")
            return 1
        points.add(point(summary))
        collected[summary["tool"]].append(summary)

    artifacts = Path(args.output) / "artifacts"
    with open(artifacts / "bounce-overhead.json", "w") as out:
        json.dump(collected, out, indent=2, sort_keys=True)
        out.write("\n")
    shutil.copytree(args.results_dir, artifacts / "bounce-overhead", dirs_exist_ok=True)

    for tool, entries in sorted(collected.items()):
        log.info(f"{tool}: {len(entries)} configurations")
    return 0
