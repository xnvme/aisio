<!--
SPDX-FileCopyrightText: Samsung Electronics Co., Ltd

SPDX-License-Identifier: BSD-3-Clause
-->

# Future Work

The work presented here is limited in scope to locally-attached NVMe storage,
leaving remote and disaggregated storage as an open direction. The following
sections describe the most significant areas of future work along this
dimension and others.

## Kernel Integration and Upstream Components

The dma-buf importer, which imports arbitrary dma-buf file descriptors and
exposes physical address mappings to user space, is currently maintained as an
out-of-tree kernel module. Upstreaming this interface, or contributing an
equivalent mechanism through a suitable kernel subsystem, would remove the
requirement to install and maintain it per system, and allow the user space
P2P path to be exercised on stock production systems.

The Linux kernel's io_uring and dma-buf integration for CPU-initiated P2P I/O
is under active development in mainline. As this path stabilizes, a direct
comparison between the kernel-managed and user space managed P2P architectures
described in Section {ref}`sec-architecture` becomes possible on identical
hardware — an evaluation that would clarify the performance and operational
trade-offs between the two approaches.

(sec-future-dmabuf-revoke)=
## Revoking Exported Device Memory

P2P I/O into GPU memory needs the GPU memory as a dma-buf, which the NVMe
controller's DMA mapping is made from. The vendor's kernel driver exports
it, as with CUDA and HIP today. When the GPU is driven from user space
through vfio-pci instead, the user-space driver exports a range of the GPU's
BAR with vfio-pci's `VFIO_DEVICE_FEATURE_DMA_BUF`, which Linux has since
version 6.19. A user-space driver that serves several clients from one GPU
allocates device memory for each client and exports a client's memory on
request.

A dma-buf can outlive the memory it was exported from. The client can pass
the file descriptor on, and an importer can hold the dma-buf after the
client frees the memory or exits. The driver cannot see when the last copy
of the dma-buf is closed. If the driver gave the same memory to another
client, whoever still holds the old dma-buf could read and write that
client's memory. To keep clients apart, the driver has to revoke the
dma-buf before it reuses the memory.

### What Linux supports today

Linux cannot revoke a single dma-buf of vfio-pci. vfio-pci revokes the
dma-bufs of a device only all at once: when the device's memory decoding is
turned off, for a reset, and in a low power state. After a reset with
`VFIO_DEVICE_RESET`, vfio-pci restores the device's dma-bufs, so a reset does
not end an old one. Only the close of the vfio device ends them for good.
Since Linux 7.1, vfio-pci fails the attach of an importer that cannot handle a
revocation in bounded time {cite}`dmabuf-revoke`, so every importer of a
vfio-pci dma-buf already supports revocation. This report read the
vfio-pci code of Linux 7.4-rc7 for the statements in this paragraph.

What a driver can do today is keep memory that a client ever exported out
of its allocator:

* The memory does not return to the allocator when the client frees it or
  exits, but only when the driver closes the device.
* The memory stays charged to the quota of the user whose client exported
  it. A client that allocates, exports and frees in a loop then exhausts
  only its own user's quota, and cannot take memory from other users.
* A driver that lets clients export gives its users quotas that together do
  not exceed the device's memory.

The cost is device memory that stays unused from the free until the driver
closes the device.

### What is proposed

The patch series "vfio/pci: Add mmap() for DMABUFs" {cite}`vfio-dmabuf-mmap`
adds the missing interface. Its last patch adds the VFIO device feature
`VFIO_DEVICE_FEATURE_DMA_BUF_REVOKE`, which takes the file descriptor of a
dma-buf exported from the same device. After it succeeds, vfio-pci fails
every later `mmap()`, map and attach of that dma-buf, and a reset does not
restore it. Version 8 of the series was posted on 6 October 2026 and had no
Reviewed-by or Acked-by tags. It is not in Linux 7.4-rc7, nor in the VFIO
tree's `next` branch as of 10 December 2026. With that feature, a driver
revokes an exported dma-buf when the client frees the memory, waits until
the importers have detached, and returns the memory to its allocator.
Keeping exported memory out of the allocator then remains necessary only on
kernels without the feature.

## Broader Accelerator Support

Device-initiated I/O is developed and validated against NVIDIA GPUs, using CUDA
for device memory allocation and dma-buf export. The I/O path itself is built on
xNVMe, uPCIe, and dma-buf, which operate on any dma-buf exporter, so it is not
NVIDIA-specific. AMD GPUs are supported for CPU-initiated P2P I/O through
xNVMe's ``upcie-hip`` backend, which allocates device memory with `hipMalloc`
and exports it as dma-buf with `hipMemGetHandleForAddressRange`.
Device-initiated I/O on AMD GPUs requires porting the device-resident NVMe
driver from CUDA to HIP.

## Multi-Accelerator Topologies

While multi-accelerator support is a goal of this work, only
single-accelerator configurations have been targeted so far. Achieving
multi-accelerator support requires accounting for PCIe topology effects on P2P
transfer latency and bandwidth, and managing concurrent access to shared
namespaces from multiple devices within the HOMI control plane.

## Remote Storage and RDMA

The current work is scoped to locally-attached NVMe storage. Extending AiSIO
to remote storage is an open direction, with two distinct approaches under
consideration. The first is NVMe-oF, carrying NVMe commands over
RDMA-capable transports such as RoCE or InfiniBand, which preserves the
block-level access model of the locally-attached case. The second is pNFS,
which exposes distributed storage while preserving file system semantics at
the protocol level. In both cases, the goal is to maintain the core
properties of the AiSIO architecture — P2P data movement directly into
accelerator memory and device-initiated I/O — while operating against remote
targets.

## Evaluating Device-Initiated Paths

Initial benchmarking of device-initiated I/O is in place: xnvmeperf's
``cuda-run`` subcommand drives NVMe I/O entirely from CUDA kernels, and I/O size
scaling and queue depth scaling experiments are complete. FIL's ``aisio-gpu``
backend carries device-initiated I/O to file-based workloads, and exercises
the full AiSIO stack end-to-end. The host translates file offsets to blocks
through XAL, and the GPU submits the resulting commands. The
``bench_aisio`` workflow already runs it. The next step is an experiment that
reports performance on that path.

(sec-future-report)=
## This Report

This report is outdated and is being reworked to match the software it
describes. Until that lands, these shortcomings are known:

* None of the experiments exercise HOMI, so their results say nothing about
  I/O served through it.
* The architecture diagrams are outdated and use names the components no
  longer have, among them homid, sil and udma-buf.
* The experimental framework names an IOMMU physical-address mapper, shipped
  in uPCIe's experimental modules, without describing it.

The rework will bring the text, names and figures in line with the current
components, rerun the experiments through HOMI so the results describe the
stack as it is built, and add `tasks/bench_io_modes.yaml`, which already does,
as an experiment of its own.
