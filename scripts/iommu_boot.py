# SPDX-FileCopyrightText: Samsung Electronics Co., Ltd
#
# SPDX-License-Identifier: BSD-3-Clause

"""
Configure and verify IOMMU boot mode
====================================

Sets the IOMMU mode of the next boot on the CIJOE target, regenerates the boot
loader config, and verifies the active boot mode after reboot. The mode goes
into `/etc/default/grub.d/zz-aisio-iommu.cfg` when the target has
`/etc/default/grub.d`, and into `/etc/default/grub` otherwise.
"""

import errno
import logging as log
import shlex
from argparse import ArgumentParser
from pathlib import Path

from cijoe.core.resources import get_resources

from iommu_common import (
    IOMMU_SYSFS,
    check_vfio_kernel,
    cmdline_has_iommu_off,
    iommu_units,
)

GRUB_UPDATE_REMOTE = "/tmp/aisio-iommu-grub-update.py"
GRUB_UPDATE_RESOURCE = "iommu_grub_update"
# Where auxiliary/iommu_grub_update.py sets the mode on a host with grub.d
GRUB_DROPIN = "/etc/default/grub.d/zz-aisio-iommu.cfg"


def add_args(parser: ArgumentParser):
    parser.add_argument(
        "--mode",
        choices=["check-kernel", "set-off", "set-on", "verify-off", "verify-on"],
        required=True,
    )


def quote_shell_arg(value):
    """Return a shell-quoted string for remote command construction."""
    return shlex.quote(str(value))


def conf(cijoe, key, default=None):
    return cijoe.getconf(f"iommu_overhead.{key}", default)


def iommu_strict(cijoe):
    """Whether the IOMMU-on boot adds iommu.strict=1 for DMA API devices."""
    return bool(conf(cijoe, "iommu_strict", False))


def artifacts_path(args):
    path = Path(args.output) / "artifacts" / "iommu-overhead"
    path.mkdir(parents=True, exist_ok=True)
    return path


def read_target_file(cijoe, path):
    err, state = cijoe.run(f"cat {quote_shell_arg(path)}")
    if err:
        return err, None
    return 0, state.output()


def save_grub_dropin(cijoe, path):
    """Save the AiSIO grub.d file to path, if the target has one."""
    if cijoe.run(f"test -f {quote_shell_arg(GRUB_DROPIN)}")[0]:
        return 0
    err, text = read_target_file(cijoe, GRUB_DROPIN)
    if err:
        log.error(f"Failed reading {GRUB_DROPIN}: {err}")
        return err
    path.write_text(text)
    return 0


def detect_grub_update_command(cijoe):
    """Return the distro-appropriate command to regenerate grub config."""
    err, _ = cijoe.run("command -v update-grub")
    if not err:
        return "update-grub"
    err, _ = cijoe.run("command -v grub2-mkconfig")
    if not err:
        return "grub2-mkconfig -o /boot/grub2/grub.cfg"
    return None


def upload_grub_update_script(cijoe):
    if not (
        script := get_resources().get("auxiliary", {}).get(GRUB_UPDATE_RESOURCE, {})
    ):
        log.error("Failed retrieving the grub update script from auxiliary files")
        return errno.ENOENT

    cijoe.run(f"rm -f {quote_shell_arg(GRUB_UPDATE_REMOTE)}")

    if not cijoe.put(script.path, GRUB_UPDATE_REMOTE):
        log.error("Failed transferring grub update script from initiator to target")
        return errno.EIO

    return 0


def set_mode(args, cijoe, mode):
    artifacts = artifacts_path(args)
    err, before = read_target_file(cijoe, "/etc/default/grub")
    if err:
        log.error(f"Failed reading /etc/default/grub: {err}")
        return err
    if before is not None:
        (artifacts / f"grub-before-{mode}.txt").write_text(before)
    err = save_grub_dropin(cijoe, artifacts / f"grub-dropin-before-{mode}.txt")
    if err:
        return err

    grub_update = detect_grub_update_command(cijoe)
    if grub_update is None:
        log.error("No update-grub or grub2-mkconfig found on target")
        return errno.ENOENT

    err = upload_grub_update_script(cijoe)
    if err:
        log.error("Failed transferring grub update script")
        return err

    strict_arg = "1" if mode == "on" and iommu_strict(cijoe) else "0"
    cmd = (
        f"python3 {quote_shell_arg(GRUB_UPDATE_REMOTE)} "
        f"{quote_shell_arg(mode)} {strict_arg} && {grub_update}"
    )
    err, state = cijoe.run(cmd)
    (artifacts / f"update-grub-{mode}.txt").write_text(state.output())
    if err:
        tail = "\n".join(state.output().strip().splitlines()[-10:])
        log.error(f"Failed updating grub for IOMMU {mode}:\n{tail}")
        return err

    err, after = read_target_file(cijoe, "/etc/default/grub")
    if err:
        log.error(f"Failed reading /etc/default/grub: {err}")
        return err
    if after is not None:
        (artifacts / f"grub-after-{mode}.txt").write_text(after)

    return save_grub_dropin(cijoe, artifacts / f"grub-dropin-after-{mode}.txt")


def verify_mode(args, cijoe, mode):
    artifacts = artifacts_path(args)

    err, cmdline_state = cijoe.run("cat /proc/cmdline")
    if err:
        log.error(f"Failed reading /proc/cmdline: {cmdline_state.output().strip()}")
        return err
    cmdline = cmdline_state.output()

    units = iommu_units(cijoe)

    (artifacts / f"iommu-verify-{mode}.txt").write_text(
        f"=== /proc/cmdline ===\n{cmdline}\n=== {IOMMU_SYSFS} ===\n{units}\n"
    )

    off_in_cmdline = cmdline_has_iommu_off(cmdline)

    if (mode == "off") != off_in_cmdline:
        log.error(f"Expected IOMMU-{mode}, but /proc/cmdline shows the opposite")
        return errno.EINVAL

    # The same test the benchmark step applies, so the two cannot disagree.
    if (mode == "on") != bool(units):
        log.error(f"Expected IOMMU-{mode}, but {IOMMU_SYSFS} shows the opposite")
        return errno.EINVAL

    if mode == "on" and iommu_strict(cijoe) and "iommu.strict=1" not in cmdline:
        log.error(
            "Expected a strict IOMMU boot, but /proc/cmdline has no "
            "iommu.strict=1 token"
        )
        return errno.EINVAL

    # vfio devices still translate under iommu=pt, so this is worth a note but
    # not a refusal.
    if mode == "on" and "iommu=pt" in cmdline.split():
        log.warning(
            "/proc/cmdline has iommu=pt, so devices on the kernel DMA API bypass "
            "the IOMMU in this boot"
        )

    return 0


def main(args, cijoe):
    # Runs before the first grub edit, so an unsupported kernel costs no reboot.
    if args.mode == "check-kernel":
        return check_vfio_kernel(cijoe)
    if args.mode == "set-off":
        return set_mode(args, cijoe, "off")
    if args.mode == "set-on":
        return set_mode(args, cijoe, "on")
    if args.mode == "verify-off":
        return verify_mode(args, cijoe, "off")
    if args.mode == "verify-on":
        return verify_mode(args, cijoe, "on")
    return errno.EINVAL
