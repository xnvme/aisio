#!/usr/bin/env python3
# SPDX-FileCopyrightText: Samsung Electronics Co., Ltd
#
# SPDX-License-Identifier: BSD-3-Clause

"""
Write the IOMMU boot mode of the IOMMU overhead benchmark into the grub
defaults. It goes into /etc/default/grub.d/zz-aisio-iommu.cfg when the host has
/etc/default/grub.d, and into /etc/default/grub otherwise.
"""

import re
import sys
from pathlib import Path

mode = sys.argv[1]
if mode not in ("on", "off"):
    raise SystemExit(f"unsupported mode: {mode}")

# Strict invalidation only means anything on an IOMMU-on boot; the caller passes
# "0" for the off boot regardless of how the benchmark is configured.
iommu_strict = bool(int(sys.argv[2])) if len(sys.argv) > 2 else False

grub = Path("/etc/default/grub")
backup = Path("/etc/default/grub.aisio-iommu-overhead.bak")
# Sourced after /etc/default/grub and after every other file beside it, so a
# file there that sets GRUB_CMDLINE_LINUX_DEFAULT outright, as Ubuntu's cloud
# images do, cannot drop the tokens. Only Debian's grub-mkconfig reads it.
dropin_dir = Path("/etc/default/grub.d")
dropin = dropin_dir / "zz-aisio-iommu.cfg"
text = grub.read_text()
if not backup.exists():
    backup.write_text(text)

cpuinfo = Path("/proc/cpuinfo").read_text(errors="ignore").lower()
vendor = "amd" if "authenticamd" in cpuinfo else "intel"
token = f"{vendor}_iommu={mode}"

DROP_TOKENS = {
    "intel_iommu=off",
    "amd_iommu=off",
    "iommu=off",
    "iommu=pt",
    "intel_iommu=on",
    "amd_iommu=on",
    "iommu.strict=0",
    "iommu.strict=1",
}


def tokens_for_mode():
    out = [token]
    if mode == "on" and iommu_strict:
        out.append("iommu.strict=1")
    return out


def update_value(match):
    value = match.group("value").strip()
    tokens = [t for t in value.split() if t not in DROP_TOKENS]
    tokens.extend(tokens_for_mode())
    return 'GRUB_CMDLINE_LINUX_DEFAULT="' + " ".join(tokens) + '"'


updated, count = re.subn(
    r'^GRUB_CMDLINE_LINUX_DEFAULT="(?P<value>[^"]*)"',
    update_value,
    text,
    count=1,
    flags=re.MULTILINE,
)
if count == 0:
    updated = (
        text.rstrip()
        + '\nGRUB_CMDLINE_LINUX_DEFAULT="'
        + " ".join(tokens_for_mode())
        + '"\n'
    )


def dropin_text():
    """
    A grub.d snippet that replaces every IOMMU token on the command line
    with this boot's, so the kernel gets exactly one setting. Padding and a
    second pass make sed match whole and adjacent tokens.
    """
    strip = "; ".join(
        "s/ " + re.escape(t).replace("\\=", "=") + " / /g" for t in sorted(DROP_TOKENS)
    )
    tidy = "s/  */ /g; s/^ //; s/ $//"

    def stripped(var):
        return (
            f'{var}="$(printf \' %s \' "${{{var}:-}}" | '
            f'sed -e "$_aisio_strip" -e "$_aisio_strip" -e \'{tidy}\')"'
        )

    return "\n".join(
        [
            "# Written by AiSIO; delete it to undo",
            f"_aisio_strip='{strip}'",
            stripped("GRUB_CMDLINE_LINUX"),
            stripped("GRUB_CMDLINE_LINUX_DEFAULT"),
            'GRUB_CMDLINE_LINUX_DEFAULT="${GRUB_CMDLINE_LINUX_DEFAULT:+'
            "${GRUB_CMDLINE_LINUX_DEFAULT} }" + " ".join(tokens_for_mode()) + '"',
            "unset _aisio_strip",
            "",
        ]
    )


if dropin_dir.is_dir():
    dropin.write_text(dropin_text())
else:
    grub.write_text(updated)
