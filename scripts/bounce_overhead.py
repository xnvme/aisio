# SPDX-FileCopyrightText: Samsung Electronics Co., Ltd
#
# SPDX-License-Identifier: BSD-3-Clause

"""
Measure one way of getting NVMe data into GPU memory
====================================================

Runs 'tool' along 'path' at each I/O size in 'iosizes', 'repetitions' times.
Each run is saved in 'results_dir' on the initiator, as <name>.out with the
command's output and <name>.json with the parsed result. A run whose
<name>.json exists is skipped, so a failed step resumes when run again. <name>
holds the tool, dataset, path, I/O size and repetition, so other parameters,
drives or hardware need a new 'results_dir'.

The tools:

- xnvmeperf: random reads of 'device', the CPU-initiated paths on the CPUs of
  'cpulist'
- filperf: FIL loads 'dataset' from 'device' through AiSIO, on NUMA node
  'numa_node'

The paths:

- bounce: CPU-initiated I/O into host memory, then a copy to the GPU
  (xnvmeperf --buf-host-bounce, filperf aisio-cpu --copy-to-gpu)
- p2p: CPU-initiated P2P I/O into GPU memory (xnvmeperf --be upcie-cuda,
  filperf aisio-p2p)
- gpu: GPU-initiated I/O into GPU memory with 'nqueues' queues (xnvmeperf
  cuda-run, filperf aisio-gpu)

The step fails if a run has a failed I/O command, or if xnvmeperf cannot
page-lock a host buffer.

Retargetable: True
------------------
"""

import json
import logging as log
import re
from argparse import ArgumentParser
from pathlib import Path

# xnvmeperf prints this when it cannot page-lock a host buffer
PAGEABLE = "copy will be pageable"

FIL_BACKENDS = {
    "bounce": "aisio-cpu --copy-to-gpu",
    "p2p": "aisio-p2p",
    "gpu": "aisio-gpu",
}


def add_args(parser: ArgumentParser):
    parser.add_argument("--tool", choices=("xnvmeperf", "filperf"), required=True)
    parser.add_argument("--path", choices=tuple(FIL_BACKENDS), default="bounce")
    parser.add_argument("--results_dir", type=Path, required=True)
    parser.add_argument("--device", type=str, required=True)
    parser.add_argument("--cpulist", type=str, default="2")
    parser.add_argument("--iosizes", type=str, default=["4096"], nargs="+")
    parser.add_argument("--qdepth", type=int, required=True)
    parser.add_argument("--nqueues", type=int, required=True)
    parser.add_argument("--runtime", type=int, default=10)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--homi_id", type=int, default=1)
    parser.add_argument("--gpu_id", type=int, default=0)
    parser.add_argument("--dataset", type=str, default="")
    parser.add_argument("--batch_size", type=int, default=1)
    parser.add_argument("--batches", type=int, default=1)
    parser.add_argument("--numa_node", type=int, default=0)


def xnvmeperf_cmd(args, iosize):
    common = (
        f"{args.device} --iopattern randread --qdepth {args.qdepth} "
        f"--runtime {args.runtime} --iosize {iosize} --homi-id {args.homi_id} "
        f"--gpu-id {args.gpu_id}"
    )
    if args.path == "gpu":
        return f"xnvme perf cuda-run {common} --nqueues {args.nqueues} --be upcie-cuda"
    be = "upcie --buf-host-bounce" if args.path == "bounce" else "upcie-cuda"
    return f"xnvme perf run {common} --cpulist {args.cpulist} --be {be}"


def filperf_cmd(args, cijoe, iosize):
    mountpoint = cijoe.getconf("filesystems.dset.mountpoint")
    nqueues = f" --gpu-nqueues {args.nqueues}" if args.path == "gpu" else ""
    # A batch holds a descriptor open per file
    return (
        "ulimit -n 65536; "
        f"numactl --cpunodebind={args.numa_node} --membind={args.numa_node} "
        f"filperf {args.device} --data-dir {mountpoint}/{args.dataset} "
        f"--batches {args.batches} --batch-size {args.batch_size} "
        f"--backend {FIL_BACKENDS[args.path]}{nqueues} --homi-id {args.homi_id} "
        f"--queue-depth {args.qdepth} --iosize {iosize} "
        "--warmup 1 --summary"
    )


def parse_xnvmeperf(output):
    """IOPS and MiB/s of the 'Total:' row; None when I/O failed or none ran"""

    match = re.search(
        r"^\s*Total:\s+([\d.]+)\s+([\d.]+)\s+(\d+)\s*$", output, flags=re.M
    )
    if not match or int(match.group(3)) or not float(match.group(1)):
        return None
    return {"iops": float(match.group(1)), "mibs": float(match.group(2))}


def parse_filperf(output):
    """The '--summary' totals; None when any is missing"""

    keys = {
        "total_time": r"Total time",
        "files_per_s": r"File/s",
        "mibs": r"MiB/s",
        "iops": r"IOPS",
        "nios": r"Number of IOs",
    }
    result = {}
    for key, label in keys.items():
        match = re.search(rf"^\s*{label}:\s+([\d.]+)\s*$", output, flags=re.M)
        if not match:
            return None
        result[key] = float(match.group(1))
    return result if result["mibs"] else None


def cases(args):
    """(name, record) of every run the step makes"""

    for iosize in args.iosizes:
        for rep in range(1, args.repetitions + 1):
            record = {"tool": args.tool, "qdepth": args.qdepth, "path": args.path}
            if args.dataset:
                record["dataset"] = args.dataset
            record.update(iosize=iosize, rep=rep)

            parts = [
                args.tool,
                args.dataset,
                args.path,
                f"iosize_{iosize}",
                f"rep_{rep}",
            ]
            yield "-".join(part for part in parts if part), record


def main(args, cijoe):
    # A configuration list arrives joined into one space-separated string
    args.iosizes = [int(size) for value in args.iosizes for size in value.split()]

    if args.tool == "filperf" and not args.dataset:
        log.error("Failed: tool(filperf) needs 'dataset'")
        return 1

    results = args.results_dir
    results.mkdir(parents=True, exist_ok=True)

    for name, record in cases(args):
        if (results / f"{name}.json").exists():
            log.info(f"Skipping {name}: already in {results}")
            continue

        iosize = record["iosize"]
        if args.tool == "xnvmeperf":
            cmd, parse = xnvmeperf_cmd(args, iosize), parse_xnvmeperf
        else:
            cmd, parse = filperf_cmd(args, cijoe, iosize), parse_filperf

        err, state = cijoe.run(cmd)
        output = state.output()
        (results / f"{name}.out").write_text(f"# {cmd}\n{output}")
        if PAGEABLE in output:
            log.error(f"Failed: {name}; a host buffer was not page-locked")
            return 1
        values = None if err else parse(output)
        if values is None:
            log.error(f"Failed: {name}; err({err}); no complete result in its output")
            return err or 1

        record.update(values, cmd=cmd)
        (results / f"{name}.json").write_text(json.dumps(record, indent=2) + "\n")

    return 0
