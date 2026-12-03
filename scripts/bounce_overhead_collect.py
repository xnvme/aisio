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


def main(args, cijoe):
    groups = defaultdict(list)
    for path in sorted(args.results_dir.glob("*.json")):
        run = json.loads(path.read_text())
        groups[json.dumps(configuration(run), sort_keys=True)].append(run)
    if not groups:
        log.error(f"Failed: no results in {args.results_dir}")
        return 1

    collected = defaultdict(list)
    for runs in groups.values():
        summary = summarize(runs)
        collected[summary["tool"]].append(summary)

    artifacts = Path(args.output) / "artifacts"
    with open(artifacts / "bounce-overhead.json", "w") as out:
        json.dump(collected, out, indent=2, sort_keys=True)
        out.write("\n")
    shutil.copytree(args.results_dir, artifacts / "bounce-overhead", dirs_exist_ok=True)

    for tool, entries in sorted(collected.items()):
        log.info(f"{tool}: {len(entries)} configurations")
    return 0
