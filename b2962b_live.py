"""Read per-channel B2962B trace data and optionally append measured samples to disk."""

import csv
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from b2962b_configure import measurement_enabled, require_no_error
from visa_read_iv import INVALID_READING


class LiveCapture:
    def __init__(self, totals, folder, metrics=('Current',), on_batch=None):
        self.metrics = metrics
        self.on_batch = on_batch
        self.fields = [code for code, key in (('VOLT', 'Voltage'), ('CURR', 'Current'))
                       if key in metrics or 'Power' in metrics]
        if not self.fields or set(metrics) - {'Voltage', 'Current', 'Power'}:
            raise ValueError('请选择测量量。')
        self.totals = totals
        stamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        prefix = 'Live_I_t' if metrics == ('Current',) else 'Live_Scan'
        self.path = Path(folder) / f'{prefix}_{stamp}.csv' if folder else None
        self.offsets = dict.fromkeys(totals, 0)
        self.restore_commands = []
        self.error = None
        self.write_error = None
        self.finished = False

    @staticmethod
    def send(instrument, command):
        instrument.write(command)
        require_no_error(instrument, command)

    def prepare(self, instrument):
        if not instrument.query(':FORM?').strip().upper().startswith('ASC'):
            raise RuntimeError('实时波形需要 ASCII 数据格式，请先检查仪器的 I/O 设置。')
        elements = instrument.query(':FORM:ELEM:SENS?').strip()
        restore = []
        for ch, total in self.totals.items():
            for field in self.fields:
                if not measurement_enabled(instrument, ch, field):
                    label = '电流' if field == 'CURR' else '电压'
                    raise ValueError(f'CH{ch} 未启用测量{label}，请核对采集项或重新下发参数。')
            capacity = int(instrument.query(f':TRAC{ch}:POIN?'))
            if total is None or total > capacity:
                raise RuntimeError(f'CH{ch} 实时采集需要有限点数，当前 Trace 容量为 {capacity} 点。')
            feed = instrument.query(f':TRAC{ch}:FEED?').strip()
            control = instrument.query(f':TRAC{ch}:FEED:CONT?').strip()
            timestamp = instrument.query(f':TRAC{ch}:TST:FORM?').strip()
            restore.append((ch, feed, control, timestamp))
        if self.path:
            units = {'Current': 'mA', 'Voltage': 'V', 'Power': 'mW'}
            with self.path.open('x', encoding='utf-8-sig', newline='') as file:
                csv.writer(file).writerows([('Channel', 'Point', 'Time', *self.metrics),
                                             ('', '', 's', *(units[k] for k in self.metrics))])
        try:
            self.restore_commands.append(f':FORM:ELEM:SENS {elements}')
            self.send(instrument, ':FORM:ELEM:SENS ' + ','.join(self.fields + ['TIME']))
            for ch, feed, control, timestamp in restore:
                self.restore_commands.extend((
                    f':TRAC{ch}:FEED:CONT NEV', f':TRAC{ch}:FEED {feed}',
                    f':TRAC{ch}:TST:FORM {timestamp}', f':TRAC{ch}:FEED:CONT {control}',
                ))
                for setting in ('FEED:CONT NEV', 'CLE', 'FEED SENS', 'TST:FORM ABS', 'FEED:CONT NEXT'):
                    self.send(instrument, f':TRAC{ch}:{setting}')
        except Exception as error:
            self.finish(instrument)
            if self.error:
                raise RuntimeError(f'{error}。{self.error}') from error
            raise

    def read(self, instrument, *, drain=False, completed=False):
        if self.finished:
            return
        problems = []
        if self.write_error is None:
            for ch, total in self.totals.items():
                try:
                    self.read_channel(instrument, ch, drain)
                    if completed and self.offsets[ch] != total:
                        raise RuntimeError(f'CH{ch} 已记录 {self.offsets[ch]}/{total} 点，实时文件点数不足。')
                except Exception as error:
                    if self.write_error is not None:
                        break
                    problems.append(str(error) or type(error).__name__)
        self.error = self.write_error or ('。'.join(problems) if problems else None)
        if drain:
            self.finish(instrument)

    def read_channel(self, instrument, ch, drain):
        available = int(instrument.query(f':TRAC{ch}:POIN:ACT?'))
        if not self.offsets[ch] <= available <= self.totals[ch]:
            raise RuntimeError(f'CH{ch} 的 Trace 缓冲区点数异常。')
        while self.offsets[ch] < available:
            offset = self.offsets[ch]
            size = min(available - offset, 4096)
            values = instrument.query(f':TRAC{ch}:DATA? {offset},{size}').strip().split(',')
            stride = len(self.fields) + 1
            if len(values) != size * stride:
                require_no_error(instrument, f'读取 CH{ch} Trace')
                raise RuntimeError(f'CH{ch} 返回的 Trace 数据长度不符。')
            rows, samples = [], []
            for row in range(size):
                start = stride * row
                index = offset + row + 1
                timestamp = Decimal(values[start + stride - 1])
                if not timestamp.is_finite() or not 0 <= timestamp < INVALID_READING:
                    raise RuntimeError(f'CH{ch} 第 {index} 点的仪器时间戳无效。')
                measured = {}
                for i, code in enumerate(self.fields):
                    value = Decimal(values[start + i])
                    if value.is_finite() and abs(value) < INVALID_READING:
                        measured[code] = value
                volts, amps = measured.get('VOLT'), measured.get('CURR')
                ma = amps.scaleb(3) if amps is not None else None
                data = {'Voltage': volts, 'Current': ma,
                        'Power': volts * ma if volts is not None and ma is not None else None}
                rows.append((f'CH{ch}', index, timestamp, *(data[k] for k in self.metrics)))
                samples.append((float(timestamp), {(ch, k): float(data[k]) if data[k] is not None else None
                                                    for k in self.metrics}))
            try:
                if self.path:
                    with self.path.open('a', encoding='utf-8', newline='') as file:
                        csv.writer(file).writerows(rows)
            except OSError as error:
                self.write_error = f'实时 CSV 写入失败：{error}'
                raise
            self.offsets[ch] += size
            if self.on_batch:
                self.on_batch(ch, self.offsets.copy(), samples)
            if not drain:
                break

    def finish(self, instrument):
        problems = []
        for command in self.restore_commands:
            try:
                self.send(instrument, command)
            except Exception as error:
                problems.append(str(error) or type(error).__name__)
        self.restore_commands.clear()
        self.finished = True
        if problems:
            self.error = '。'.join(filter(None, (self.error, '仪器 Trace 设置恢复未确认：' + problems[0])))
