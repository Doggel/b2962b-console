"""Single session for continuous spot reads or instrument-triggered scans."""
import csv
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
import math
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread
from time import monotonic

from b2962b_configure import measurement_enabled, require_no_error
from b2962b_output_control import (Source, channels_grouped, disable_outputs, read_output, read_source,
                                   require_scan_idle, set_output)
from visa_read_iv import INVALID_READING

METRICS = {'Current': ('电流', 'mA'), 'Voltage': ('电压', 'V'), 'Power': ('功率', 'mW')}
ORDER = ('VOLT', 'CURR', 'RES', 'TIME', 'STAT', 'SOUR')


@dataclass(frozen=True)
class Channel:
    source: Source
    on: bool
    mode: str
    shape: str

    @property
    def fixed(self):
        return self.mode == 'FIX' and self.shape == 'DC'


def inspect_channel(dev, ch):
    if ch not in (1, 2):
        raise ValueError('未知通道')
    src = read_source(dev, ch)
    return Channel(src, read_output(dev, ch),
                   dev.query(f':SOUR{ch}:{src.mode}:MODE?').strip().upper(),
                   dev.query(f':SOUR{ch}:FUNC:SHAP?').strip().upper())


def change(dev, ch, confirmed, action, value=None):
    if ch not in (1, 2):
        raise ValueError('未知通道')
    require_scan_idle(dev)
    if action == 'off':
        set_output(dev, ch, False)
        return
    current = inspect_channel(dev, ch)
    if current != confirmed or (not current.fixed and action != 'scan_on'):
        raise ValueError('通道设置已变化或不是固定直流，请刷新后核对。')
    require_no_error(dev, '操作前检查')
    if action in ('on', 'scan_on'):
        if current.on:
            raise ValueError('该通道已开启')
        set_output(dev, ch, True, current.source)
    elif action == 'voltage':
        if current.source.mode != 'VOLT' or not math.isfinite(value):
            raise ValueError('仅支持固定直流电压源，请检查电压值。')
        head = f':SOUR{ch}:VOLT'
        lo, hi = (float(dev.query(f'{head}? {bound}')) for bound in ('MIN', 'MAX'))
        if not (-210 <= value <= 210 and lo <= value <= hi):
            raise ValueError('超出仪器当前允许的电压范围。')
        dev.write(f'{head} {value:.12g}')
        require_no_error(dev, '设置电压')
        actual = inspect_channel(dev, ch)
        if (actual.source.mode != 'VOLT' or actual.on != current.on or not actual.fixed
                or not math.isclose(actual.source.level, value, rel_tol=1e-6, abs_tol=1e-9)):
            raise RuntimeError(f'电压回读与目标不符，当前读回 {actual.source.level:g}，请核对面板。')
    else:
        raise ValueError('未知操作')
    require_no_error(dev, '操作后检查')


class MeasurementSetupError(ValueError):
    """A known measurement setting prevents starting, but VISA is still usable."""


def prepare(dev, channels, metrics):
    if channels not in ((1,), (2,), (1, 2)) or not metrics or set(metrics) - METRICS.keys():
        raise ValueError('请选择通道和测量量。')
    require_scan_idle(dev)
    if channels_grouped(dev) and channels != (1, 2):
        raise ValueError('仪器已分组，请选择 CH1 + CH2。')
    if not dev.query(':FORM?').strip().upper().startswith('ASC'):
        raise ValueError('请先在仪器上选择 ASCII 数据格式。')
    fields = [item.strip().upper() for item in dev.query(':FORM:ELEM:SENS?').split(',')]
    layout = [key for key in ORDER if key in fields]
    if len(layout) != len(fields):
        raise ValueError('无法识别仪器的测量数据格式。')
    for ch in channels:
        state = inspect_channel(dev, ch)
        if not state.on or not state.fixed:
            raise ValueError(f'请先将 CH{ch} 设为固定直流偏置并开启输出。扫描模式请切换到「扫描同步」。')
        for code, metric in [('CURR', 'Current'), ('VOLT', 'Voltage')]:
            if metric not in metrics and 'Power' not in metrics:
                continue
            if not measurement_enabled(dev, ch, code):
                raise MeasurementSetupError(
                    f'CH{ch} 未启用测量{METRICS[metric][0]}。请在扫描参数中勾选并重新下发，或改选已启用的测量项。')
            if code not in layout:
                raise MeasurementSetupError(
                    f'CH{ch} 已启用测量{METRICS[metric][0]}，但仪器返回格式缺少 {code}。当前格式为 {",".join(layout)}。')
    require_no_error(dev, '采集前检查')
    return layout


def spot(dev, channels, metrics, layout):
    # SCPI Reference pp. 157, 187: fixed element order, CH1 before CH2.
    reply = dev.query(':MEAS? (@' + ','.join(map(str, channels)) + ')')
    data = reply.strip().split(',')
    if len(data) != len(layout) * len(channels):
        raise RuntimeError('返回数据长度变化，已停止记录，请检查仪器格式。')
    result = {}
    for i, ch in enumerate(channels):
        fields = dict(zip(layout, data[i * len(layout):]))
        def valid(key):
            x = Decimal(fields.get(key, 'NaN'))
            return x if x.is_finite() and abs(x) < INVALID_READING else None
        v, amps = valid('VOLT'), valid('CURR')
        ma = amps.scaleb(3) if amps is not None else None
        values = {'Voltage': v, 'Current': ma,
                  'Power': v * ma if v is not None and ma is not None else None}
        for metric in metrics:
            result[ch, metric] = values[metric]
    return result


class Recording:
    def __init__(self, dev, folder, channels, metrics, interval, save):
        if not math.isfinite(interval) or not .05 <= interval <= 3600:
            raise ValueError('采样间隔范围为 0.05 到 3600 秒。')
        self.layout = prepare(dev, channels, metrics)
        self.channels, self.metrics, self.interval = channels, metrics, interval
        self.count = 0
        self.origin = None
        self.path = self.file = None
        if save:
            stamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
            self.path = Path(folder) / f'Scope_{stamp}.csv'
            self.file = self.path.open('x', encoding='utf-8-sig', newline='')
            try:
                self.writer = csv.writer(self.file)
                self.writer.writerow(['Channel', 'Point', 'Time', 'LocalTime', *metrics])
                self.writer.writerow(['', '', 's', 'ISO 8601', *(METRICS[k][1] for k in metrics)])
                self.file.flush()
            except Exception:
                self.close()
                raise

    def sample(self, dev):
        before = monotonic()
        stamp = datetime.now().astimezone().isoformat(timespec='milliseconds')
        data = spot(dev, self.channels, self.metrics, self.layout)
        if self.origin is None:
            self.origin = before
        elapsed = before - self.origin
        self.count += 1
        if self.file:
            for ch in self.channels:
                self.writer.writerow([f'CH{ch}', self.count, f'{elapsed:.6f}', stamp,
                                      *(data[ch, key] for key in self.metrics)])
            self.file.flush()
        return self.count, elapsed, data

    def close(self):
        if self.file:
            self.file.close()


class Worker:
    """One VISA owner. Commands and reads are serialized off the Tk thread."""
    def __init__(self, connect):
        self.connect = connect
        self.commands = Queue()
        self.events = Queue()
        self.closing = Event()
        self.thread = Thread(target=self.run, daemon=True)
        self.thread.start()

    def submit(self, command, *args):
        self.commands.put((command, args))

    def run(self):
        while not self.closing.is_set():
            cmd, args = self.commands.get()
            if cmd == 'quit':
                break
            if cmd != 'connect':
                self.events.put(('error', '仪器未连接，请重新连接。'))
                continue
            try:
                with self.connect() as (dev, identity):
                    self.session(dev, identity)
            except Exception as exc:
                self.events.put(('error', str(exc) or type(exc).__name__))

    def session(self, dev, identity):
        def status():
            require_scan_idle(dev)
            states = {ch: inspect_channel(dev, ch) for ch in (1, 2)}
            self.events.put(('state', (identity, states)))

        status()
        rec = None
        due = check = 0
        try:
            while not self.closing.is_set():
                try:
                    cmd, args = self.commands.get(timeout=max(0, due - monotonic()) if rec else None)
                except Empty:
                    if monotonic() >= check:
                        require_scan_idle(dev)
                        if any(not read_output(dev, ch) for ch in rec.channels):
                            raise RuntimeError('采集通道输出已关闭，记录已停止。')
                        require_no_error(dev, '采集中检查')
                        check = monotonic() + 1
                    tick = monotonic()
                    self.events.put(('point', rec.sample(dev)))
                    due = max(tick + rec.interval, monotonic())
                    continue
                if cmd == 'quit':
                    break
                if cmd == 'both':
                    # Attempt both outputs even if a subsequent file close fails.
                    _, problems = disable_outputs(dev)
                    if problems:
                        raise RuntimeError('。'.join(problems))
                if cmd in ('stop', 'both') and rec:
                    rec.close()
                    rec = None
                    self.events.put(('stopped', '采集已停止，输出保持原状态。'))
                if cmd == 'both':
                    self.events.put(('notice', '两路输出均已关闭'))
                elif cmd == 'scan' and not rec:
                    from .scan import acquire
                    acquire(self, dev, identity, *args)
                    if self.closing.is_set():
                        break
                elif cmd == 'start' and not rec:
                    try:
                        rec = Recording(dev, *args)
                    except (ValueError, OSError) as exc:
                        status()
                        self.events.put(('rejected', str(exc)))
                        continue
                    due = check = 0
                    self.events.put(('started', (rec.channels, rec.metrics, rec.path)))
                    continue
                elif cmd == 'change':
                    change(dev, *args)
                    self.events.put(('notice', f'CH{args[0]} 已更新并核对'))
                status()
        finally:
            if rec:
                rec.close()

    def close(self):
        self.closing.set()
        self.submit('quit')
