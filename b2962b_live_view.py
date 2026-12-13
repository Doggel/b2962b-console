"""Display the latest recorded current samples without instrument I/O."""

import tkinter as tk
from tkinter import font, messagebox, ttk

from b2962b_window import align_buttons, center_dialog


class WaveformWindow:
    COLORS = {1: '#14589B', 2: '#B45029'}
    DASHES = {1: (), 2: (7, 4)}

    def __init__(self, owner, start, stop):
        self.owner = owner
        self.samples = {}
        self.window = window = tk.Toplevel(owner)
        window.withdraw()
        window.title('实时波形 · 电流随时间')
        window.transient(owner)
        window.protocol('WM_DELETE_WINDOW', window.withdraw)
        panel = ttk.Frame(window, padding=14, style='Console.Card.TFrame')
        panel.pack(fill='both', expand=True)
        self.axis_font = font.Font(root=window, font=ttk.Style(window).lookup('TLabel', 'font'))

        toolbar = ttk.Frame(panel, style='Console.Card.TFrame')
        toolbar.pack(fill='x', pady=(0, 8))
        self.start = ttk.Button(toolbar, text='启动实时记录', command=start, style='Console.Blue.TButton')
        self.stop = ttk.Button(toolbar, text='终止扫描', command=stop, style='Console.Stop.TButton')
        align_buttons((self.start, self.stop))
        self.status = ttk.Label(panel, text='等待启动', style='Console.Section.TLabel', justify='left')
        self.status.pack(fill='x')
        self.plan = ttk.Label(panel, style='Console.Card.TLabel', justify='left')
        self.plan.pack(fill='x', pady=(4, 0))
        self.hint = ttk.Label(panel, style='Console.Muted.TLabel', justify='left')
        self.hint.pack(fill='x', pady=(0, 8))

        self.legend = {}
        legend_row = ttk.Frame(panel, style='Console.Card.TFrame')
        legend_row.pack(fill='x', pady=(0, 4))
        for ch in self.COLORS:
            key = ttk.Frame(legend_row, style='Console.Card.TFrame')
            key.pack(anchor='w')
            swatch = tk.Canvas(key, width=36, height=14, bg='#FFFFFF', highlightthickness=0)
            swatch.pack(side='left', padx=(0, 5))
            swatch.create_line(2, 7, 34, 7, fill=self.COLORS[ch], dash=self.DASHES[ch], width=2)
            self.legend[ch] = ttk.Label(key, text=f'CH{ch}  — mA', style='Console.Card.TLabel')
            self.legend[ch].pack(side='left')

        self.folder = ttk.Label(panel, style='Console.Muted.TLabel', justify='left', wraplength=700)
        self.folder.pack(side='bottom', fill='x', pady=(8, 0))
        self.canvas = tk.Canvas(panel, width=720, height=300, bg='#FFFFFF', highlightthickness=1,
                                highlightbackground='#D7E0EA')
        self.canvas.pack(fill='both', expand=True)
        self.canvas.bind('<Configure>', lambda event: self.draw())
        panel.bind('<Configure>', self._wrap, add='+')
        self.canvas.bind('<Map>', lambda event: self.draw(), add='+')

        bar = tk.Menu(window)
        self.record_menu = tk.Menu(bar, tearoff=False)
        bar.add_cascade(label='记录', menu=self.record_menu, underline=0)
        self.record_menu.add_command(label='启动实时记录', command=self.start.invoke)
        self.record_menu.add_command(label='终止扫描', command=self.stop.invoke)
        self.record_menu.add_command(label='查看当前读数和状态', command=self.show_status)
        window.configure(menu=bar)
        window.minsize(500, 370)
        center_dialog(window, owner)

    def _wrap(self, event):
        width = max(100, event.width - 28)
        for label in (self.status, self.plan, self.hint, self.folder):
            if str(label.cget('wraplength')) != str(width):
                label.configure(wraplength=width)

    def show(self):
        self.window.deiconify()
        self.window.lift()
        self.window.after_idle(self.draw)

    def set_controls(self, can_start, can_stop):
        for index, (button, enabled) in enumerate(((self.start, can_start), (self.stop, can_stop))):
            state = 'normal' if enabled else 'disabled'
            if str(button.cget('state')) != state:
                button.configure(state=state)
                self.record_menu.entryconfigure(index, state=state)

    def preview(self, targets, totals, folder, hint):
        points = '预计点数待确认'
        if totals:
            points = ' · '.join(f'CH{ch} 预计 {count} 点' if count else f'CH{ch} 未确认有限点数'
                                for ch, count in totals.items())
        self._label(self.plan, f'{targets}  ·  {points}\n保存到  {folder or "主界面未填写文件夹"}')
        if hint.startswith('可启动'):
            hint = '输出已开启。启动会清空所选通道的仪器 Trace 缓冲区。'
        self._label(self.hint, hint)

    def show_status(self):
        labels = (self.status, *self.legend.values(), self.plan, self.hint, self.folder)
        messagebox.showinfo('实时读数和状态', '\n'.join(label.cget('text') for label in labels),
                            parent=self.window)

    @staticmethod
    def _label(label, text):
        if label.cget('text') != text:
            label.configure(text=text)

    def start_failed(self, error):
        self.status.configure(text='实时记录未启动')
        self.folder.configure(text=error)

    def update(self, capture):
        if capture is not None:
            self.samples = {ch: tuple(rows) for ch, rows in capture.recent.items()}
            points = '  ·  '.join(f'CH{ch} {count}/{capture.totals[ch]} 点' for ch, count in capture.offsets.items())
            stage = '记录已结束' if capture.finished else '正在记录'
            if capture.error:
                stage = '有读取或保存异常'
            self.status.configure(text=f'{stage}  ·  {points}')
            details = str(capture.path) if capture.error is None else f'{capture.error}\n{capture.path}'
            self.folder.configure(text=details)
            for ch, label in self.legend.items():
                rows = self.samples.get(ch, ())
                reading = rows[-1][1] if rows else None
                value = f'{reading:.6g} mA' if reading is not None else ('读数无效' if rows else '— mA')
                self._label(label, f'CH{ch}  {value}')
        self.draw()

    def draw(self):
        canvas = self.canvas
        if not canvas.winfo_viewable():
            return
        width, height = canvas.winfo_width(), canvas.winfo_height()
        line_height = self.axis_font.metrics('linespace')
        text_options = {'font': self.axis_font}
        left = self.axis_font.measure('-9.999e+99') + 12
        top, right, bottom = line_height + 10, width - left // 2, height - 2 * line_height - 14
        if right <= left or bottom <= top:
            return
        canvas.delete('all')
        canvas.create_text(left, top // 2, text='电流 (mA)', anchor='w', fill='#17273B', **text_options)
        canvas.create_text((left + right) / 2, height - line_height // 2 - 5,
                           text='各通道自首个采样点起的时间 (s)', fill='#506176', **text_options)
        if not any(self.samples.values()):
            canvas.create_text(width / 2, height / 2, text='等待电流数据', fill='#506176', **text_options)
            return

        samples = self.samples
        valid = [value for rows in samples.values() for _, value in rows if value is not None]
        times = [time for rows in samples.values() for time, _ in rows]
        x0, x1 = min(times), max(times)
        if x1 == x0:
            x1 = x0 + 1
        y0, y1 = (min(valid), max(valid)) if valid else (0, 1)
        margin = (y1 - y0) * 0.08 if y1 > y0 else max(abs(y0) * 0.02, 1e-9)
        y0, y1 = y0 - margin, y1 + margin

        divisions = max(1, min(5, (right - left) // left, (bottom - top) // (line_height + 6)))
        for i in range(divisions + 1):
            x = left + (right - left) * i / divisions
            y = bottom - (bottom - top) * i / divisions
            canvas.create_line(left, y, right, y, fill='#E1E8F0')
            canvas.create_line(x, top, x, bottom, fill='#EDF2F6')
            canvas.create_text(left - 8, y, text=f'{y0 + (y1 - y0) * i / divisions:.4g}',
                               anchor='e', fill='#506176', **text_options)
            canvas.create_text(x, bottom + 7, text=f'{x0 + (x1 - x0) * i / divisions:.5g}',
                               anchor='n', fill='#506176', **text_options)
        for ch, rows in samples.items():
            color = self.COLORS[ch]
            segments = [[]]
            for time, value in rows:
                if value is None:
                    if segments[-1]:
                        segments.append([])
                    continue
                x = left + (time - x0) * (right - left) / (x1 - x0)
                y = bottom - (value - y0) * (bottom - top) / (y1 - y0)
                segments[-1].extend((x, y))
            for segment in segments:
                if len(segment) > 2:
                    canvas.create_line(segment, fill=color, dash=self.DASHES[ch], width=2)
                elif segment:
                    x, y = segment
                    canvas.create_oval(x - 2, y - 2, x + 2, y + 2, fill=color, outline='')
