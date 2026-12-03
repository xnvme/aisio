# SPDX-FileCopyrightText: Samsung Electronics Co., Ltd
#
# SPDX-License-Identifier: BSD-3-Clause

"""
Put the GPU in an identity IOMMU domain
=======================================

GPU-initiated I/O has the GPU write the doorbells of the NVMe drives. Behind a
translating IOMMU, xNVMe declines it for a drive whose doorbells collide with
addresses the GPU driver holds, and an identity domain avoids the collision.
The xNVMe documentation explains this under "GPU IOMMU domain":
https://xnvme.io/background/backends/upcie/cuda.html#sec-backends-upcie-cuda-gpu-domain

For the GPU at 'gpu_bdf', this sets the type of its IOMMU group to identity, as
described there under "Fixing it without a reboot". It stops the services in
'services' that hold the GPU, unbinds the GPU from the nvidia driver, changes
the type, binds the GPU again and starts the services that were running, also
when changing the type fails. It refuses when the group holds any other device
or something else still holds the GPU. The type lasts until the next boot. A
GPU already in an identity domain is left alone.

Retargetable: True
------------------
"""

import logging as log
from argparse import ArgumentParser


def add_args(parser: ArgumentParser):
    parser.add_argument("--gpu_bdf", type=str, required=True)
    parser.add_argument(
        "--services",
        type=str,
        nargs="*",
        default=["nvidia-persistenced", "nvidia-dcgm"],
    )


def run(cijoe, cmd):
    err, state = cijoe.run(cmd)
    return err, state.output().strip().splitlines()


def switch(cijoe, gpu_bdf, group):
    """Unbind the GPU, set its group's type and bind it again; the GPU is bound
    again also when setting the type fails"""

    # fuser exits 0 when a process has one of the files open, 1 when none has
    err, _ = run(cijoe, "fuser -s /dev/nvidia*")
    if err not in (0, 1):
        log.error(f"Failed: fuser; err({err})")
        return err
    if not err:
        _, lines = run(cijoe, "fuser -v /dev/nvidia* 2>&1")
        log.error(f"Failed: the GPU is still held: {lines}")
        return 1

    driver = "/sys/bus/pci/drivers/nvidia"
    err, _ = run(cijoe, f"echo {gpu_bdf} > {driver}/unbind")
    if err:
        log.error(f"Failed: unbinding {gpu_bdf} from nvidia")
        return err

    err_type, _ = run(cijoe, f"echo identity > {group}/type")
    if err_type:
        log.error(f"Failed: setting {group}/type to identity")

    err, _ = run(cijoe, f"echo {gpu_bdf} > {driver}/bind")
    if err:
        log.error(f"Failed: binding {gpu_bdf} to nvidia again")

    return err_type or err


def main(args, cijoe):
    dev = f"/sys/bus/pci/devices/{args.gpu_bdf}"
    err, lines = run(cijoe, f"basename $(readlink {dev}/iommu_group)")
    if err or not lines:
        log.error(f"Failed: {args.gpu_bdf} has no IOMMU group")
        return err or 1
    group = f"/sys/kernel/iommu_groups/{lines[-1]}"

    err, lines = run(cijoe, f"ls {group}/devices")
    if err or lines != [args.gpu_bdf]:
        log.error(f"Failed: the IOMMU group of {args.gpu_bdf} holds {lines}")
        return err or 1

    err, lines = run(cijoe, f"cat {group}/type")
    if err:
        return err
    if lines[-1:] == ["identity"]:
        log.info(f"{args.gpu_bdf} is already in an identity domain")
        return 0

    running = []
    for service in args.services:
        err, _ = run(cijoe, f"systemctl is-active --quiet {service}")
        if not err:
            running.append(service)
    if running:
        err, _ = run(cijoe, f"systemctl stop {' '.join(running)}")
        if err:
            return err

    err = switch(cijoe, args.gpu_bdf, group)
    if running:
        run(cijoe, f"systemctl start {' '.join(running)}")
    if err:
        return err

    err, lines = run(cijoe, f"cat {group}/type; nvidia-smi -L")
    if err or lines[:1] != ["identity"]:
        log.error(f"Failed: {group}/type reads {lines}")
        return err or 1

    return 0
