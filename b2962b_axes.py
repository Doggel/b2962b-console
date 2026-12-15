"""Display-only controls shared by spot monitoring and scan-synchronous traces."""
import math
from tkinter import ttk

from b2962b_window import Tooltip


# Factors convert from the units in memory and CSV, never from the prior display.
SCALES = {
    'Current': {'A': .001, 'mA': 1., 'μA': 1e3, 'nA': 1e6, 'pA': 1e9},
    'Voltage': {'V': 1., 'mV': 1e3, 'μV': 1e6},
    'Power': {'W': .001, 'mW': 1., 'μW': 1e3, 'nW': 1e6, 'pW': 1e9},
}


def unit_picker(parent, metric, initial, redraw):
    box = ttk.Combobox(parent, state='readonly', width=4, values=tuple(SCALES[metric]))
    box.set(initial)
    box.bind('<<ComboboxSelected>>', lambda event: redraw())
    Tooltip(box, '切换纵轴和读数的单位。CSV 仍按原单位保存。')
    return box


def parse_seconds(text):
    value = float(text.strip())
    if not math.isfinite(value) or value <= 0:
        raise ValueError('时窗应为大于零的秒数。')
    return value


class TimeWindow(ttk.Combobox):
    """Editable seconds, with optional auto-fit mode for finite scans."""
    def __init__(self, parent, initial, redraw):
        self.auto = initial is None
        presets = ('5', '10', '30', '60', '120', '300', '600')
        super().__init__(parent, width=8, values=(('自动',) if self.auto else ()) + presets)
        self.seconds = initial
        self.accepted = '自动' if self.auto else str(initial)
        self.set(self.accepted)
        self.redraw = redraw
        for event in ('<<ComboboxSelected>>', '<Return>', '<KP_Enter>', '<FocusOut>'):
            self.bind(event, self.commit)
        self.bind('<Escape>', lambda event: self.set(self.accepted))
        Tooltip(self, '可输入任意正数秒，如 0.5 或 45。按回车或移开焦点生效，Esc 取消。')

    def commit(self, event=None):
        text = self.get().strip()
        try:
            seconds = None if self.auto and text == '自动' else parse_seconds(text)
        except ValueError:
            self.set(self.accepted)
            self.bell()
            return
        self.accepted = text
        if seconds != self.seconds:
            self.seconds = seconds
            self.redraw()


def time_tick(value, span, divisions):
    # A fixed tenth of a second makes sub-second ticks repeat.
    if not value:
        return '0'
    digits = max(1, math.ceil(math.log10(divisions) - math.log10(span)) + 1)
    if digits > 6 or abs(value) >= 1e7:
        return f'{value:.7g}'
    return f'{value:.{digits}f}'.rstrip('0').rstrip('.')
