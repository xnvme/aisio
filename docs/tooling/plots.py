# SPDX-FileCopyrightText: Samsung Electronics Co., Ltd
#
# SPDX-License-Identifier: BSD-3-Clause

import json
import re
import tarfile
import tempfile
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import yaml
from matplotlib.colors import to_rgb
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
from matplotlib.ticker import FuncFormatter, LogLocator, NullLocator, ScalarFormatter


@contextmanager
def artifacts_from_archive(archive: Path):
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        with tarfile.open(archive) as tar:
            tar.extractall(tmp)
        artifacts = next(tmp.rglob("artifacts"))
        yield artifacts


COLOR_SCHEME = ["#2171b5", "#6baed6", "#9ecae1", "#fb6a4a", "#fcae91", "#ba381a"]
# A point carries its value when it stands this far clear of the last one
# labelled, as a share of that reading.
POINT_LABEL_STEP = 0.15
LABEL_PP = {
    "spdk_bdevperf": "bdevperf (SPDK)",
    "spdk_nvme_perf": "nvmeperf (SPDK)",
    "xnvmeperf_spdk": "xnvmeperf (SPDK)",
    "xnvmeperf_upcie": "xnvmeperf (uPCIe, CPU-initiated)",
    "xnvmeperf_upcie_cuda": "xnvmeperf (uPCIe, P2P)",
    "xnvmeperf_cuda": "xnvmeperf (uPCIe, dev-initiated)",
}

plt.rcParams.update(
    {
        "font.family": "sans-serif",
        "font.sans-serif": [
            "Inter",
            "Helvetica Neue",
            "Helvetica",
            "Arial",
            "DejaVu Sans",
        ],
        "axes.spines.top": False,
        "axes.spines.right": False,
    }
)


def mathtt(s: str):
    """Replace backticks with the latex version of monospace formatting"""
    parts = s.split("`")
    if len(parts) % 2 != 1:
        # An odd number of backticks leaves a span unclosed, so keep the text as is.
        return s

    out = [parts[0]]
    for idx in range(1, len(parts)):
        if idx % 2 == 1:
            # Mathtext sets "-" as a minus sign, so each hyphen is left as plain
            # text between two monospace spans.
            chunks = [chunk.replace("_", r"\_") for chunk in parts[idx].split("-")]
            out.append("-".join(rf"$\mathtt{{{chunk}}}$" for chunk in chunks))
        else:
            out.append(parts[idx])
    return "".join(out)


def fit_to_width(fig, text, max_frac=0.98, min_size=8):
    """Shrink a figure-level text until it fits across the canvas."""
    limit = max_frac * fig.get_size_inches()[0] * fig.dpi
    renderer = fig.canvas.get_renderer()
    while (
        text.get_fontsize() > min_size
        and text.get_window_extent(renderer).width > limit
    ):
        text.set_fontsize(text.get_fontsize() - 0.5)


def setup_figure(cfg):
    labels = [LABEL_PP.get(b["label"], b["label"]) for b in cfg["bars"]]
    fig, ax = plt.subplots(figsize=(8, 5))

    # Subtle horizontal grid
    ax.yaxis.grid(True, color="#e0e0e0", linewidth=0.5, zorder=0)
    ax.set_axisbelow(True)

    ax.set_xlabel(cfg["xlabel"], fontsize=10)
    ax.set_ylabel(cfg["ylabel"], fontsize=10)
    ax.set_xticks(np.arange(len(labels)))
    ax.set_xticklabels(labels, fontsize=10)
    ax.tick_params(axis="y", labelsize=9)

    ax.set_xlim(-0.55, len(labels) - 0.45)

    title_lines = cfg["title"].strip().split("\n")
    main_title = mathtt(title_lines[0])
    subtitle = mathtt("\n".join(title_lines[1:]))

    fit_to_width(fig, fig.suptitle(main_title, fontsize=11, fontweight="bold", y=0.97))
    if subtitle.strip():
        fit_to_width(
            fig,
            fig.text(
                0.5, 0.92, subtitle, ha="center", va="top", fontsize=9, color="#555555"
            ),
        )

    if cfg.get("footnote"):
        footnote = mathtt(cfg["footnote"])
        fig.text(
            0.99,
            0.01,
            footnote,
            ha="right",
            va="bottom",
            fontsize=7,
            fontstyle="italic",
            color="#999999",
        )

    return fig, ax


def barplot_tool(artifacts, output):
    in_file = Path(artifacts) / "barplot-tool.yaml"
    out_file = Path(output) / "barplot-tool.png"

    with open(in_file) as file:
        cfg = yaml.safe_load(file)

    bars = cfg["bars"]
    tools = cfg["tools"]

    scale = 1e6

    n_tools = len(tools)
    group_width = 0.8
    bar_width = group_width / n_tools
    offsets = np.linspace(
        -group_width / 2 + bar_width / 2, group_width / 2 - bar_width / 2, n_tools
    )

    fig, ax = setup_figure(cfg)
    x = np.arange(len(bars))
    ax.set_xticks(x)

    # Bars
    for (key, label), offset, color in zip(LABEL_PP.items(), offsets, COLOR_SCHEME):
        values = np.array(
            [b[key] / scale if b.get(key) is not None else float("nan") for b in bars]
        )
        rects = ax.bar(
            x + offset,
            values,
            bar_width,
            label=label,
            color=color,
            edgecolor="none",
            zorder=3,
        )

        # Value labels on each stack segment
        for rect, val in zip(rects, values):
            if not np.isnan(val):
                ax.text(
                    rect.get_x() + rect.get_width() / 2,
                    val / 2,
                    f"{val:.1f}",
                    ha="center",
                    va="center",
                    fontsize=7,
                    color="white",
                    fontweight="bold",
                )

    ax.legend(fontsize=9, framealpha=0.9, edgecolor="#cccccc")

    plt.tight_layout()
    fig.subplots_adjust(top=0.86)
    plt.savefig(out_file, dpi=150)
    plt.close(fig)


def barplot_sat(artifacts, output, unit="GB/s"):
    in_file = Path(artifacts) / "barplot-sat.yaml"
    out_file = Path(output) / "barplot-sat.png"

    scale = 1e9 if unit == "GB/s" else 1024**3

    with open(in_file) as file:
        cfg = yaml.safe_load(file)

    cfg["ylabel"] = cfg["ylabel"].format(bw_unit=unit)
    cfg["title"] = cfg["title"].strip().format(bw_unit=unit)

    # Parse bars
    bars = cfg["bars"]
    labels = [b["label"] for b in bars]
    payload = np.array([b["payload_nbytes"] for b in bars]) / scale
    total = np.array([b["total_nbytes"] for b in bars]) / scale
    overhead = total - payload

    x = np.arange(len(labels))
    width = 0.9

    fig, ax = setup_figure(cfg)

    # Bars
    ax.bar(
        x,
        payload,
        width,
        label="NVMe Data Payload",
        color=COLOR_SCHEME[0],
        edgecolor="none",
        zorder=3,
    )
    ax.bar(
        x,
        overhead,
        width,
        bottom=payload,
        label="Observed PCIe BW",
        color=COLOR_SCHEME[1],
        edgecolor="none",
        zorder=3,
    )

    # Value labels on each stack segment
    for i in range(len(x)):
        ax.text(
            x[i],
            payload[i] / 2,
            f"{payload[i]:.1f}",
            ha="center",
            va="center",
            fontsize=13,
            color="white",
            fontweight="bold",
        )
        ax.text(
            x[i],
            payload[i] + overhead[i] / 2,
            f"{overhead[i]:.1f}",
            ha="center",
            va="center",
            fontsize=13,
            color="#08519c",
            fontweight="bold",
        )
        ax.text(
            x[i],
            total[i],
            f"{total[i]:.1f}",
            ha="center",
            va="bottom",
            fontsize=10,
            fontweight="normal",
            color="#333333",
        )

    # Rooflines
    ymax = 0
    for r in cfg.get("rooflines", []):
        val = r["value_nbytes"] / scale
        ax.axhline(
            y=val,
            color=r["color"],
            linestyle=r["style"],
            linewidth=1.5,
            label=f"{r['name']} ({val:.1f} {unit})",
            zorder=1,
        )
        ymax = max(ymax, val)
    ax.set_ylim(0, ymax * 1.20)

    # Legends
    handles, labels_ = ax.get_legend_handles_labels()
    line_labels = [r["name"] for r in cfg.get("rooflines", [])]
    line_idx = [
        i for i, l in enumerate(labels_) if any(l.startswith(n) for n in line_labels)
    ]
    stack_idx = [i for i in range(len(labels_)) if i not in line_idx]

    leg1 = ax.legend(
        [handles[i] for i in line_idx],
        [labels_[i] for i in line_idx],
        loc="upper left",
        fontsize=8,
        framealpha=0.9,
        edgecolor="#cccccc",
    )
    ax.add_artist(leg1)

    ax.legend(
        [handles[i] for i in reversed(stack_idx)],
        [labels_[i] for i in reversed(stack_idx)],
        loc="upper right",
        fontsize=8,
        framealpha=0.9,
        edgecolor="#cccccc",
    )

    plt.tight_layout()
    fig.subplots_adjust(top=0.86)
    plt.savefig(out_file, dpi=150)
    plt.close(fig)


def _sort_groups_numeric(groups):
    """Sort groups by trailing integer if every group name has one."""
    if all(re.search(r"\d+$", g) for g in groups):
        return sorted(groups, key=lambda g: int(re.search(r"(\d+)$", g).group(1)))
    return groups


def _colormap_colors(cmap, n):
    """Return n colors spread across the readable span of a colormap."""
    # A lone series has no span to spread across, so it takes the middle of the
    # ramp rather than either extreme.
    if n < 2:
        return [cmap(0.5)] * n
    return [cmap(0.1 + 0.8 * i / (n - 1)) for i in range(n)]


def _line_colors(n):
    """Return n colors: use COLOR_SCHEME for small n, plasma for larger sets."""
    if n <= len(COLOR_SCHEME):
        return COLOR_SCHEME[:n]
    return _colormap_colors(plt.cm.plasma, n)


def _fmt_bytes(val):
    n = int(val)
    if n >= 1024 * 1024:
        return f"{n // (1024 * 1024)} MiB"
    elif n >= 1024:
        return f"{n // 1024} KiB"
    return f"{n} B"


def lineplot(artifacts, output, driver, xaxis="ncpus", colormap=None):
    in_file = Path(artifacts) / f"lineplot-{driver}-{xaxis}.yaml"
    out_file = Path(output) / f"lineplot-{driver}-{xaxis}.png"

    # Archives from before a plot was introduced simply lack its YAML.
    if not in_file.exists():
        return

    with open(in_file) as file:
        cfg = yaml.safe_load(file)

    bars = cfg["bars"]
    if not bars:
        return

    rooflines = cfg.get("rooflines", [])
    if rooflines and "value_pct" in rooflines[0]:
        scale = 1
        roofline_key = "value_pct"
        roofline_label = lambda val: f"{val:.0f} %"
    elif rooflines and "value_nbytes" in rooflines[0]:
        scale = 1e9
        roofline_key = "value_nbytes"
        roofline_label = lambda val: f"{val:.1f} GB/s"
    else:
        scale = 1e6
        roofline_key = "value_iops"
        roofline_label = lambda val: f"{val:.0f}M"

    keys = dict.fromkeys(key for bar in bars for key in bar)
    groups = _sort_groups_numeric(
        [key for key in keys if key != "label" and "_std" not in key]
    )
    # Series named here are drawn against a second axis on the right, for a
    # quantity that shares the sweep but not the unit of the first.
    y2groups = [group for group in cfg.get("y2series", []) if group in groups]
    groups = [group for group in groups if group not in y2groups]
    if colormap:
        colors = _colormap_colors(plt.get_cmap(colormap), len(groups))
    else:
        colors = _line_colors(len(groups))

    fig, ax = setup_figure(cfg)

    x = np.arange(len(bars))
    ax.set_xticks(x)
    ax.set_xlim(x[0] - 0.5, x[-1] + 0.5)

    if "size" in cfg.get("xlabel", "").lower():
        try:
            ax.set_xticklabels([_fmt_bytes(b["label"]) for b in bars], fontsize=9)
        except (ValueError, TypeError):
            pass

    # The scaled readings each series draws, kept for the mark and the point
    # labels below so the figure reads one set of values in one unit.
    plotted = {}
    for group, color in zip(groups, colors):
        data = np.array([b.get(group, np.nan) for b in bars], dtype=float) / scale
        std = (
            np.array([b.get(f"{group}_std", np.nan) for b in bars], dtype=float) / scale
        )
        label = group.replace("_", " ")
        plotted[group] = data

        ax.fill_between(x, data - std, data + std, alpha=0.15, color=color)
        ax.plot(
            x, data, color=color, linewidth=2, marker="o", markersize=4, label=label
        )

    # A marked point on a series, named by the x label it sits at, so a figure
    # can carry a threshold its own y-axis does not show. A ring around the
    # point leaves the series reading as one line. A series without a mark is
    # simply left unmarked.
    marks = cfg.get("marks") or {}
    mark_points = marks.get("points") or {}
    positions = {str(b["label"]): idx for idx, b in enumerate(bars)}
    marked = False
    for group, color in zip(groups, colors):
        at = mark_points.get(group)
        if at is None:
            continue
        idx = positions.get(str(at))
        if idx is None or np.isnan(plotted[group][idx]):
            continue
        ax.plot(
            idx,
            plotted[group][idx],
            linestyle="none",
            marker="o",
            markersize=11,
            markerfacecolor="none",
            markeredgecolor=color,
            markeredgewidth=2.6,
            zorder=5,
        )
        marked = True

    # The legend names the mark once a series carries one, so a figure where no
    # series reached the reference says nothing about it.
    mark_handle = None
    if marked:
        mark_handle = Line2D(
            [],
            [],
            linestyle="none",
            marker="o",
            markersize=9,
            markerfacecolor="none",
            markeredgecolor="#666666",
            markeredgewidth=2.6,
            label=marks.get("name", "marked"),
        )

    # Values written onto the points, for a figure whose exact readings matter
    # as much as the shape it draws. A point is labelled when it says something
    # the last labelled one did not, so a flat line carries a single number and
    # a climbing one is labelled at every step it takes.
    if cfg.get("point_labels"):
        placed = defaultdict(list)
        for group, color in zip(groups, colors):
            # A number is written in a darkened cast of its series colour, which
            # keeps it readable at the light end of a palette while still
            # belonging to its line.
            text_color = [channel * 0.62 for channel in to_rgb(color)]
            last = None
            for idx, value in enumerate(plotted[group]):
                if np.isnan(value):
                    continue
                if last is not None and abs(value - last) <= POINT_LABEL_STEP * abs(
                    last
                ):
                    continue
                # Series lying on top of one another would stack their numbers
                # illegibly, so the first one placed speaks for them. The
                # series it speaks for keeps looking for a step of its own,
                # since nothing of it has been written down yet.
                if any(
                    abs(value - was) <= POINT_LABEL_STEP * abs(was)
                    for was in placed[idx]
                ):
                    continue
                last = value
                placed[idx].append(value)
                # Every number sits above its own point: a series labelled below
                # would meet the number belonging to the series beneath it.
                ax.annotate(
                    f"{value:.2f}" if value < 1 else f"{value:.1f}",
                    (idx, value),
                    textcoords="offset points",
                    xytext=(0, 7),
                    ha="center",
                    fontsize=7.5,
                    fontweight="bold",
                    zorder=6,
                    color=text_color,
                )

    ax2 = None
    if y2groups:
        ax2 = ax.twinx()
        ax2.set_ylabel(cfg.get("y2label", ""))
        ax2.spines["right"].set_visible(True)
        # Draw from the far end of the palette, past the colours the first axis
        # and the rooflines occupy, so no two lines in the figure share one. A
        # palette too short for that falls back to continuing it.
        taken = {r.get("color") for r in rooflines} | set(colors)
        y2colors = [color for color in reversed(COLOR_SCHEME) if color not in taken]
        y2colors += _line_colors(len(groups) + len(y2groups))[len(groups) :]
        for group, color in zip(y2groups, y2colors):
            data = np.array([b.get(group, np.nan) for b in bars], dtype=float)
            std = np.array([b.get(f"{group}_std", np.nan) for b in bars], dtype=float)

            ax2.fill_between(x, data - std, data + std, alpha=0.15, color=color)
            ax2.plot(
                x,
                data,
                color=color,
                linewidth=2,
                marker="s",
                markersize=4,
                linestyle="--",
                label=group.replace("_", " "),
            )
        # The headroom keeps the second axis's series clear of the legends,
        # which sit wherever they cover least of what the figure draws.
        y2max = max(
            np.nanmax(np.array([b.get(g, np.nan) for b in bars], dtype=float))
            for g in y2groups
        )
        ax2.set_ylim(0, float(y2max) * 1.35)

    # Rooflines
    ymax = 0
    for r in rooflines:
        val = r[roofline_key] / scale
        ax.axhline(
            y=val,
            color=r["color"],
            linestyle=r["style"],
            linewidth=1.5,
            label=f"{r['name']} ({roofline_label(val)})",
            zorder=1,
        )
        ymax = max(ymax, val)

    # A quantity spanning orders of magnitude is charted on a log axis, where a
    # constant factor between points reads as a constant step wherever it falls.
    # Its decades are labelled as plain numbers, in the unit the axis is named
    # for, and it takes the limits matplotlib derives from the data since a log
    # axis cannot start at zero.
    if cfg.get("yscale") == "log":
        ax.set_yscale("log")
        ax.yaxis.set_major_formatter(ScalarFormatter())
        ax.yaxis.set_minor_locator(LogLocator(base=10, subs=(0.2, 0.5)))
        ax.yaxis.set_minor_formatter(ScalarFormatter())
        ax.tick_params(axis="y", which="minor", labelsize=7)
    else:
        ax.set_ylim(0, ymax * 1.15)

    # Legends land where they cover the least of what is drawn, which matplotlib
    # weighs against the series themselves. A figure that reads better with them
    # somewhere particular names the placement itself.
    rooflines_loc = cfg.get("legend_rooflines", "best")
    series_loc = cfg.get("legend_series", "best")

    handles, labels_ = ax.get_legend_handles_labels()
    if ax2 is not None:
        handles_2, labels_2 = ax2.get_legend_handles_labels()
        handles, labels_ = handles + handles_2, labels_ + labels_2
    line_labels = [r["name"] for r in cfg.get("rooflines", [])]
    line_idx = [
        i for i, l in enumerate(labels_) if any(l.startswith(n) for n in line_labels)
    ]
    stack_idx = [i for i in range(len(labels_)) if i not in line_idx]

    # The rooflines legend also carries the mark, since both name a reference
    # the series are read against rather than a series of their own.
    ref_handles = [handles[i] for i in line_idx]
    ref_labels = [labels_[i] for i in line_idx]
    if mark_handle is not None:
        ref_handles.append(mark_handle)
        ref_labels.append(mark_handle.get_label())

    # Series that all run flat across the full width leave no box-shaped gap
    # anywhere in the axes, so such a figure lays its legend out in a single row
    # and puts it in the headroom above the topmost series.
    ncol = cfg.get("legend_series_ncol", 1)
    if ncol == "row":
        ncol = len(stack_idx)
    series_leg = ax.legend(
        [handles[i] for i in reversed(stack_idx)],
        [labels_[i] for i in reversed(stack_idx)],
        loc=series_loc,
        ncol=ncol,
        fontsize=8,
        framealpha=0.9,
        edgecolor="#cccccc",
    )
    ax.add_artist(series_leg)

    # Matplotlib weighs a legend against the series but not against a legend
    # already placed, so left to itself each one picks the same free corner and
    # the two stack. Asking the series legend for its extent resolves where it
    # chose to sit, which is then pinned so that fencing off the ground it took
    # cannot move it again. The fence is an invisible patch, which the rooflines
    # legend reads as occupied like any other drawn thing and so routes around,
    # as it does the series.
    if rooflines_loc == "best":
        taken = series_leg.get_window_extent(fig.canvas.get_renderer())
        fenced = taken.transformed(ax.transAxes.inverted())
        series_leg.set_loc("lower left")
        series_leg.set_bbox_to_anchor(fenced, transform=ax.transAxes)
        ax.add_patch(
            Rectangle(
                (fenced.x0, fenced.y0),
                fenced.width,
                fenced.height,
                alpha=0,
                transform=ax.transAxes,
            )
        )

    ax.legend(
        ref_handles,
        ref_labels,
        loc=rooflines_loc,
        fontsize=8,
        framealpha=0.9,
        edgecolor="#cccccc",
    )

    plt.tight_layout()
    fig.subplots_adjust(top=0.83)
    plt.savefig(out_file, dpi=150)
    plt.close(fig)


# IOMMU off and on are told apart by marker and line style as well as by color,
# so a figure still reads in grayscale.
IOMMU_SIDES = {
    "uio": {
        "label": "IOMMU off (uio_pci_generic)",
        "color": COLOR_SCHEME[0],
        "marker": "o",
        "linestyle": "-",
    },
    "vfio": {
        "label": "IOMMU on (vfio-pci)",
        "color": COLOR_SCHEME[5],
        "marker": "s",
        "linestyle": "--",
    },
}
IOMMU_MEMORY = {
    "host": {"label": "Host memory", "color": COLOR_SCHEME[0]},
    "gpu": {"label": "GPU memory", "color": COLOR_SCHEME[3]},
}
IOMMU_RUNNERS = {
    "xnvmeperf": {"marker": "o", "linestyle": "-"},
    "fio": {"marker": "^", "linestyle": "--"},
}
IOMMU_WORKLOADS = [
    ("randread", "4 KiB random read"),
    ("read", "128 KiB sequential read"),
]
IOMMU_SUBTITLE = (
    "{devcount} PCIe Gen4 NVMe SSDs, host memory via `upcie`, "
    "GPU memory via `upcie-cuda`"
)
IOMMU_FOOTNOTE = "Mean of 5 runs of 30 s per point"
# PCIe Gen4 x16 raw line rate, before 128b/130b encoding.
PCIE_GEN4_X16_GBS = 16e9 * 16 / 8 / 1e9
# A run within this share of the peak of its own series counts as sitting at
# the ceiling, where a translation cost could be hidden.
IOMMU_CEILING_SHARE = 0.97
IOMMU_RESULT_KEY = "xNVMe/uPCIe IOMMU Overhead"


def _iommu_pairs(artifacts):
    in_file = Path(artifacts) / "benchmark-results.json"
    with open(in_file) as file:
        results = json.load(file)
    if IOMMU_RESULT_KEY not in results:
        raise KeyError(
            f"{in_file} has no {IOMMU_RESULT_KEY!r} section; found {sorted(results)}"
        )
    return results[IOMMU_RESULT_KEY]


def _iommu_series(pairs, memory, runner, rw):
    rows = sorted(
        (
            p
            for p in pairs
            if (p["memory"], p["runner"], p["rw"]) == (memory, runner, rw)
        ),
        key=lambda p: p["iodepth"],
    )
    return [p["iodepth"] for p in rows], rows


def _iommu_below_ceiling(pairs, rw):
    """How many of the lowest queue depths sit below the xnvmeperf ceiling."""
    below = None
    for memory in IOMMU_MEMORY:
        _, rows = _iommu_series(pairs, memory, "xnvmeperf", rw)
        peak = max(row["uio"]["mibs"] for row in rows)
        count = 0
        for row in rows:
            if row["uio"]["mibs"] >= IOMMU_CEILING_SHARE * peak:
                break
            count += 1
        below = count if below is None else min(below, count)
    return below or 0


def _iommu_axes(ax, depths):
    x = np.arange(len(depths))
    ax.set_xticks(x)
    ax.set_xticklabels([str(d) for d in depths], fontsize=9)
    ax.set_xlim(x[0] - 0.4, x[-1] + 0.4)
    ax.yaxis.grid(True, color="#e0e0e0", linewidth=0.5, zorder=0)
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", labelsize=9)
    return x


def _iommu_header(fig, title, subtitle, footnote):
    """Title, subtitle and footnote placed as setup_figure places them."""
    fit_to_width(
        fig, fig.suptitle(mathtt(title), fontsize=11, fontweight="bold", y=0.97)
    )
    fit_to_width(
        fig,
        fig.text(
            0.5,
            0.92,
            mathtt(subtitle),
            ha="center",
            va="top",
            fontsize=9,
            color="#555555",
        ),
    )
    fig.text(
        0.99,
        0.01,
        mathtt(footnote),
        ha="right",
        va="bottom",
        fontsize=7,
        fontstyle="italic",
        color="#999999",
    )


def _iommu_legend(ax, loc, ncol=1):
    ax.legend(loc=loc, ncol=ncol, fontsize=8, framealpha=0.9, edgecolor="#cccccc")


def _iommu_save(fig, out_file, top, bottom=0.11):
    plt.tight_layout()
    fig.subplots_adjust(top=top, bottom=bottom)
    plt.savefig(out_file, dpi=150)
    plt.close(fig)


def iommu_overhead(artifacts, output, runner="xnvmeperf"):
    """Throughput with the IOMMU off and on, one panel per buffer and workload."""
    pairs = _iommu_pairs(artifacts)
    devcount = pairs[0]["devcount"]
    out_file = Path(output) / "iommu-overhead-throughput.png"

    # Each column shares its y-axis, so host and GPU memory are read on one scale
    # and the lower GPU ceiling shows as a lower curve.
    fig, axes = plt.subplots(2, 2, figsize=(9, 6.6), sharex=True, sharey="col")
    col_top = [0.0, 0.0]
    for row, memory in enumerate(IOMMU_MEMORY):
        for col, (rw, title) in enumerate(IOMMU_WORKLOADS):
            ax = axes[row][col]
            depths, rows = _iommu_series(pairs, memory, runner, rw)
            x = _iommu_axes(ax, depths)
            # Small I/O is bounded by command rate and large I/O by bytes moved,
            # so each workload is read in the unit it saturates in.
            if rw == "randread":
                values = lambda side: [r[side]["iops"] / 1e6 for r in rows]
                ax.set_ylabel("IOPS (Millions)", fontsize=10)
            else:
                values = lambda side: [r[side]["mibs"] * 2**20 / 1e9 for r in rows]
                ax.set_ylabel("Bandwidth (GB/s)", fontsize=10)
            for side, style in IOMMU_SIDES.items():
                ax.plot(
                    x,
                    values(side),
                    color=style["color"],
                    marker=style["marker"],
                    linestyle=style["linestyle"],
                    linewidth=2,
                    markersize=4,
                    label=style["label"],
                )
            col_top[col] = max(col_top[col], *values("uio"), *values("vfio"))
            if memory == "gpu" and rw == "read":
                col_top[col] = max(col_top[col], PCIE_GEN4_X16_GBS)
                ax.axhline(
                    PCIE_GEN4_X16_GBS,
                    color=COLOR_SCHEME[3],
                    linestyle=":",
                    linewidth=1.5,
                    label=f"PCIe Gen4 x16 line-rate ({PCIE_GEN4_X16_GBS:.1f} GB/s)",
                    zorder=1,
                )
                _iommu_legend(ax, "lower right")
            ax.set_title(f"{IOMMU_MEMORY[memory]['label']}, {title}", fontsize=10)
            if row == 1:
                ax.set_xlabel("Queue Depth", fontsize=10)

    # Headroom keeps a line that sits flat at its ceiling off the frame.
    for col, top in enumerate(col_top):
        axes[0][col].set_ylim(0, top * 1.15)
    _iommu_legend(axes[0][0], "lower right")

    _iommu_header(
        fig,
        f"Throughput with the IOMMU off and on using `{runner}` with CPU-initiated I/O",
        IOMMU_SUBTITLE.format(devcount=devcount),
        IOMMU_FOOTNOTE,
    )
    _iommu_save(fig, out_file, top=0.83)


def iommu_overhead_delta(artifacts, output):
    """Throughput change from turning the IOMMU on, for every buffer and runner."""
    pairs = _iommu_pairs(artifacts)
    devcount = pairs[0]["devcount"]
    out_file = Path(output) / "iommu-overhead-delta.png"

    fig, axes = plt.subplots(1, 2, figsize=(9, 4.6), sharey=True)
    for ax, (rw, title) in zip(axes, IOMMU_WORKLOADS):
        # Only points below the ceiling for every buffer location can show a
        # translation cost, so they are shaded.
        below = _iommu_below_ceiling(pairs, rw)
        if below:
            ax.axvspan(-0.4, below - 0.5, color="#f0f0f0", zorder=0)
            ax.text(
                (below - 1) / 2,
                0.96,
                "below the ceiling",
                ha="center",
                va="top",
                fontsize=8,
                color="#666666",
                transform=ax.get_xaxis_transform(),
            )
        x = None
        for memory, mstyle in IOMMU_MEMORY.items():
            for runner, rstyle in IOMMU_RUNNERS.items():
                depths, rows = _iommu_series(pairs, memory, runner, rw)
                if not rows:
                    continue
                if x is None:
                    x = _iommu_axes(ax, depths)
                ax.plot(
                    x,
                    [r["iops_delta_pct"] for r in rows],
                    color=mstyle["color"],
                    marker=rstyle["marker"],
                    linestyle=rstyle["linestyle"],
                    linewidth=2,
                    markersize=4,
                    label=f"{mstyle['label']}, {runner}",
                )
        ax.axhline(0, color="#999999", linewidth=1, zorder=1)
        ax.set_title(title, fontsize=10)
        ax.set_xlabel("Queue Depth", fontsize=10)
    axes[0].set_ylabel("IOPS change, on vs. off (%)", fontsize=10)
    # Headroom above the highest line holds the legend clear of every series.
    low, high = axes[0].get_ylim()
    axes[0].set_ylim(low, high + 0.45 * (high - low))
    _iommu_legend(axes[1], "upper center", ncol=2)

    _iommu_header(
        fig,
        "Throughput change from turning the IOMMU on with CPU-initiated I/O",
        IOMMU_SUBTITLE.format(devcount=devcount),
        IOMMU_FOOTNOTE,
    )
    _iommu_save(fig, out_file, top=0.80, bottom=0.15)


def iommu_overhead_latency(artifacts, output):
    """fio's mean latency with the IOMMU off and on, one panel per buffer and workload."""
    pairs = _iommu_pairs(artifacts)
    devcount = pairs[0]["devcount"]
    out_file = Path(output) / "iommu-overhead-latency.png"

    # Laid out like the throughput figure, and each column shares its y-axis, so
    # host and GPU memory are still read on one scale.
    fig, axes = plt.subplots(2, 2, figsize=(9, 6.6), sharex=True, sharey="col")
    for row, memory in enumerate(IOMMU_MEMORY):
        for col, (rw, title) in enumerate(IOMMU_WORKLOADS):
            ax = axes[row][col]
            depths, rows = _iommu_series(pairs, memory, "fio", rw)
            x = _iommu_axes(ax, depths)
            for side, style in IOMMU_SIDES.items():
                ax.plot(
                    x,
                    [r[side]["lat_ns"] / 1000 for r in rows],
                    color=style["color"],
                    marker=style["marker"],
                    linestyle=style["linestyle"],
                    linewidth=2,
                    markersize=4,
                    label=style["label"],
                )
            # Latency spans from microseconds at low depth to milliseconds once
            # the ceiling is reached, so a log scale keeps both ends readable.
            ax.set_yscale("log")
            ax.yaxis.set_major_locator(LogLocator(base=10, subs=(1, 2, 5)))
            ax.yaxis.set_minor_locator(NullLocator())
            ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f"{value:g}"))
            ax.set_ylabel("Mean Latency (µs)", fontsize=10)
            ax.set_title(f"{IOMMU_MEMORY[memory]['label']}, {title}", fontsize=10)
            if row == 1:
                ax.set_xlabel("Queue Depth", fontsize=10)
    _iommu_legend(axes[0][0], "upper left")

    _iommu_header(
        fig,
        "Mean latency with the IOMMU off and on using `fio` with CPU-initiated I/O",
        IOMMU_SUBTITLE.format(devcount=devcount),
        IOMMU_FOOTNOTE,
    )
    _iommu_save(fig, out_file, top=0.83)


# The ways of getting NVMe data into GPU memory, as bounce_overhead names them;
# each has its own marker and line style as well as its color, so the lines
# stay apart without color.
BOUNCE_PATHS = {
    "bounce": {
        "label": "CPU-initiated, bounce buffer",
        "color": "#ba381a",
        "marker": "v",
        "linestyle": "-",
    },
    "p2p": {
        "label": "CPU-initiated P2P",
        "color": "#2171b5",
        "marker": "s",
        "linestyle": "-",
    },
    "gpu": {
        "label": "GPU-initiated",
        "color": "#7b3294",
        "marker": "D",
        "linestyle": (0, (1, 1)),
    },
}
BOUNCE_REF_COLOR = "#999999"
BOUNCE_DATASETS = {
    "imagenetish": "imagenetish (75-150 KB files)",
    "tiktokish": "tiktokish (7-8 MiB files)",
    "filesize8gib": "filesize8gib (8 GiB files)",
}


def _bounce_results(artifacts):
    with open(Path(artifacts) / "bounce-overhead.json") as file:
        return json.load(file)


def _gbs(entry):
    """Payload GB/s of an xnvmeperf or filperf result, which report MiB/s."""
    return entry["mibs"] * 2**20 / 1e9


def _runtime(entry):
    """Seconds an xnvmeperf result ran for, as its command gave them."""
    return int(re.search(r"--runtime (\d+)", entry["cmd"]).group(1))


def _bounce_axes(ax, sizes):
    x = np.arange(len(sizes))
    ax.set_xticks(x)
    ax.set_xticklabels([_fmt_bytes(size) for size in sizes], fontsize=8)
    ax.set_xlim(x[0] - 0.3, x[-1] + 0.3)
    ax.yaxis.grid(True, color="#e0e0e0", linewidth=0.5, zorder=0)
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", labelsize=9)
    return x


def _bounce_line(ax, x, values, path):
    style = BOUNCE_PATHS[path]
    ax.plot(
        x,
        values,
        color=style["color"],
        marker=style["marker"],
        linestyle=style["linestyle"],
        linewidth=2,
        markersize=5,
        label=style["label"],
        zorder=3,
    )


def bounce_overhead_xnvmeperf(artifacts, output):
    """Bandwidth into GPU memory by I/O size, on one drive and on all of them."""
    results = _bounce_results(artifacts)
    runs = [r for r in results["xnvmeperf"] if r["label"] in ("1dev", "16dev")]
    htod = {r["iosize"]: r["gbs"] for r in results["htod-roofline"]}
    sizes = sorted({r["iosize"] for r in runs})
    repetitions = runs[0]["repetitions"]
    runtime = _runtime(runs[0])
    qdepth = runs[0]["qdepth"]
    out_file = Path(output) / "bounce-overhead-xnvmeperf.png"

    fig, axes = plt.subplots(1, 2, figsize=(10, 4.6), sharey=True)
    top = max(htod.values())
    for ax, label in zip(axes, ("1dev", "16dev")):
        panel = [r for r in runs if r["label"] == label]
        ndevs = panel[0]["ndevs"]
        x = _bounce_axes(ax, sizes)
        ax.plot(
            x,
            [htod[size] for size in sizes],
            color=BOUNCE_REF_COLOR,
            linestyle=":",
            linewidth=1.5,
            label="Host-to-device copies alone, one thread (`htod-roofline`)",
            zorder=2,
        )
        for path in BOUNCE_PATHS:
            by_size = {r["iosize"]: r for r in panel if r["path"] == path}
            values = [_gbs(by_size[size]) for size in sizes]
            _bounce_line(ax, x, values, path)
            top = max(top, *values)
        drives = "1 drive" if ndevs == 1 else f"{ndevs} drives"
        threads = {r.get("threads") for r in panel if r.get("threads")}
        ax.set_title(
            f"{drives}, {max(threads)} CPU thread{'s' if max(threads) > 1 else ''}",
            fontsize=10,
        )
        ax.set_xlabel("I/O size", fontsize=10)
    axes[0].set_ylim(0, top * 1.12)
    axes[0].set_ylabel("Bandwidth into GPU memory (GB/s)", fontsize=10)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(
        handles[1:] + handles[:1],
        [mathtt(label) for label in labels[1:] + labels[:1]],
        loc="lower center",
        ncol=4,
        fontsize=8,
        frameon=False,
        bbox_to_anchor=(0.5, 0.05),
    )

    _iommu_header(
        fig,
        "Random-read bandwidth into GPU memory using `xnvmeperf`",
        "PCIe Gen5 NVMe drives and an H100 PCIe",
        f"Mean of {repetitions} runs of {runtime} s per point, queue depth {qdepth}",
    )
    _iommu_save(fig, out_file, top=0.82, bottom=0.22)


def bounce_overhead_filperf(artifacts, output):
    """Dataset loading bandwidth by I/O size, one panel per dataset."""
    runs = _bounce_results(artifacts)["filperf"]
    sizes = sorted({r["iosize"] for r in runs})
    repetitions = runs[0]["repetitions"]
    top = max(_gbs(r) for r in runs) * 1.12
    out_file = Path(output) / "bounce-overhead-filperf.png"

    fig, axes = plt.subplots(1, 3, figsize=(11, 4.4), sharey=True)
    for ax, (dataset, title) in zip(axes, BOUNCE_DATASETS.items()):
        x = _bounce_axes(ax, sizes)
        for path in BOUNCE_PATHS:
            by_size = {
                r["iosize"]: r
                for r in runs
                if r["dataset"] == dataset and r["path"] == path
            }
            _bounce_line(ax, x, [_gbs(by_size[size]) for size in sizes], path)
        ax.set_ylim(0, top)
        ax.set_title(title, fontsize=10)
        ax.set_xlabel("filperf I/O size", fontsize=10)
    axes[0].set_ylabel("Dataset loading bandwidth (GB/s)", fontsize=10)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        loc="lower center",
        ncol=3,
        fontsize=8,
        frameon=False,
        bbox_to_anchor=(0.5, 0.04),
    )

    _iommu_header(
        fig,
        "Loading a dataset into GPU memory using `filperf` with AiSIO",
        "One PCIe Gen5 NVMe drive and an H100 PCIe",
        f"Mean of {repetitions} runs per point",
    )
    _iommu_save(fig, out_file, top=0.82, bottom=0.27)
