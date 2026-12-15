"""Optional scope window. Can run on its own or with the console as owner."""
from pathlib import Path
from queue import Empty
import math
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from b2962b_axes import TimeWindow, unit_picker
from b2962b_console_view import APP_VERSION, ConsoleView
from b2962b_image import ImageMenu
from b2962b_output_control import TARGETS, resolve_folder
from b2962b_scan_form import scan_checkbox_style
from b2962b_window import center_dialog, show_main_window
from .engine import METRICS, Worker
from .plot import ScopePlot


class Scope:
    def __init__(self, win, connect, folder, target, demo=False, *, scan=False, auto_close=False, auto_export=False):
        self.win = win
        self.win.title(f'B2962B 实时波形 · {"模拟器 · " if demo else ""}{APP_VERSION}')
        self.base = Path(folder).resolve()
        self.folder = tk.StringVar(win, str(self.base))
        self.interval = tk.StringVar(win, '0.2')
        self.save = tk.BooleanVar(win, True)
        self.scan = scan
        self.auto_close = tk.BooleanVar(win, auto_close)
        self.auto_export = tk.BooleanVar(win, auto_export)
        self.iv = tk.BooleanVar(win, True)
        self.last_export = None
        self.windows = {False: '30', True: '自动'}
        self.metrics = {k: tk.BooleanVar(win, k == 'Current') for k in METRICS}
        self.busy, self.running, self.closing = True, False, False
        self.states = {}
        self.count = 0
        self.selected = ()
        self.edits, self.info, self.apply, self.switch = {}, {}, {}, {}
        self.vars = []
        self.pending = 'connect'
        self.layout(target, demo)
        self.set_mode(scan)
        self.worker = Worker(connect)
        win.protocol('WM_DELETE_WINDOW', self.close)
        self.worker.submit('connect')
        win.after(40, self.poll)

    def layout(self, target, demo):
        w = self.win
        def row(parent=w):
            frame = ttk.Frame(parent, padding=(16, 6))
            frame.pack(fill='x')
            return frame

        def button(parent, title, action, role='Soft'):
            return ttk.Button(parent, text=title, command=action, style=f'Form.Console.{role}.TButton')

        head = row()
        ttk.Label(head, text='实时波形' + ('  ·  模拟数据' if demo else ''),
                  font=('Microsoft YaHei UI', 14, 'bold')).pack(side='left')
        self.identity = ttk.Label(head, text='正在连接…')
        self.identity.pack(side='left', padx=8)
        self.stop = button(head, '停止采集', lambda: self.send('stop'), 'Stop')
        self.start = button(head, '开始采集', self.begin, 'Blue')
        self.refresh = button(head, '刷新状态', lambda: self.send('refresh' if self.states else 'connect'))
        self.refresh.pack(side='left', padx=(0, 6))
        for widget in (self.stop, self.start):
            widget.pack(side='right', padx=(8, 0))
        style = ttk.Style(w)
        checkstyle = 'Scope.' + scan_checkbox_style(w)
        style.map(checkstyle, background=[('disabled', '#F3F5F9'), ('!disabled', '#F3F5F9')],
                  foreground=[('disabled', '#526176')])
        modes = row()
        self.fixed_button = button(modes, '固定偏置', lambda: self.set_mode(False))
        self.scan_button = button(modes, '扫描同步', lambda: self.set_mode(True))
        for widget in (self.fixed_button, self.scan_button):
            widget.pack(side='left', padx=(0, 4))
        self.timing = ttk.Frame(modes)
        ttk.Label(self.timing, text='采样间隔 (s)').pack(side='left')
        interval = ttk.Entry(self.timing, width=7, textvariable=self.interval)
        interval.pack(side='left', padx=(6, 12))
        ttk.Label(self.timing, text='电脑计时').pack(side='left')
        self.vars.append(interval)
        self.after_scan = ttk.Frame(modes)
        ttk.Label(self.after_scan, text='仪器计时   ·   扫描完成后').pack(side='left')
        for label, var in [('关闭两路输出', self.auto_close), ('导出常规 IV', self.auto_export)]:
            box = ttk.Checkbutton(self.after_scan, text=label, variable=var, style=checkstyle)
            box.pack(side='left', padx=(8, 0))
            self.vars.append(box)
        self.show_iv = ttk.Checkbutton(modes, text='显示 I–V', variable=self.iv,
                                       style=checkstyle, command=self.redraw_axes)
        self.show_iv.pack(side='right')
        if demo:
            self.trigger = button(modes, '模拟触发', lambda: self.worker.submit('trigger'))
            self.trigger.pack(side='right', padx=4)

        controls = row()
        self.target = ttk.Combobox(controls, state='readonly', width=12, values=list(TARGETS))
        self.target.set(target)
        self.target.pack(side='left', padx=(0, 14))
        self.unit_boxes = {}
        for key, var in self.metrics.items():
            check = ttk.Checkbutton(controls, text=METRICS[key][0], variable=var,
                                    style=checkstyle, command=self.update_controls)
            check.pack(side='left', padx=(0, 2))
            box = unit_picker(controls, key, METRICS[key][1], self.redraw_axes)
            box.pack(side='left', padx=(0, 12))
            self.unit_boxes[key] = box
            self.vars.append(check)
        self.hold = button(controls, '冻结显示', self.toggle_hold)
        self.hold.state(['disabled'])
        self.hold.pack(side='right')
        self.span = TimeWindow(controls, None, self.redraw_axes)
        self.span.pack(side='right', padx=(4, 10))
        ttk.Label(controls, text='时窗 (s)').pack(side='right')

        bottom = ttk.Frame(w)
        bottom.pack(side='bottom', fill='x')
        self.plot = ScopePlot(w)
        self.image_menu = ImageMenu(self.plot, self.plot.snapshot, self.folder.get, 'B2962B_Scope')
        self.plot.pack(fill='both', expand=True, padx=16, pady=4)
        stats = row(bottom)
        self.stats = ttk.Label(stats)
        self.stats.pack(side='left')
        self.off = button(stats, '关闭两路输出', lambda: self.send('both'), 'Stop')
        self.off.pack(side='right')
        for ch in (1, 2):
            bar = row(bottom)
            ttk.Label(bar, text=f'CH{ch}', font=('Microsoft YaHei UI', 10, 'bold')).pack(side='left')
            self.info[ch] = ttk.Label(bar, text='状态未确认')
            self.info[ch].pack(side='left', padx=10)
            self.switch[ch] = button(bar, '开启输出', lambda c=ch: self.switch_output(c))
            self.switch[ch].pack(side='right')
            self.apply[ch] = button(bar, '应用电压', lambda c=ch: self.set_voltage(c))
            self.apply[ch].pack(side='right', padx=8)
            self.edits[ch] = ttk.Entry(bar, width=12)
            self.edits[ch].pack(side='right')
            ttk.Label(bar, text='目标 (V)  ').pack(side='right')

        bar = row(bottom)
        save = ttk.Checkbutton(bar, text='保存波形 CSV', variable=self.save, style=checkstyle)
        save.pack(side='left')
        choose = button(bar, '选择文件夹', self.choose)
        choose.pack(side='right')
        entry = ttk.Entry(bar, textvariable=self.folder)
        entry.pack(side='left', expand=True, fill='x', padx=10)
        self.vars.extend((save, choose, entry))
        self.path = ttk.Label(bottom, padding=(16, 0), text='新记录会写入独立文件。请先导出需要保留的仪器扫描结果。')
        self.path.pack(fill='x')
        self.feedback = ttk.Label(bottom, padding=(16, 6), text='正在连接…')
        self.feedback.pack(fill='x')
        w.bind('<Configure>', self.wrap, add='+')
        w.update_idletasks()
        w.minsize(max(810, head.winfo_reqwidth()+32, controls.winfo_reqwidth()+8), max(570, w.winfo_reqheight()-95))

    def wrap(self, event):
        if event.widget is self.win:
            for label in (self.feedback, self.path):
                label.configure(wraplength=max(200, event.width-36))

    def set_mode(self, scan):
        if self.running or self.pending:
            return
        if scan != self.scan:
            self.span.commit()
            self.windows[self.scan] = self.span.get()
        self.scan = scan
        self.timing.pack_forget()
        self.after_scan.pack_forget()
        (self.after_scan if scan else self.timing).pack(side='left', padx=(12, 0))
        self.span.set(self.windows[scan])
        self.span.commit()
        self.redraw_axes()
        self.start.configure(text='启动扫描' if scan else '开始采集')
        self.stop.configure(text='终止扫描' if scan else '停止采集')
        for widget, selected in [(self.fixed_button, not scan), (self.scan_button, scan)]:
            role = 'Blue' if selected else 'Soft'
            widget.configure(style=f'Form.Console.{role}.TButton')
        if self.plot.rows:
            self.note('保留上一轮曲线，下一次启动时更新。')
        else:
            if self.states:
                self.note('扫描同步使用仪器已有设置。' if scan else '固定直流电压源可调压。停止采集不会关闭输出。')
            self.stats.configure(text='等待扫描  ·  使用已下发的触发参数' if scan else '等待采集  ·  电脑计时')
        self.update_controls()

    def redraw_axes(self):
        self.plot.show_iv = self.iv.get()
        self.plot.span = self.span.seconds
        self.plot.units = {key: box.get() for key, box in self.unit_boxes.items()}
        self.plot.draw()

    def toggle_hold(self):
        self.plot.hold()
        self.hold.configure(text='恢复显示' if self.plot.frozen is not None else '冻结显示')
        if self.plot.frozen is not None:
            self.note('已冻结画面。采集和已开启的 CSV 保存仍在继续。')
        else:
            self.note('已恢复显示。')

    def choose(self):
        path = filedialog.askdirectory(parent=self.win, initialdir=self.folder.get())
        if path:
            self.folder.set(path)

    def note(self, msg, error=False):
        self.feedback.configure(text=msg, foreground='#AD2630' if error else '#344D66')

    def update_controls(self):
        ready = bool(self.states) and not self.busy
        idle = not self.running and not self.busy
        def allow(widget, ok):
            widget.configure(state='normal' if ok else 'disabled')
        allow(self.fixed_button, idle or not self.scan)
        allow(self.scan_button, idle or self.scan)
        allow(self.start, ready and idle)
        allow(self.stop, self.running and not self.busy)
        allow(self.off, ready)
        locked = self.scan and self.running
        allow(self.refresh, not self.busy and not locked)
        if hasattr(self, 'trigger'):
            allow(self.trigger, locked and ready)
        pair = ('Voltage', 'Current')
        allow(self.show_iv, all(self.metrics[k].get() for k in pair)
              or bool(self.plot.rows and all(k in self.plot.metrics for k in pair)))
        self.refresh.configure(text='刷新状态' if self.states else '重新连接')
        self.target.configure(state='readonly' if idle else 'disabled')
        for widget in self.vars:
            allow(widget, idle)
        for ch in (1, 2):
            st = self.states.get(ch)
            voltage = not self.scan and st and st.fixed and st.source.mode == 'VOLT'
            allow(self.edits[ch], voltage)
            allow(self.apply[ch], ready and voltage)
            allow(self.switch[ch], ready and not locked and (st.on or st.fixed or (self.scan and st)))
            on = st and st.on
            self.switch[ch].configure(text='关闭输出' if on else '开启输出',
                                      style='Form.Console.Stop.TButton' if on else 'Form.Console.Soft.TButton')
            if not st:
                self.info[ch].configure(text='未确认')
                continue
            unit = 'V' if st.source.mode == 'VOLT' else 'A'
            kind = '直流' if st.fixed else f'{st.mode} / {st.shape}'
            self.info[ch].configure(text=f'{"已开启" if on else "已关闭"}   ·   {kind}   ·   设定 {st.source.level:.8g} {unit}',
                                    foreground='#087353' if on else '#526176')

    def send(self, cmd, *args):
        if not self.busy and not self.closing:
            self.busy = True
            self.pending = cmd
            self.update_controls()
            self.worker.submit(cmd, *args)

    def begin(self):
        self.span.commit()
        keys = tuple(key for key, var in self.metrics.items() if var.get())
        try:
            channels = TARGETS[self.target.get()]
            if not keys:
                raise ValueError('请至少选择一种测量量。')
            if not self.scan:
                interval = float(self.interval.get())
                if not math.isfinite(interval) or not .05 <= interval <= 3600:
                    raise ValueError('间隔需在 0.05 到 3600 秒之间。')
            writing = self.save.get() or (self.scan and self.auto_export.get())
            folder = resolve_folder(self.folder.get(), self.base) if writing else None
            for ch in channels:
                if not self.states[ch].on:
                    raise ValueError(f'请先开启 CH{ch} 输出。')
                if not self.scan and not self.states[ch].fixed:
                    raise ValueError(f'CH{ch} 不是固定直流偏置，请切换到「扫描同步」。')
        except (ValueError, OSError) as e:
            self.note(str(e), True)
            return
        if self.scan:
            msg = (f'{self.target.get()} 将按仪器当前参数启动，清空所选通道的 Trace 并覆盖上一轮扫描结果。'
                   '\n请核对已下发的扫描范围、限值和触发方式。'
                   + ('\n本次不保存波形 CSV。' if not self.save.get() else '')
                   + '\n\n确认启动扫描？')
            if messagebox.askyesno('启动同步扫描', msg, parent=self.win, default='no'):
                self.send('scan', folder, channels, keys, self.save.get(),
                          self.auto_close.get(), self.auto_export.get())
            return
        if not self.save.get() and not messagebox.askyesno('仅预览', '未开启 CSV 保存，波形仅保留在内存中。继续？',
                                                           parent=self.win, default='no'):
            return
        self.send('start', folder, channels, keys, interval, self.save.get())

    def switch_output(self, ch):
        st = self.states[ch]
        if st.on:
            if self.running and ch in self.selected:
                self.note('请先停止采集，或用「关闭两路输出」停止并关闭。', True)
                return
            self.send('change', ch, st, 'off')
        elif messagebox.askyesno(f'开启 CH{ch}', st.source.describe()+f'\n模式  {st.mode} / {st.shape}\n\n确认开启 CH{ch} 输出？',
                                  parent=self.win, default='no'):
            self.send('change', ch, st, 'scan_on' if self.scan else 'on')

    def set_voltage(self, ch):
        try:
            value = float(self.edits[ch].get())
            if not math.isfinite(value) or abs(value)>210:
                raise ValueError
        except ValueError:
            self.note('请输入有效的目标电压 (V)。', True)
            return
        st = self.states[ch]
        effect = '输出已开启，电压将立即改变。' if st.on else '输出已关闭，仅修改设定值。'
        msg = (f'CH{ch}    {st.source.level:.9g} V  →  {value:.12g} V\n{effect}\n'
               f'{st.source.describe()}\n\n请确认器件允许该电压。仅修改当前电平，不修改扫描触发电平。')
        if messagebox.askyesno('确认应用电压', msg, default='no', parent=self.win):
            self.send('change', ch, st, 'voltage', value)

    def poll(self):
        redraw = False
        try:
            while True:
                name, result = self.worker.events.get_nowait()
                if name == 'point':
                    self.count, elapsed, data = result
                    self.plot.rows.append((elapsed, {k: float(v) if v is not None else None for k,v in data.items()}))
                    redraw = True
                elif name == 'batch':
                    counts, totals, rows = result
                    self.plot.rows.extend(rows)
                    self.count = sum(counts.values())
                    labels = (f'CH{ch}  {counts[ch]}/{total} 点' for ch, total in totals.items())
                    self.stats.configure(text='仪器时间   ·   ' + '   ·   '.join(labels))
                    redraw = True
                elif name == 'exported':
                    self.last_export = result
                    self.path.configure(text=self.path.cget('text') + f'   ·   IV   {result}')
                elif name == 'state':
                    identity, self.states = result
                    self.identity.configure(text='已连接  '+(identity.split(',')+['', '', ''])[2][:20])
                    self.busy = self.closing
                    if self.pending in ('refresh', 'connect'):
                        self.note('扫描同步使用仪器已有设置。' if self.scan else '固定直流电压源可调压。停止采集不会关闭输出。')
                    self.pending = None
                elif name == 'started':
                    channels, metrics, path = result
                    self.count = 0
                    self.selected = channels
                    self.running, self.busy = True, self.closing
                    self.plot.reset(channels, metrics)
                    self.hold.configure(text='冻结显示')
                    self.hold.state(['!disabled'])
                    self.pending = None
                    self.stats.configure(text='等待首个采样点…')
                    self.path.configure(text=f'波形 CSV   {path}' if path else '未保存波形 CSV')
                    self.note('扫描中，按仪器触发采样。终止扫描会保留已采点，保持输出。' if self.scan
                              else '正在采集。时间为电脑发起查询的相对时间，功率由实测电压和电流计算。')
                elif name == 'stopped':
                    self.running = False
                    self.busy = True
                    self.pending = 'finished'
                    self.hold.state(['disabled'])
                    self.plot.frozen = None
                    self.hold.configure(text='冻结显示')
                    self.plot.draw()
                    if not self.count:
                        self.stats.configure(text='本轮未采到数据')
                    self.note(result)
                elif name == 'warning':
                    self.note(result, True)
                elif name == 'rejected':
                    self.note(f'采集未启动。{result}', True)
                elif name == 'notice':
                    self.note(result)
                elif name == 'error':
                    self.busy = self.running = False
                    self.states = {}
                    self.pending = None
                    self.identity.configure(text='连接已释放')
                    self.plot.frozen = None
                    self.hold.configure(text='冻结显示')
                    self.hold.state(['disabled'])
                    self.plot.draw()
                    self.note(f'操作中止，输出状态请核对面板。{result}', True)
                if name not in ('point', 'batch'):
                    self.update_controls()
        except Empty:
            pass
        if redraw and not self.scan:
            rate = f'{(self.count-1)/elapsed:.2f} 点/s' if elapsed > 0 else '—'
            self.stats.configure(text=f'每通道 {self.count} 点    ·    {elapsed:.2f} s    ·    平均 {rate}')
        if redraw and self.plot.frozen is None:
            self.plot.draw()
        if self.closing and not self.worker.thread.is_alive():
            self.win.destroy()
            return
        self.win.after(60, self.poll)

    def close(self):
        if self.closing:
            return
        if self.running or self.busy or any(st.on for st in self.states.values()):
            action = '终止扫描' if self.scan else '停止采集'
            if not messagebox.askyesno('退出实时波形', f'退出会{action}并关闭文件，不主动关闭输出。确认退出？',
                                       default='no', parent=self.win):
                return
        self.closing = self.busy = True
        self.update_controls()
        self.worker.close()
        self.note('正在结束采集并关闭文件…')


def open_linked(root, connect, folder, target, demo=False, **options):
    dialog = tk.Toplevel(root)
    dialog.withdraw()
    dialog.transient(root)
    try:
        panel = Scope(dialog, connect, folder, target, demo, **options)
        center_dialog(dialog, root)
        dialog.deiconify()
        dialog.grab_set()
        dialog.focus_set()
        root.wait_window(dialog)
        return panel.last_export
    finally:
        if dialog.winfo_exists():
            if 'panel' in locals():
                panel.worker.close()
            dialog.destroy()


def standalone(connect, folder, demo=False):
    root = tk.Tk()
    root.withdraw()
    ConsoleView._configure_styles(root)
    Scope(root, connect, folder, 'CH1', demo)
    show_main_window(root)
    root.mainloop()
