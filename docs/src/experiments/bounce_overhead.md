<!--
SPDX-FileCopyrightText: Samsung Electronics Co., Ltd

SPDX-License-Identifier: BSD-3-Clause
-->

(sec-experiments-bounce-overhead)=
# Motivation: The Cost of the Bounce Buffer

A GPU workload that reads from NVMe storage conventionally gets its data in two
steps. The drive writes the data into a buffer in host memory, and the CPU then
has the GPU copy it from there into GPU memory. The host buffer is called a
bounce buffer, as the data only passes through it. Every byte crosses the PCIe
fabric twice and every I/O adds a copy the CPU has to issue and track. AiSIO
removes the bounce buffer. With CPU-initiated P2P I/O the drive writes straight
into GPU memory, and with GPU-initiated I/O the GPU also issues the commands
itself.

This experiment measures how much the bounce buffer costs, on the same hardware
and with the same tools, from two angles:

* **Raw drives with xnvmeperf.** Random reads at I/O sizes from 512 B to
  256 KiB, on one drive and on sixteen. The bounce path here is a favorable
  one. Its host buffers are page-locked, and the copy of one I/O runs while
  the next is read.
* **Datasets with filperf.** The three datasets of {ref}`sec-experimental-framework`
  loaded through AiSIO from one drive, as a data loader would load them. The
  bounce path reads each batch into host memory and then copies it to the GPU.

| Path                          | xnvmeperf                            | filperf                        |
| ----------------------------- | ------------------------------------ | ------------------------------ |
| Bounce buffer                 | ``run --be upcie --buf-host-bounce`` | ``aisio-cpu --copy-to-gpu``    |
| CPU-initiated P2P             | ``run --be upcie-cuda``              | ``aisio-p2p``                  |
| GPU-initiated                 | ``cuda-run --be upcie-cuda``         | ``aisio-gpu``                  |

xnvmeperf reads at queue depth 128, as the earlier experiments do. On sixteen
drives, CPU-initiated I/O uses four CPU threads, two on each NUMA node, and
each thread drives four drives on its own node. GPU-initiated I/O uses two
queues per drive, the configuration {ref}`sec-experiments-cuda-qdepth`
recommends. filperf reads with batches of 1024 files from imagenetish, 32 from
tiktokish and one from filesize8gib, at queue depth 128, and ``aisio-gpu`` uses
four queues at depth 512 as in ``bench_aisio.yaml``. The filperf process runs on
the NUMA node of the GPU and the drive.

``xnvmeperf htod-roofline`` measures the copies of the bounce path alone,
without any I/O. One CPU thread copies a single page-locked host buffer of one
I/O size to the GPU, again and again, on one CUDA stream, with up to 128 copies
queued.

## Environment

The benchmarks were run on the {ref}`sec-env-hpc-server`.

| Hardware | Details                                                                  |
| -------- | ------------------------------------------------------------------------ |
| CPU      | 2x Intel® Xeon® Gold 6442Y, 24 cores each, SMT                           |
| Memory   | 32x 64 GiB DDR5 4800 MHz                                                 |
| GPU      | 1x NVIDIA H100 PCIe 80GB, PCIe Gen5 x16, on NUMA node 0                  |
| Storage  | 16x Samsung MZ3L930THBLF 30.72 TB, PCIe Gen5 x4, eight on each NUMA node |
| Kernel   | Linux 7.0, Ubuntu 26.04, IOMMU enabled in strict mode                    |

None of the drives shares a root complex with the GPU, so every path into GPU
memory crosses the CPU. The single-drive runs use a drive on the GPU's NUMA
node.

The CPU governor is set to ``performance`` with turbo boost and SMT enabled. The
xnvmeperf configurations run for 10 seconds, every configuration is repeated
three times, and results are reported as arithmetic means. The drives are bound
to ``vfio-pci`` and are served by ``homi``. The namespaces are formatted before
the xnvmeperf runs, as described in {ref}`sec-device-fill-state`. The filperf
runs follow on one of the same drives, after the datasets were written to it.

The GPU's IOMMU group is put in an identity domain for both workflows.
GPU-initiated I/O to the drives on the second socket fails without it, as the
xNVMe documentation on the [GPU IOMMU
domain](https://xnvme.io/background/backends/upcie/cuda.html#sec-backends-upcie-cuda-gpu-domain)
explains.

Instructions for running ``bench_bounce_overhead_xnvmeperf.yaml`` and
``bench_bounce_overhead_filperf.yaml`` are provided in
{ref}`sec-experimental-framework`.

(sec-experiments-bounce-overhead-results)=
## Results

### Raw Drives

```{figure} /bounce-overhead-xnvmeperf.png
:alt: Bandwidth into GPU memory by I/O size, for the bounce buffer, CPU-initiated P2P and GPU-initiated I/O
:width: 700px
:align: center

Random-read bandwidth into GPU memory with xnvmeperf, on one drive and on
sixteen. The dotted line is the bandwidth of the same host-to-device copies
alone, from one CPU thread on one CUDA stream, measured by ``htod-roofline``
without any I/O. The CPU-initiated P2P and GPU-initiated lines lie almost on top
of each other.
```

On sixteen drives the bounce buffer delivers a small fraction of what the
direct paths deliver. At 4 KiB, CPU-initiated P2P moves 45.18 GB/s into GPU
memory and GPU-initiated I/O moves 44.70 GB/s. The bounce path moves 1.92 GB/s,
4.3% of P2P. The gap narrows as the I/O size grows, but it does not close. At
256 KiB, the largest command the drives accept, the bounce path reaches
36.87 GB/s, 81.6% of P2P.

| Drives | I/O size | Bounce buffer | CPU-initiated P2P | GPU-initiated | Bounce / P2P |
| ------ | -------- | ------------- | ----------------- | ------------- | ------------ |
| 1      | 512 B    | 0.17          | 1.97              | 1.97          | 8.5%         |
| 1      | 4 KiB    | 1.36          | 14.02             | 14.13         | 9.7%         |
| 1      | 16 KiB   | 5.61          | 14.15             | 14.20         | 39.6%        |
| 1      | 128 KiB  | 14.26         | 14.27             | 14.27         | 100.0%       |
| 16     | 512 B    | 0.26          | 31.59             | 31.59         | 0.8%         |
| 16     | 4 KiB    | 1.92          | 45.18             | 44.70         | 4.3%         |
| 16     | 16 KiB   | 6.56          | 45.17             | 44.85         | 14.5%        |
| 16     | 128 KiB  | 28.26         | 45.18             | 45.09         | 62.6%        |
| 16     | 256 KiB  | 36.87         | 45.18             | 45.11         | 81.6%        |

The table gives the bandwidth in GB/s.

The direct paths stop at the GPU's link. On sixteen drives, CPU-initiated P2P
levels off at 45.18 GB/s from 2 KiB, the rate at which the {ref}`PCIe bandwidth
saturation experiment <sec-experiments-pcie-bandwidth>` found the link to
saturate.
GPU-initiated I/O stays within 1.1% of it from 4 KiB. At 512 B both complete
61.69 M IOPS, the 3.85 M IOPS of one drive sixteen times over.

The bounce buffer stops at the copy. Up to 32 KiB, ``htod-roofline`` completes
0.35 to 0.37 M copies per second whatever their size, so small copies move
little data. It reaches 1.51 GB/s with 4 KiB copies and 38.25 GB/s with 256 KiB
copies. The bounce path on sixteen drives stays within 3.6% of that curve
from 32 KiB, and more CPU threads do not lift it.

| CPU threads | 4 KiB, GB/s | 4 KiB, M IOPS | 128 KiB, GB/s |
| ----------- | ----------- | ------------- | ------------- |
| 1           | 1.35        | 0.33          | 28.40         |
| 2           | 1.42        | 0.35          | 28.30         |
| 4           | 1.94        | 0.47          | 28.32         |
| 8           | 1.90        | 0.46          | 28.46         |
| 16          | 1.91        | 0.47          | 28.38         |

At 4 KiB, going from one thread to four raises the bandwidth from 1.35 to
1.94 GB/s, and eight and sixteen threads add nothing. At 128 KiB the bandwidth
is the same at every thread count.

On one drive the bounce path keeps up only with large I/O. The direct paths
reach the drive's limit of about 14.2 GB/s from 4 KiB, and the bounce path from
64 KiB, where the drive completes few enough I/Os for the copy to keep pace.

### Datasets

```{figure} /bounce-overhead-filperf.png
:alt: Dataset loading bandwidth by I/O size, for the bounce buffer, CPU-initiated P2P and GPU-initiated I/O
:width: 700px
:align: center

Bandwidth of loading each dataset into GPU memory with filperf through AiSIO,
from one drive, by the I/O size filperf reads with.
```

Loading a dataset shows the same penalty end to end. From 16 KiB,
CPU-initiated P2P loads every dataset at the rate of the drive, 13.40 to
14.18 GB/s, and GPU-initiated I/O stays within 6.8% of it. The bounce buffer
loads imagenetish at 4.32 GB/s at 128 KiB, 32.3% of P2P, and tiktokish and
filesize8gib at 6.22 and 6.25 GB/s, 44.1%. Its bandwidth is flat from 16 KiB
on.

| Dataset      | I/O size | Bounce buffer | CPU-initiated P2P | GPU-initiated | Bounce / P2P |
| ------------ | -------- | ------------- | ----------------- | ------------- | ------------ |
| imagenetish  | 4 KiB    | 3.13          | 6.10              | 11.96         | 51.3%        |
| imagenetish  | 128 KiB  | 4.32          | 13.40             | 13.14         | 32.3%        |
| tiktokish    | 4 KiB    | 5.16          | 9.53              | 13.28         | 54.2%        |
| tiktokish    | 128 KiB  | 6.22          | 14.09             | 14.00         | 44.1%        |
| filesize8gib | 4 KiB    | 5.21          | 9.67              | 13.28         | 53.8%        |
| filesize8gib | 128 KiB  | 6.25          | 14.18             | 14.15         | 44.1%        |

The table gives the bandwidth in GB/s.

FIL copies a batch to the GPU only after it has read the whole batch, one
synchronous copy per file, so the copies and the reads do not overlap. On the
same drive at 128 KiB, the bounce path of xnvmeperf keeps pace with the drive,
because it copies one I/O while it reads the next. Without that overlap the
bounce buffer costs more than half the bandwidth of tiktokish and
filesize8gib, and two thirds of the bandwidth of imagenetish, whose files of 75
to 150 KB make for many small copies.

At 4 KiB the CPU-initiated paths load more slowly, and GPU-initiated I/O is the
fastest path for every dataset.

The standard deviation of the bandwidth across the three repeats is at most
2.1% of the mean. Every run completed all of its I/O without a failed command,
which the workflow checks.

## Summary

The direct paths into GPU memory are limited by the GPU's link. The bounce
buffer is limited by the host-to-device copy, which more CPU threads do not
speed up. It delivers 4.3% of the bandwidth of P2P at 4 KiB and 81.6% at
256 KiB. A data loader that copies each batch after reading it, as FIL does,
loses between 46% and 68% of the bandwidth of P2P on a single drive.
AiSIO's CPU-initiated P2P and GPU-initiated I/O remove the copy from the path,
and the experiments that follow characterize them.
