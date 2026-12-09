"""Plot forward GFET sweeps from a B2962B Console CSV export."""

import csv
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Lock


VOLTAGE_SCALE = {"V": Decimal(1), "mV": Decimal("0.001"), "uV": Decimal("0.000001")}
CURRENT_SCALE = {
    "A": Decimal(1_000_000), "mA": Decimal(1000), "uA": Decimal(1),
    "nA": Decimal("0.001"), "pA": Decimal("0.000001"),
}
FIELDS = ("CH2_Source", "CH2_Voltage", "CH1_Current")
INVALID_READING = Decimal("9e37")
PLOT_COLOR = "#554785"
PLOT_LOCK = Lock()
PLOT_STYLE = {
    "font.family": "DejaVu Sans",
    "font.size": 11,
    "mathtext.fontset": "stixsans",
    "text.color": "#182332",
    "axes.labelcolor": "#182332",
    "axes.unicode_minus": False,
    "path.simplify": False,
}


@dataclass(frozen=True)
class Point:
    set_v: Decimal
    measured_v: Decimal | None
    current_ua: Decimal | None

    @property
    def paired(self):
        return self.measured_v is not None and self.current_ua is not None


@dataclass(frozen=True)
class Dirac:
    estimate_v: Decimal | None
    min_ua: Decimal | None
    ranges_v: tuple[tuple[Decimal, Decimal], ...]
    status: str


@dataclass(frozen=True)
class PlotResult:
    directory: Path
    dirac: tuple[Dirac, ...]


def read_number(cell, field, line):
    if not cell:
        return None
    try:
        number = Decimal(cell)
    except InvalidOperation as exc:
        raise ValueError(f"CSV 第 {line} 行的 {field} 不是数值。") from exc
    if number.is_finite() and number.copy_abs() < INVALID_READING:
        return number
    return None


def cell_at(row, index):
    return row[index].strip() if index < len(row) else ""


def unit_scale(units, index, field, permitted):
    unit = cell_at(units, index).replace("μ", "u").replace("µ", "u")
    if unit not in permitted:
        raise ValueError(f"{field} 的单位为 {unit!r}，预期单位为 {', '.join(permitted)}。")
    return permitted[unit]


def read_csv(source):
    with source.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.reader(file)
        header = [cell.strip() for cell in next(reader, [])]
        missing = [field for field in FIELDS if field not in header]
        if missing:
            raise ValueError(f"CSV 缺少 {'、'.join(missing)}。请导出 CH1 和 CH2 的数据。")
        # The console writes the original fields first. Older files may append copies.
        indices = [header.index(field) for field in FIELDS]
        units = next(reader, [])
        set_scale, voltage_scale, current_scale = [
            unit_scale(units, index, field, allowed)
            for index, field, allowed in zip(indices, FIELDS, (VOLTAGE_SCALE, VOLTAGE_SCALE, CURRENT_SCALE))
        ]
        times = ("CH1_Time", "CH2_Time")
        time_indices = [header.index(field) for field in times if field in header]

        points = []
        for row in reader:
            cells = [cell_at(row, index) for index in indices]
            if not any(cells):
                continue
            line = reader.line_num
            set_v, measured_v, current_ua = [
                read_number(cell, field, line) for cell, field in zip(cells, FIELDS)
            ]
            if set_v is None:
                raise ValueError(f"CSV 第 {line} 行缺少有效的 CH2 设置电压。请确认 CH2 为电压源并导出双通道数据。")
            if len(time_indices) == 2 and measured_v is not None and current_ua is not None:
                left, right = [
                    read_number(cell_at(row, index), field, line)
                    for index, field in zip(time_indices, times)
                ]
                if left is None or right is None or left != right:
                    raise ValueError(
                        f"CSV 第 {line} 行的 CH1 和 CH2 时间戳不一致。请导出同步采集的双通道数据。"
                    )
            points.append(Point(
                set_v * set_scale,
                measured_v * voltage_scale if measured_v is not None else None,
                current_ua * current_scale if current_ua is not None else None,
            ))
    return points


def forward_sweeps(points):
    """Retain increasing setpoint runs, including their endpoints and repeated levels."""
    sweeps = []
    start = 0
    falling_steps = 0
    for index in range(1, len(points)):
        current, previous = points[index].set_v, points[index - 1].set_v
        if current < previous:
            if previous > points[start].set_v:
                sweeps.append(points[start:index])
            start = index
            falling_steps += 1
        else:
            # A round trip may record 0 V at the end of its return and again at
            # the start of the next forward sweep. Keep the new start reading.
            if current == previous and falling_steps > 1:
                start = index
            falling_steps = 0
    if points and points[-1].set_v > points[start].set_v:
        sweeps.append(points[start:])
    return sweeps


def follows_setpoint(point, tolerance_v):
    return point.paired and abs(point.measured_v - point.set_v) <= tolerance_v


def find_dirac(sweep, tolerance_v):
    valid = [(index, point) for index, point in enumerate(sweep) if follows_setpoint(point, tolerance_v)]
    if not valid:
        return Dirac(None, None, (), "No valid measurements")

    lowest = min(point.current_ua for _, point in valid)
    minima = [(index, point.measured_v) for index, point in valid if point.current_ua == lowest]
    ranges = []
    previous = -2
    for index, voltage in minima:
        if index == previous + 1:
            low, high = ranges[-1]
            ranges[-1] = (min(low, voltage), max(high, voltage))
        else:
            ranges.append((voltage, voltage))
        previous = index

    estimate = None
    if len(ranges) > 1:
        status = "Nonadjacent tied minima"
    elif minima[0][0] == valid[0][0] or minima[-1][0] == valid[-1][0]:
        status = "Minimum at valid sweep endpoint"
    else:
        low, high = ranges[0]
        estimate = (low + high) / 2
        status = "Midpoint of tied minima" if len(minima) > 1 else "Minimum-current point"
    return Dirac(estimate, lowest, tuple(ranges), status)


def new_figure(figsize):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    figure = Figure(figsize=figsize)
    FigureCanvasAgg(figure)
    return figure, figure.subplots()


def style_axes(ax, xlabel, ylabel):
    ax.set_xlabel(xlabel, labelpad=8, fontsize=11.5)
    ax.set_ylabel(ylabel, labelpad=9, fontsize=12)
    ax.set_axisbelow(True)
    ax.grid(axis="y", color="#DFE5E9", linewidth=0.7)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#354454")
        ax.spines[side].set_linewidth(0.9)
    ax.tick_params(axis="both", direction="out", length=4, width=0.85,
                   color="#354454", labelcolor="#273445", pad=4)


def figure_title(fig, left, title, subtitle):
    fig.text(left, 0.937, title, va="center", fontsize=20, fontweight="bold")
    fig.text(left, 0.876, subtitle, va="center", fontsize=10.5, color="#4C5B68")


def export_figure(figure, directory, stem):
    figure.savefig(directory / f"{stem}.png", dpi=300, facecolor="white")


def plot_transfer(directory, label, sweeps, tolerance_v):
    from matplotlib import colormaps
    from matplotlib.colors import Normalize
    from matplotlib.cm import ScalarMappable
    from matplotlib.ticker import MaxNLocator

    count = len(sweeps)
    with_legend = count <= 12
    fig, ax = new_figure((8.65, 5.3))
    fig.subplots_adjust(left=0.113, right=0.956 if with_legend else 0.86,
                        bottom=0.188, top=0.750 if with_legend else 0.801)
    figure_title(fig, 0.113, "Forward transfer curves", label)
    colors = colormaps["viridis"]
    markers = 0
    missing = 0
    curves = []
    for scan, sweep in enumerate(sweeps, 1):
        color = colors(0.05 + 0.79 * (scan - 1) / max(count - 1, 1))
        x, y, isolated_x, isolated_y = [], [], [], []
        connected = set()
        for index, point in enumerate(sweep):
            if follows_setpoint(point, tolerance_v):
                x.append(float(point.measured_v))
                y.append(float(point.current_ua))
                connected.add(index)
            else:
                x.append(float("nan"))
                y.append(float("nan"))
                if point.paired:
                    isolated_x.append(float(point.measured_v))
                    isolated_y.append(float(point.current_ua))
                else:
                    missing += 1
        lone_points = [index for index in sorted(connected)
                       if index - 1 not in connected and index + 1 not in connected]
        line, = ax.plot(x, y, color=color, linewidth=1.55, label=str(scan),
                        solid_capstyle="round", marker="o" if lone_points else None, markersize=3.2,
                        markevery=lone_points, gid=f"sweep_{scan}_curve")
        curves.append(line)
        if isolated_x:
            ax.scatter(isolated_x, isolated_y, s=20, facecolors="none", edgecolors=[color],
                       linewidths=0.95, zorder=4, gid=f"sweep_{scan}_off_setpoint")
            markers += len(isolated_x)

    if with_legend:
        fig.text(0.113, 0.795, "Sweep no.", va="center", fontsize=10.4, color="#4C5B68")
        fig.legend(handles=curves, frameon=False, loc="center left",
                   bbox_to_anchor=(0.216, 0.795, 0.74, 0), mode="expand" if count > 4 else None,
                   ncols=count, borderaxespad=0, borderpad=0, handlelength=1.6,
                   handletextpad=0.35, fontsize=10.3)
    else:
        from matplotlib.colors import LinearSegmentedColormap
        color_scale = LinearSegmentedColormap.from_list(
            "sweep_colors", [colors(0.05 + 0.79 * i / 255) for i in range(256)],
        )
        colorbar = fig.colorbar(ScalarMappable(norm=Normalize(1, count), cmap=color_scale),
                                ax=ax, pad=0.025, fraction=0.05)
        colorbar.set_label("Sweep number")
        colorbar.locator = MaxNLocator(integer=True, nbins=8)
        colorbar.update_ticks()

    style_axes(ax, "CH2 measured gate voltage (V)", "CH1 drain–source current (μA)")
    ax.margins(x=0.024, y=0.075)
    notes = []
    if markers:
        threshold = display_voltage(tolerance_v * 1000)
        notes.append(f"Open circles mark {markers} points with a voltage error above {threshold} mV.")
    if missing:
        notes.append(f"Points with missing voltage or current readings: {missing}.")
    if notes:
        fig.text(0.113, 0.053, "\n".join(notes), va="center", fontsize=9.5, color="#4C5B68")
    export_figure(fig, directory, "transfer_curves")


def display_voltage(value):
    text = format(value, "f")
    if "." in text:
        return text.rstrip("0").rstrip(".")
    return text


def display_ranges(ranges):
    return " | ".join(
        display_voltage(low) if low == high else f"{display_voltage(low)}–{display_voltage(high)}"
        for low, high in ranges
    )


def plot_dirac(directory, label, results):
    from matplotlib.ticker import MaxNLocator

    count = len(results)
    scans = list(range(1, count + 1))
    y = [float(row.estimate_v) if row.estimate_v is not None else float("nan") for row in results]
    fig, ax = new_figure((7.4, 4.55))
    fig.subplots_adjust(left=0.139, right=0.945, bottom=0.244, top=0.770)
    figure_title(fig, 0.139, "Dirac voltage by sweep number", label)
    ax.plot(scans, y, color=PLOT_COLOR, linewidth=1.55, marker="o", markersize=5.8,
            markeredgecolor="white", markeredgewidth=0.8, gid="dirac_by_scan", zorder=3)

    endpoints = []
    has_spans = False
    for scan, result in zip(scans, results):
        estimate = result.estimate_v
        for low, high in result.ranges_v:
            endpoints.extend((float(low), float(high)))
            if low != high:
                ax.plot([scan, scan], [float(low), float(high)], color=PLOT_COLOR,
                        linewidth=1.25, marker="_", markersize=6, markeredgewidth=1.25, zorder=4)
                has_spans = True
            if estimate is None:
                midpoint = float((low + high) / 2)
                ax.plot(scan, midpoint, marker="o", color=PLOT_COLOR, markerfacecolor="white",
                        markersize=5, linestyle="none", zorder=5)
        if estimate is not None and count <= 12:
            # Put the first label away from a rising segment at the left edge.
            offset_x = -7 if scan == 1 and count > 1 and y[1] > y[0] else 0
            low, high = result.ranges_v[0]
            ax.annotate(display_voltage(estimate), (scan, float(estimate)),
                        xytext=(offset_x, 12 if low != high else 9),
                        textcoords="offset points", ha="center", va="bottom",
                        fontsize=9.5, color=PLOT_COLOR, gid=f"dirac_label_{scan}")

    ax.set_xlim(0.5, count + 0.5)
    if count <= 12:
        ax.set_xticks(scans)
    else:
        ax.xaxis.set_major_locator(MaxNLocator(integer=True, nbins=12))
    if endpoints:
        low, high = min(endpoints), max(endpoints)
        span = max(high - low, 0.05)
        ax.set_ylim(low - 0.14 * span, high + 0.24 * span)
        ax.yaxis.set_major_locator(MaxNLocator(nbins=7))
    else:
        ax.text(0.5, 0.5, "No valid points for Dirac voltage extraction.", ha="center", va="center",
                transform=ax.transAxes)
        ax.set_yticks([])

    style_axes(ax, "Sweep number", r"$V_{\mathrm{Dirac}}$ (V)")
    notes = []
    if has_spans:
        notes.append("Bars span tied minima. Filled circles mark the voltage midpoint.")
    if any(row.estimate_v is None for row in results):
        notes.append("Open circles show candidate minima when a unique interior minimum is unavailable.")
    if notes:
        fig.text(0.139, 0.046, "\n".join(notes), va="center", fontsize=9.5, color="#4C5B68")
    export_figure(fig, directory, "dirac_vs_sweep")


def save_dirac_csv(directory, results):
    with (directory / "dirac_values.csv").open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(("Sweep number", "V_Dirac (V)", "Minimum drain–source current (μA)",
                         "Measured gate voltage at minimum (V)", "Status"))
        for scan, row in enumerate(results, 1):
            writer.writerow((
                scan, display_voltage(row.estimate_v) if row.estimate_v is not None else "",
                display_voltage(row.min_ua) if row.min_ua is not None else "",
                display_ranges(row.ranges_v), row.status,
            ))


def publish(staging, parent, name):
    target = parent / name
    suffix = 2
    while True:
        if not target.exists():
            try:
                return staging.rename(target)
            except FileExistsError:
                pass
        target = parent / f"{name}_{suffix}"
        suffix += 1


def plot_gfet(source):
    """Save the supplied script's forward-sweep analysis beside the exported CSV."""
    source = Path(source).resolve()
    tolerance_v = Decimal("0.001")
    sweeps = forward_sweeps(read_csv(source))
    if not sweeps:
        raise ValueError("CH2 设置源数据中没有找到电压递增的正向扫描。")
    if not any(point.paired for sweep in sweeps for point in sweep):
        raise ValueError("正向扫描中缺少成对的 CH2 实测电压和 CH1 实测电流。")

    results = tuple(find_dirac(sweep, tolerance_v) for sweep in sweeps)
    label = re.sub(r"_\d{8}_\d{6}(?:_\d+)?$", "", source.stem).replace("_", " ")
    if not label or not label.isascii():
        label = f"Forward sweeps: {len(sweeps)}  |  Setpoints: {sum(map(len, sweeps))}"
    elif len(label) > 36:
        label = label[:35] + "…"

    from matplotlib import rc_context

    with TemporaryDirectory(prefix=".gfet-", dir=source.parent) as temp:
        staging = Path(temp)
        # Matplotlib changes shared font and style state while drawing.
        with PLOT_LOCK, rc_context(PLOT_STYLE):
            plot_transfer(staging, label, sweeps, tolerance_v)
            plot_dirac(staging, label, results)
        save_dirac_csv(staging, results)
        directory = publish(staging, source.parent, f"{source.stem}_plots")
    return PlotResult(directory, results)
