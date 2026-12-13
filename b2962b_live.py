"""Read per-channel B2962B trace data and append current samples to disk."""

from collections import deque
import csv
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from b2962b_configure import require_no_error
from visa_read_iv import INVALID_READING


class LiveCapture:
    def __init__(self, totals, folder):
        self.totals = totals
        stamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        self.path = Path(folder) / f'Live_I_t_{stamp}.csv'
        self.offsets = dict.fromkeys(totals, 0)
        self.recent = {ch: deque(maxlen=5000) for ch in totals}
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
            if instrument.query(f':SENS{ch}:FUNC:STAT? "CURR"').strip().upper() not in ('1', 'ON'):
                raise RuntimeError(f'请在扫描参数中勾选 CH{ch} 的「测量电流」并重新下发。')
            capacity = int(instrument.query(f':TRAC{ch}:POIN?'))
            if total is None or total > capacity:
                raise RuntimeError(f'CH{ch} 实时采集需要有限点数，当前 Trace 容量为 {capacity} 点。')
            feed = instrument.query(f':TRAC{ch}:FEED?').strip()
            control = instrument.query(f':TRAC{ch}:FEED:CONT?').strip()
            timestamp = instrument.query(f':TRAC{ch}:TST:FORM?').strip()
            restore.append((ch, feed, control, timestamp))
        with self.path.open('x', encoding='utf-8-sig', newline='') as file:
            csv.writer(file).writerows([('Channel', 'Point', 'Time', 'Current'), ('', '', 's', 'mA')])
        try:
            self.restore_commands.append(f':FORM:ELEM:SENS {elements}')
            self.send(instrument, ':FORM:ELEM:SENS CURR,TIME')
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
            if len(values) != size * 2:
                require_no_error(instrument, f'读取 CH{ch} Trace')
                raise RuntimeError(f'CH{ch} 返回的 Trace 数据长度不符。')
            rows, samples = [], []
            for row in range(size):
                raw_current, raw_time = values[2 * row:2 * row + 2]
                index = offset + row + 1
                current, timestamp = Decimal(raw_current), Decimal(raw_time)
                if not timestamp.is_finite() or not 0 <= timestamp < INVALID_READING:
                    raise RuntimeError(f'CH{ch} 第 {index} 点的仪器时间戳无效。')
                current_ma = current.scaleb(3) if current.is_finite() and abs(current) < INVALID_READING else None
                rows.append((f'CH{ch}', index, timestamp, current_ma))
                samples.append((float(timestamp), float(current_ma) if current_ma is not None else None))
            try:
                with self.path.open('a', encoding='utf-8', newline='') as file:
                    csv.writer(file).writerows(rows)
            except OSError as error:
                self.write_error = f'实时 CSV 写入失败：{error}'
                raise
            self.offsets[ch] += size
            self.recent[ch].extend(samples)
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
