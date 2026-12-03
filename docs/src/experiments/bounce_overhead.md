<!--
SPDX-FileCopyrightText: Samsung Electronics Co., Ltd

SPDX-License-Identifier: BSD-3-Clause
-->

(sec-experiments-bounce-overhead)=
# Motivation: The Cost of the Bounce Buffer

A GPU workload usually gets data from NVMe storage in two steps. The drive
writes the data into a buffer in host memory, and the GPU then copies it into
GPU memory. This host buffer is called a bounce buffer. The data crosses PCIe
twice, and the CPU has to issue a copy for every I/O. AiSIO removes the bounce
buffer. With CPU-initiated P2P I/O, the drive writes straight into GPU memory.
With GPU-initiated I/O, the GPU also issues the commands.

This experiment measures what the bounce buffer costs. It compares the three
paths on one drive, with two tools.

* **xnvmeperf** reads the raw drive at random, with I/O sizes from 4 KiB to
  256 KiB. Its bounce path is a best case. The host buffers are page-locked,
  and it copies one I/O while it reads the next.
* **filperf** loads the three datasets of {ref}`sec-experimental-framework`
  through AiSIO, as a data loader would, with I/O sizes from 4 KiB to 64 KiB.
  Its bounce path reads a whole batch into host memory and then copies it to
  the GPU.

| Path                          | xnvmeperf                            | filperf                        |
| ----------------------------- | ------------------------------------ | ------------------------------ |
| Bounce buffer                 | ``run --be upcie --buf-host-bounce`` | ``aisio-cpu --copy-to-gpu``    |
| CPU-initiated P2P             | ``run --be upcie-cuda``              | ``aisio-p2p``                  |
| GPU-initiated                 | ``cuda-run --be upcie-cuda``         | ``aisio-gpu``                  |

Every path in both tools reads with one queue at depth 512, so all have the
same I/O in flight. The CPU-initiated paths of xnvmeperf use one CPU thread on
the GPU's NUMA node. filperf reads batches of 1024 files from imagenetish, 32
from tiktokish and one from filesize8gib, and runs on the NUMA node of the GPU
and the drive.

## Environment

The benchmarks ran on the {ref}`sec-env-hpc-server`.

| Hardware | Details                                                          |
| -------- | ---------------------------------------------------------------- |
| CPU      | 2x Intel® Xeon® Gold 6442Y, 24 cores each, SMT                   |
| Memory   | 32x 64 GiB DDR5 4800 MHz                                         |
| GPU      | 1x NVIDIA H100 PCIe 80GB, PCIe Gen5 x16, on NUMA node 0          |
| Storage  | 1x Samsung MZ3L930THBLF 30.72 TB, PCIe Gen5 x4, on NUMA node 0   |
| Kernel   | Linux 7.0, Ubuntu 26.04, IOMMU enabled                           |

The drive and the GPU are on the same NUMA node but on different root
complexes, so every path into GPU memory passes through the CPU.

The CPU governor is ``performance``, with turbo boost and SMT enabled. Each
xnvmeperf run lasts 10 seconds. Every configuration runs three times, and the
results are means. The drive is bound to ``vfio-pci`` and served by ``homi``.
It is formatted before the xnvmeperf runs, as {ref}`sec-device-fill-state`
describes. The filperf runs follow, once the datasets are written to the drive.

{ref}`sec-experimental-framework` describes how to run
``bench_bounce_overhead_xnvmeperf.yaml`` and
``bench_bounce_overhead_filperf.yaml``.

(sec-experiments-bounce-overhead-results)=
## Results

### Raw Drive

```{figure} /bounce-overhead-xnvmeperf.png
:alt: Bandwidth into GPU memory by I/O size, for the bounce buffer, CPU-initiated P2P and GPU-initiated I/O
:width: 700px
:align: center

Random-read bandwidth into GPU memory with xnvmeperf, on one drive. The P2P and
GPU-initiated lines nearly overlap.
```

With small I/O the bounce buffer falls far behind. At 4 KiB, CPU-initiated P2P
moves 14.03 GB/s into GPU memory and GPU-initiated I/O moves 14.14 GB/s. The
bounce buffer moves 1.34 GB/s, about a tenth of P2P. The gap shrinks as the I/O
size grows and closes at 64 KiB.

| I/O size | Bounce buffer (GB/s) | CPU-initiated P2P (GB/s) | GPU-initiated (GB/s) | Bounce / P2P |
| -------- | -------------------- | ------------------------ | -------------------- | ------------ |
| 4 KiB    | 1.34                 | 14.03                    | 14.14                | 9.6%         |
| 16 KiB   | 5.74                 | 14.15                    | 14.20                | 40.5%        |
| 32 KiB   | 11.05                | 14.21                    | 14.23                | 77.8%        |
| 64 KiB   | 14.24                | 14.25                    | 14.26                | 100.0%       |

The direct paths reach the drive's limit of about 14.2 GB/s at every size. The
bounce buffer is limited by its copies, one per I/O. Up to 32 KiB it completes
0.33 to 0.35 M I/Os per second whatever their size, so small I/Os move little
data. From 64 KiB the drive is slow enough for the copies to keep up.

### Datasets

The filperf sweep stops at 64 KiB. On the raw drive, the paths differ below that
size, and from 64 KiB all three read at the drive's limit.

```{figure} /bounce-overhead-filperf.png
:alt: Dataset loading bandwidth by I/O size, for the bounce buffer, CPU-initiated P2P and GPU-initiated I/O
:width: 700px
:align: center

Bandwidth of loading each dataset into GPU memory with filperf, on one drive, by
the I/O size filperf reads with.
```

Loading a dataset pays for the copy too. CPU-initiated P2P loads tiktokish and
filesize8gib at the drive's rate, 13.95 to 14.24 GB/s, at every I/O size.
imagenetish, whose files are the smallest, loads more slowly on every path, at
10.32 to 11.35 GB/s with P2P. At 64 KiB the bounce buffer loads imagenetish at
3.93 GB/s, 38.1% of P2P. It loads tiktokish and filesize8gib at 6.24 and
6.26 GB/s, 44.3% and 44.0% of P2P. Its bandwidth barely changes with the I/O
size.

| Dataset      | I/O size | Bounce buffer (GB/s) | CPU-initiated P2P (GB/s) | GPU-initiated (GB/s) | Bounce / P2P |
| ------------ | -------- | -------------------- | ------------------------ | -------------------- | ------------ |
| imagenetish  | 4 KiB    | 4.07                 | 11.35                    | 5.23                 | 35.8%        |
| imagenetish  | 64 KiB   | 3.93                 | 10.32                    | 7.42                 | 38.1%        |
| tiktokish    | 4 KiB    | 6.17                 | 13.95                    | 9.10                 | 44.2%        |
| tiktokish    | 64 KiB   | 6.24                 | 14.10                    | 13.53                | 44.3%        |
| filesize8gib | 4 KiB    | 6.21                 | 14.05                    | 9.13                 | 44.2%        |
| filesize8gib | 64 KiB   | 6.26                 | 14.24                    | 13.47                | 44.0%        |

FIL reads a whole batch before it copies the batch to the GPU, one file at a
time. It never reads and copies at once. The bounce path of xnvmeperf does both
at once, and it keeps up with the same drive from 64 KiB. Without that overlap,
the bounce buffer costs more than half the bandwidth for tiktokish and
filesize8gib. For imagenetish, whose files are 75 to 150 KB, it costs about
60%.

GPU-initiated I/O loads more slowly than P2P with small I/O, but faster than the
bounce buffer at every size. At 4 KiB it loads tiktokish at 9.10 GB/s, and at
64 KiB at 13.53 GB/s.

Across the three repeats, the standard deviation is at most 0.9% of the mean.

## Summary

The direct paths reach the drive's limit at every I/O size. The bounce buffer
is limited by its copies, one per I/O. It delivers about a tenth of P2P's
bandwidth at 4 KiB and keeps up only from 64 KiB. A data loader that copies each
batch after reading it, as FIL does, loses more than half of P2P's bandwidth.
AiSIO's CPU-initiated P2P and GPU-initiated I/O remove the copy, and the
experiments that follow characterize them.
