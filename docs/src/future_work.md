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

(sec-future-iommufd-map-file)=
## Mapping dma-bufs into an IOMMU with IOMMU_IOAS_MAP_FILE

A user-space NVMe driver on vfio-pci and iommufd maps the memory that the
controller accesses by DMA into an I/O address space (IOAS) of iommufd.
`IOMMU_IOAS_MAP` takes a virtual address of the process and pins the pages
behind it. Before Linux 6.19, iommufd had no way to map memory of another
PCIe device for P2P DMA. The help text of the kernel option
`IOMMUFD_VFIO_CONTAINER` lists "peer-to-peer DMA mapping" among the features
that iommufd lacks compared with the VFIO type1 container.

xNVMe's upcie backend tries `IOMMU_IOAS_MAP_FILE` first for CUDA and HIP
memory. Linux returns an error for those dma-bufs, as described below, so the
backend falls back to one of uPCIe's two out-of-tree modules. With the IOMMU
off or in identity mode, the dma-buf importer described in "Device Memory
Physical Address Resolution via dma-buf Import" resolves the physical
addresses of GPU memory. With an IOMMU that translates, the module
iommu-map-pa inserts those addresses into the IOMMU domain of the NVMe
controller, a domain that vfio-pci and iommufd own. uPCIe's documentation of
iommu-map-pa states that this is a proof of concept and not a safe interface,
since the mappings bypass the locking and accounting of vfio and iommufd.

### What Linux supports

Linux 6.13 added `IOMMU_IOAS_MAP_FILE` {cite}`iommufd-map-file`. It maps a
range of a file, given by a file descriptor, an offset and a length, instead
of a virtual address. In Linux 6.13 the file is a memfd, whose folios iommufd
pins with `memfd_pin_folios()`.

Linux 6.19 extended `IOMMU_IOAS_MAP_FILE` to dma-bufs, in the same release
that added `VFIO_DEVICE_FEATURE_DMA_BUF` to vfio-pci. When the file
descriptor is a dma-buf, iommufd attaches to it as a dynamic importer, pins
it, and maps the physical range of the buffer into the IOAS. A process that
owns both an NVMe controller and a GPU through vfio-pci can then export a
range of the GPU's BAR as a dma-buf and map it into the IOAS of the NVMe
controller, and the controller transfers data to and from the GPU's memory
through the IOMMU without an out-of-tree module. iommufd handles a
revocation: when vfio-pci revokes the dma-buf, iommufd removes its mappings
from the IOMMU page tables. iommufd is therefore one of the revocable
importers that vfio-pci requires since Linux 7.1.

### Current limitations

This report read the iommufd and vfio-pci code of Linux 7.4-rc7 for the
following limitations.

* vfio-pci is the only exporter that iommufd accepts. iommufd gets the
  physical address of the buffer from vfio-pci's
  `vfio_pci_dma_buf_iommufd_map()`, which returns `-EOPNOTSUPP` for a dma-buf
  of any other exporter. A dma-buf that a GPU's kernel driver exports, such
  as one from `cuMemGetHandleForAddressRange` or
  `hipMemGetHandleForAddressRange`, cannot be mapped. The GPU has to be
  driven from user space through vfio-pci, so the CUDA and HIP flows of this
  report are not covered.
* The dma-buf has to consist of a single physical range.
  `vfio_pci_dma_buf_iommufd_map()` returns `-EOPNOTSUPP` for a dma-buf with
  more than one range.
* A single dma-buf cannot be revoked, as described in
  {ref}`sec-future-dmabuf-revoke`, so iommufd removes its mappings only when
  vfio-pci revokes every dma-buf of the device.

### What is proposed

Two patch series change how iommufd imports dma-bufs. Neither is in Linux
7.4-rc7.

The series "Add DMA-buf mapping types and convert vfio/iommufd to use them"
{cite}`dmabuf-map-types` was posted as an RFC of 26 patches in February
2026. It defines mapping types that an exporter offers and an importer
selects, and moved iommufd from the call into vfio-pci to a type for a list
of physical addresses, with a patch for dma-bufs of several ranges. Version
3 of the series, posted in November 2026, dropped that type and its vfio
and iommufd users, and lists a type for iommufd as future work.

The series "dma-buf: Introduce dma_shared_buf and dma_addr_list to replace
sg_table" {cite}`dmabuf-shared-buf` was posted as version 1 of 17 patches on
11 December 2026, and describes itself as a rework of the mapping types
series. It replaces `vfio_pci_dma_buf_iommufd_map()` with
`dma_buf_map_shared_buf()`, which any exporter can implement with the
`dma_shared_buf` helpers, and maps dma-bufs of several ranges. Its patches
convert the dma-buf export of vfio-pci, RDMA and the Xe GPU driver to these
helpers; amdgpu's dma-buf export is not among them, and NVIDIA's GPU driver
is not in the kernel tree. With this series as posted, dma-bufs from CUDA
and HIP would still not map through `IOMMU_IOAS_MAP_FILE`.

(sec-future-io-uring-dmabuf)=
## Registering dma-bufs with io_uring

The routes above give a user-space NVMe driver access to GPU memory. Linux 7.4
adds a route through the kernel's NVMe driver {cite}`io-uring-dmabuf`. A
process registers a dma-buf with an io_uring instance as a fixed buffer, with
`IORING_REGISTER_BUFFERS_UPDATE`, the descriptor type `IO_REGBUF_TYPE_DMABUF`,
the dma-buf's file descriptor and the file descriptor of the block device that
the I/O targets. The nvme-pci driver attaches to the dma-buf for the
controller. The fixed-buffer read and write operations of io_uring then
transfer data between the namespace and the dma-buf, without a bounce buffer
in host memory. The series is merged in Linux 7.4-rc7. xNVMe's
`io_uring_dmabuf` backend registers CUDA and HIP memory this way; liburing has
no release with the interface yet, so xNVMe defines the descriptor itself.

### What it supports

The nvme-pci driver accepts a dma-buf of any exporter that maps it for the
controller: it attaches with `allow_peer2peer` set, reads the DMA addresses
from the exporter's scatterlist, and does not check which driver exported
the dma-buf. A dma-buf from `cuMemGetHandleForAddressRange` or
`hipMemGetHandleForAddressRange`, for which `IOMMU_IOAS_MAP_FILE` returns an
error, can therefore be registered. The nvme-pci driver attaches as a
dynamic importer that handles a revocation of the dma-buf, so vfio-pci
accepts it as an importer since Linux 7.1.

### Current limitations

This report read the io_uring, block and nvme-pci code of Linux 7.4-rc7 for
the following limitations.

* The I/O targets a block device opened with `O_DIRECT`, through the
  kernel's NVMe driver. A user-space NVMe driver, such as one on vfio-pci,
  does not use this route.
* Only the fixed-buffer read and write operations accept a dma-buf
  buffer. NVMe passthrough through `IORING_OP_URING_CMD` does not.
* The dma-buf is at most 4 GiB (`UINT_MAX` bytes), a multiple of 4 KiB in
  size, and every range of its scatterlist is aligned to 4 KiB.
* When the IOMMU translates for the controller, xNVMe's backend adds the
  dma-buf's physical addresses to the controller's IOMMU domain with the
  out-of-tree iommu-map-pa module, at IOVAs equal to the physical addresses.
  xNVMe's source states that the kernel hands the controller the physical
  addresses of the dma-buf. This report has not determined whether the
  exporter or the kernel is the cause.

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
