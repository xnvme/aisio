<!--
SPDX-FileCopyrightText: Samsung Electronics Co., Ltd

SPDX-License-Identifier: BSD-3-Clause
-->

# Experiments

This section presents the experiments conducted to evaluate AiSIO.
The first experiment is the motivation. It measures what a bounce buffer in host
memory costs against the direct paths into GPU memory that AiSIO provides. The
experiments after it build on each other. The first of them establishes the
CPU-initiated IOPS ceiling and the optimal system configuration. The second
quantifies the software abstraction overhead at each layer of the CPU-initiated
I/O stack and shows how much of that overhead the uPCIe path eliminates. The
third identifies where the I/O size crosses from IOPS-bound to bandwidth-bound
operation. The next two examine device-initiated I/O, first varying I/O size to
find the saturation boundary, then varying queue depth and queue count to find
the combination that reaches device saturation. The last measures what turning
the IOMMU on costs CPU-initiated I/O, with the data buffers in host memory and
in GPU memory.

```{toctree}
:maxdepth: 1
bounce_overhead
cpu_initiated
tool_comparison
pcie_saturation
device_initiated_iosize
device_initiated_qdepth
iommu_overhead
```
