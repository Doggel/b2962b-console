"""Native desktop layout for the B2962B control console."""

import tkinter as tk
from PIL import Image, ImageDraw, ImageTk
from tkinter import font, messagebox, ttk

from b2962b_scan_form import scan_checkbox_style
from b2962b_window import ScrollableFrame, Tooltip, align_buttons


APP_VERSION = 'v2.2.0'
BG = '#F3F5F9'
SURFACE = '#FFFFFF'
INK = '#192333'
MUTED = '#526176'
BORDER = '#DFE5ED'
PRIMARY = '#065FCC'
SUCCESS = '#087353'
DANGER = '#B12632'
FONT = 'Microsoft YaHei UI'


def _button_styles(root, style):
    # Stretch only the center of each background. Native ttk still handles
    # keyboard focus, state changes, sizing, shortcuts and accessibility.
    if not hasattr(root, "console_images"):
        root.console_images = {}
    radius = max(5, round(root.winfo_fpixels('5p')))
    # Tk tiles the center of a nine-slice image, issuing a draw per tile
    # on Windows. Keep the center larger than a typical button at this DPI.
    width, height = 32 * radius, 9 * radius

    def tile(color):
        if color not in root.console_images:
            image = Image.new('RGBA', (width * 4, height * 4))
            ImageDraw.Draw(image).rounded_rectangle((0, 0, width * 4 - 1, height * 4 - 1), radius * 4, fill=color)
            root.console_images[color] = ImageTk.PhotoImage(
                image.resize((width, height), Image.Resampling.LANCZOS), master=root)
        return root.console_images[color]

    for role, fg, normal, hover, pressed in (
        ('Blue', SURFACE, PRIMARY, '#0454B6', '#003E90'),
        ('Soft', '#124F9E', '#E6F0FF', '#D6E7FF', '#C4DBFA'),
        ('Stop', DANGER, '#FFEBED', '#FFDDE0', '#FFC9CE'),
    ):
        name = f'Console.{role}.TButton'
        element = f'Console.{role}.surface'
        if element not in style.element_names():
            style.element_create(element, 'image', tile(normal), ('disabled', tile('#F0F2F6')),
                                 ('pressed', tile(pressed)), ('active', tile(hover)),
                                 border=radius + 1, padding=0, width=1, height=1, sticky='nsew')
        style.layout(name, [(element, {'sticky': 'nsew', 'children': [
            ('Button.padding', {'sticky': 'nsew', 'children': [
                ('Button.focus', {'sticky': 'nsew', 'children': [
                    ('Button.label', {'sticky': 'nsew'})]})]})]})])
        style.configure(name, foreground=fg, background=SURFACE, padding=(10, 6),
                        anchor='center', focusthickness=1, focuscolor=fg, width=-9)
        style.map(name, foreground=[('disabled', '#606C7E')],
                  background=[('disabled', SURFACE), ('!disabled', SURFACE)])
        form = f'Form.{name}'
        style.map(form, background=[('disabled', BG), ('!disabled', BG)])


def _sweep_icon(parent):
    # A staircase sweep echoes the voltage steps in the scan editor.
    size = round(parent.winfo_fpixels('28p'))
    image = Image.new('RGBA', (160, 160))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, 159, 159), 38, fill=PRIMARY)
    draw.line([(23, 119), (52, 119), (52, 92), (80, 92), (80, 65),
               (108, 65), (108, 38), (137, 38)], fill=SURFACE, width=10, joint='curve')
    return ImageTk.PhotoImage(image.resize((size, size), Image.Resampling.LANCZOS), master=parent)


class ConsoleView:
    def __init__(self, root, targets, folder, actions):
        self.target = tk.StringVar(root, 'CH1')
        self.destination = tk.StringVar(root, str(folder))
        self.connection = tk.StringVar(root, '正在连接 B2962B…')
        self.instrument_state = tk.StringVar(root)
        self.parameter_summary = tk.StringVar(root, '设置源、步长、限值与触发条件')
        self.feedback = tk.StringVar(root, '正在读取仪器状态…')
        self.progress_text = tk.StringVar(root, '未启动扫描')
        self.scan_hint = tk.StringVar(root, '正在读取仪器状态…')
        self.auto_export = tk.BooleanVar(root, False)
        self.auto_close_outputs = tk.BooleanVar(root, False)
        self.output_labels = {}
        self.output_buttons = {}
        self.menu_controls = {}
        self.flex_rows = []
        self._configure_styles(root)
        checkbox_style = f'Console.{scan_checkbox_style(root)}'
        style = ttk.Style(root)
        style.configure(checkbox_style, background=SURFACE)
        style.map(checkbox_style, background=[('active', SURFACE), ('!active', SURFACE)])

        caption = 'B2962B 控制台 · 模拟器' if 'simulate_trigger' in actions else 'B2962B 控制台'
        root.title(f'{caption} {APP_VERSION}')
        root.configure(background=BG)
        header = ttk.Frame(root, style='Console.Header.TFrame', padding=(20, 12))
        header.pack(fill='x')
        self.icon = _sweep_icon(header)
        ttk.Label(header, image=self.icon, style='Console.Card.TLabel').grid(
            row=0, column=0, rowspan=2, padx=(0, 12))
        header.columnconfigure(1, weight=1)
        ttk.Label(header, text=caption, style='Console.Title.TLabel').grid(row=0, column=1, sticky='w')
        self.refresh = ttk.Button(header, text='刷新状态', command=actions['refresh'],
                                  style='Console.Soft.TButton')
        self.refresh.grid(row=0, column=2, rowspan=2, sticky='e', padx=(18, 0))
        Tooltip(self.refresh, '重新读取仪器连接、扫描进度和两路输出状态。')
        status_row = ttk.Frame(header, style='Console.Header.TFrame')
        status_row.grid(row=1, column=1, sticky='w', pady=(1, 0))
        self.connection_label = ttk.Label(status_row, textvariable=self.connection, style='Console.HeaderInfo.TLabel')
        self.connection_label.grid(row=0, column=0, sticky='w')
        self.instrument_label = ttk.Label(status_row, textvariable=self.instrument_state,
                                          style='Console.HeaderInfo.TLabel', justify='left')

        status = ttk.Frame(root, padding=(18, 8), style='Console.Status.TFrame')
        status.pack(fill='x', side='bottom')
        self.feedback_label = ttk.Label(status, textvariable=self.feedback, style='Console.Status.TLabel',
                                        justify='left', wraplength=680)
        self.feedback_label.pack(fill='x')

        em = font.Font(root=root, family=FONT, size=10).measure('参')
        scroll = ScrollableFrame(root, width=max(850, 62 * em), height=max(548, 34 * em), background=BG,
                                 style='Console.TFrame', padding=(16, 12, 16, 4))
        scroll.pack(fill='both', expand=True)
        content = scroll.interior
        setup_body = self._section(content, '设置参数')
        summary, setup_row = self._paired_row(setup_body)
        self.parameter_label = ttk.Label(summary, textvariable=self.parameter_summary,
                                         style='Console.Muted.TLabel', justify='left')
        self.parameter_label.pack(anchor='w')
        self.reset = self._button(setup_row, '恢复默认参数', actions['reset'])
        Tooltip(self.reset, '确认后复位仪器，恢复 CH1 和 CH2 的仪器初始设置。')
        self.setup = self._button(setup_row, '扫描参数', actions['setup'])
        Tooltip(self.setup, '打开双通道设置，可编辑扫描参数、导入或保存 TOML。')

        output_row = self._section(content, '通道输出')
        self.output_row = output_row
        self.channel_rows = []
        for channel in (1, 2):
            channel_row = ttk.Frame(output_row, style='Console.Card.TFrame')
            self.channel_rows.append(channel_row)
            ttk.Label(channel_row, text=f'CH{channel}', style='Console.Channel.TLabel').pack(side='left')
            status = ttk.Label(channel_row, text='未确认', style='Console.Unknown.TLabel')
            status.pack(side='left', padx=(8, 6))
            self.output_labels[channel] = status
            channel_actions = ttk.Frame(channel_row, style='Console.Card.TFrame')
            channel_actions.pack(side='right')
            on = self._button(channel_actions, '开启输出', lambda ch=channel: actions['on'](ch))
            off = self._button(channel_actions, '关闭输出', lambda ch=channel: actions['off'](ch), role='Stop')
            Tooltip(on, f'核对源模式和初始值后开启 CH{channel} 输出。')
            Tooltip(off, f'关闭 CH{channel} 的仪器输出。')
            self.output_buttons[channel] = on, off
        self.output_divider = ttk.Separator(output_row, orient='vertical', style='Console.Vertical.TSeparator')
        self.auto_close_check = ttk.Checkbutton(output_row, text='扫描完成后关闭两路输出',
                                                variable=self.auto_close_outputs, style=checkbox_style)
        Tooltip(self.auto_close_check, '勾选后，本轮扫描结束时关闭 CH1 和 CH2，包括仅用作偏置的通道。')
        self.output_actions = output_actions = ttk.Frame(output_row, style='Console.Card.TFrame')
        self.open_both = self._button(output_actions, '开启两路输出', actions['open_both'])
        self.close_both = self._button(output_actions, '关闭两路输出', actions['close_both'], role='Stop')
        Tooltip(self.open_both, '一次核对 CH1 和 CH2 的设定值和限值，开启尚未开启的输出。')
        Tooltip(self.close_both, '先结束正在进行的扫描，再关闭 CH1 和 CH2 输出。')

        scan_body = self._section(content, '扫描')
        scan_row, scan_actions = self._paired_row(scan_body)
        ttk.Label(scan_row, text='扫描与导出通道', style='Console.Card.TLabel').pack(side='left', padx=(0, 8))
        self.pick = ttk.Combobox(scan_row, textvariable=self.target, values=list(targets), width=13,
                                 state='readonly', style='Console.TCombobox')
        self.pick.pack(side='left')
        self.pick.bind('<<ComboboxSelected>>', actions['target_changed'])
        scroll.bind_combobox(self.pick)
        self.waveform = self._button(scan_actions, '实时波形', actions['waveform'])
        Tooltip(self.waveform, '打开实时波形，选择固定偏置连续采集或仪器同步扫描。')
        self.stop = self._button(scan_actions, '终止扫描', actions['stop'], role='Stop')
        Tooltip(self.stop, '结束本轮采集，输出可继续保持开启。')
        self.start = self._button(scan_actions, '启动扫描', actions['start'], role='Blue')
        align_buttons((self.start, self.stop, self.waveform))
        Tooltip(self.start, '启动所选通道的扫描。设置为外部触发时，仪器会等待相应信号。')
        self.scan_hint_label = ttk.Label(scan_body, textvariable=self.scan_hint,
                                         style='Console.Muted.TLabel', justify='left')
        self.scan_hint_label.pack(fill='x', pady=(6, 0))
        progress_row = ttk.Frame(scan_body, style='Console.Card.TFrame')
        progress_row.pack(fill='x', pady=(9, 0))
        self.progress_label = ttk.Label(progress_row, textvariable=self.progress_text,
                                        style='Console.Card.TLabel', justify='left')
        self.progress_label.pack(side='right', padx=(12, 0))
        track = ttk.Frame(progress_row, height=max(11, em // 2), style='Console.Card.TFrame')
        track.pack(side='left', fill='x', expand=True)
        self.progress = ttk.Progressbar(track, mode='determinate', maximum=100,
                                        style='Console.Horizontal.TProgressbar')
        self.progress.place(relwidth=1, relheight=1)

        export_body = self._section(content, '导出与查看')
        export_row, export_actions = self._paired_row(export_body)
        ttk.Label(export_row, text='保存到', style='Console.Card.TLabel').pack(side='left', padx=(0, 8))
        self.folder_entry = ttk.Entry(export_row, textvariable=self.destination, width=20, style='Console.TEntry')
        self.folder_entry.pack(side='left', fill='x', expand=True)
        self.export = self._button(export_actions, '导出 CSV', actions['export'])
        Tooltip(self.export, '将所选通道最近一轮已采集的数据写入 CSV。')
        self.folder_button = self._button(export_actions, '选择文件夹…', actions['folder'])
        Tooltip(self.folder_button, '选择 CSV 文件的保存位置。')
        export_options, results_row = self._paired_row(export_body, top=6)
        self.auto_export_check = ttk.Checkbutton(export_options, text='扫描完成后自动导出',
                                                 variable=self.auto_export, style=checkbox_style)
        self.auto_export_check.pack(anchor='w')
        Tooltip(self.auto_export_check, '启动时记住所选通道和保存位置。仪器完成本轮扫描后自动保存 CSV。')
        self.open_csv = self._button(results_row, '打开 CSV 绘图…', actions['open_csv'])
        Tooltip(self.open_csv, '选择已有的双通道 GFET CSV，生成转移曲线和狄拉克点。')
        self.view_latest = self._button(results_row, '查看本次结果', actions['view_latest'])
        align_buttons(*self.output_buttons.values(), (self.setup, self.reset), (self.open_both, self.close_both),
                      (self.folder_button, self.export), (self.view_latest, self.open_csv))
        Tooltip(self.view_latest, '读取本轮已导出的双通道 CSV，打开 GFET 图像和数值明细。')
        self._menus(root, targets, actions)

        self.stacked = None
        root.bind('<Configure>', self._set_wrap, add='+')
        scroll.canvas.bind('<Configure>', lambda event: self._reflow(event.width), add='+')
        root.update_idletasks()
        self._reflow(scroll.canvas.winfo_reqwidth())
        root.update_idletasks()
        scroll.canvas.configure(height=content.winfo_reqheight() + 8)
        root.minsize(max(430, 31 * em, scan_actions.winfo_reqwidth() + 82,
                         self.channel_rows[0].winfo_reqwidth() + 82, header.winfo_reqwidth()),
                     max(340, 16 * em))

    def _set_wrap(self, event):
        if event.widget is self.feedback_label.winfo_toplevel():
            self._configure_changed(self.feedback_label, wraplength=max(100, event.width - 36))
            self._layout_status(event.width)

    def _layout_status(self, width):
        if not self.instrument_state.get():
            self.instrument_label.grid_remove()
            return
        available = width - self.refresh.winfo_reqwidth() - self.icon.width() - 80
        remaining = available - self.connection_label.winfo_reqwidth() - 14
        stacked = remaining < 150
        self.instrument_label.grid(row=int(stacked), column=int(not stacked), sticky='w',
                                   padx=0 if stacked else (14, 0))
        self._configure_changed(self.instrument_label, wraplength=max(100, available if stacked else remaining))

    def _reflow(self, width):
        self._configure_changed(self.progress_label, wraplength=max(120, width - 190))
        for label in (self.parameter_label, self.scan_hint_label):
            self._configure_changed(label, wraplength=max(100, width - 64))
        for left, right in self.flex_rows:
            stacked = width - 64 < left.winfo_reqwidth() + right.winfo_reqwidth() + 12
            left.grid(row=0, column=0, columnspan=2 if stacked else 1, sticky='ew')
            right.grid(row=1 if stacked else 0, column=0 if stacked else 1,
                       columnspan=2 if stacked else 1, sticky='e',
                       padx=0 if stacked else (12, 0), pady=(6, 0) if stacked else 0)
        first, second = self.channel_rows
        needed = first.winfo_reqwidth() + second.winfo_reqwidth() + 25
        stacked = width - 64 < needed
        if self.stacked == stacked:
            return
        self.stacked = stacked
        first.grid(row=0, column=0, sticky='ew', columnspan=3 if stacked else 1)
        if stacked:
            self.output_divider.grid_remove()
            second.grid(row=1, column=0, columnspan=3, sticky='ew', pady=(6, 0))
            self.auto_close_check.grid(row=2, column=0, columnspan=3, sticky='w', pady=(8, 0))
            self.output_actions.grid(row=3, column=0, columnspan=3, sticky='e', pady=(6, 0))
        else:
            self.output_divider.grid(row=0, column=1, sticky='ns', padx=12, pady=3)
            second.grid(row=0, column=2, columnspan=1, sticky='ew', pady=0)
            self.auto_close_check.grid(row=1, column=0, columnspan=1, sticky='w', pady=(8, 0))
            self.output_actions.grid(row=1, column=2, columnspan=1, sticky='e', pady=(8, 0))
        for column in (0, 2):
            self.output_row.columnconfigure(column, weight=1, uniform='' if stacked else 'outputs')

    def _paired_row(self, section, *, top=0):
        pair = ttk.Frame(section, style='Console.Card.TFrame')
        pair.pack(fill='x', pady=(top, 0))
        pair.columnconfigure(0, weight=1)
        left = ttk.Frame(pair, style='Console.Card.TFrame')
        right = ttk.Frame(pair, style='Console.Card.TFrame')
        self.flex_rows.append((left, right))
        return left, right

    @staticmethod
    def _configure_changed(widget, **options):
        changes = {key: value for key, value in options.items() if str(widget.cget(key)) != str(value)}
        if changes:
            widget.configure(**changes)

    @staticmethod
    def _set_text(variable, value):
        if variable.get() != value:
            variable.set(value)

    def set_control(self, widget, enabled, *, active_state='normal'):
        self._configure_changed(widget, state=active_state if enabled else 'disabled')
        for menu, index in self.menu_controls.get(widget, ()):
            state = 'normal' if enabled else 'disabled'
            if str(menu.entrycget(index, 'state')) != state:
                menu.entryconfigure(index, state=state)

    def set_progress(self, text, percent=0, *, outcome='running'):
        self._set_text(self.progress_text, text)
        style = {'running': 'Console.Horizontal.TProgressbar',
                 'complete': 'Console.Complete.Horizontal.TProgressbar',
                 'incomplete': 'Console.Incomplete.Horizontal.TProgressbar'}[outcome]
        self._configure_changed(self.progress, style=style)
        if float(self.progress.cget('value')) != percent:
            self.progress.configure(value=percent)

    def set_output(self, channel, state, controls_busy, idle):
        text, style = {True: ('已开启', 'Console.On.TLabel'), False: ('已关闭', 'Console.Off.TLabel'),
                       None: ('未确认', 'Console.Unknown.TLabel')}[state]
        self._configure_changed(self.output_labels[channel], text='●  ' + text, style=style)
        on, off = self.output_buttons[channel]
        self.set_control(on, not controls_busy and idle and state is False)
        self.set_control(off, not controls_busy and state is not False)

    def set_connection(self, text, status, connected=False):
        self._set_text(self.connection, '●  ' + text)
        self._configure_changed(self.connection_label,
                                style='Console.Online.TLabel' if connected else 'Console.HeaderInfo.TLabel')
        self._set_text(self.instrument_state, status)
        self._layout_status(self.connection_label.winfo_toplevel().winfo_width())

    def set_feedback(self, message, error=False):
        self._set_text(self.feedback, message)
        self._configure_changed(self.feedback_label, style='Console.Error.TLabel' if error else 'Console.Status.TLabel')

    def _menus(self, root, targets, actions):
        bar = tk.Menu(root)
        files = tk.Menu(bar, tearoff=False)
        instrument = tk.Menu(bar, tearoff=False)
        outputs = tk.Menu(bar, tearoff=False)
        scan = tk.Menu(bar, tearoff=False)
        for label, menu in (('文件', files), ('仪器', instrument), ('通道输出', outputs), ('扫描', scan)):
            bar.add_cascade(label=label, menu=menu, underline=0)
        root.configure(menu=bar)

        def add(menu, button, label, shortcut='', key=None):
            menu.add_command(label=label, command=button.invoke, accelerator=shortcut)
            self.menu_controls.setdefault(button, []).append((menu, menu.index('end')))
            if key:
                root.bind(key, lambda event: button.invoke(), add='+')

        add(files, self.open_csv, '打开 CSV 绘图…', 'Ctrl+O', '<Control-o>')
        add(files, self.view_latest, '查看本次结果')
        files.add_separator()
        add(files, self.folder_button, '选择导出文件夹…')
        add(files, self.export, '导出 CSV')
        files.add_checkbutton(label='扫描完成后自动导出', variable=self.auto_export)
        self.menu_controls[self.auto_export_check] = [(files, files.index('end'))]
        files.add_separator()
        files.add_command(label='退出', command=actions['exit'])
        add(instrument, self.refresh, '刷新状态', 'F5', '<F5>')
        instrument.add_command(label='查看当前状态', command=lambda: self._show_status(root))
        instrument.add_separator()
        add(instrument, self.setup, '扫描参数')
        add(instrument, self.reset, '恢复默认参数')
        if 'simulate_trigger' in actions:
            instrument.add_separator()
            instrument.add_command(label='发送模拟触发信号', command=actions['simulate_trigger'])
        for channel, (on, off) in self.output_buttons.items():
            add(outputs, on, f'开启 CH{channel} 输出')
            add(outputs, off, f'关闭 CH{channel} 输出')
        outputs.add_separator()
        add(outputs, self.open_both, '开启两路输出')
        add(outputs, self.close_both, '关闭两路输出')
        outputs.add_checkbutton(label='扫描完成后关闭两路输出', variable=self.auto_close_outputs)
        self.menu_controls[self.auto_close_check] = [(outputs, outputs.index('end'))]
        for target in targets:
            scan.add_radiobutton(label=f'扫描与导出通道 · {target}', variable=self.target, value=target,
                                 command=lambda: actions['target_changed'](None))
            self.menu_controls.setdefault(self.pick, []).append((scan, scan.index('end')))
        scan.add_separator()
        add(scan, self.start, '启动扫描')
        add(scan, self.stop, '终止扫描')
        add(scan, self.waveform, '实时波形')
        scan.add_command(label='实时波形 · 扫描同步', command=actions['scan_trace'])

    def _show_status(self, root):
        output = ' · '.join(f'CH{channel} {label.cget("text")}' for channel, label in self.output_labels.items())
        lines = (self.connection.get(), self.instrument_state.get(), output, self.progress_text.get(),
                 self.scan_hint.get(), self.feedback.get())
        messagebox.showinfo('仪器和扫描状态', '\n'.join(line for line in lines if line), parent=root)

    @staticmethod
    def _section(parent, title):
        section = ttk.Frame(parent, style='Console.Card.TFrame', padding=(16, 10))
        section.pack(fill='x', pady=(0, 8))
        ttk.Label(section, text=title, style='Console.Section.TLabel').pack(anchor='w', pady=(0, 8))
        body = ttk.Frame(section, style='Console.Card.TFrame')
        body.pack(fill='x')
        return body

    @staticmethod
    def _button(parent, text, command, role='Soft'):
        return ttk.Button(parent, text=text, command=command, style=f'Console.{role}.TButton')

    @staticmethod
    def _configure_styles(root):
        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('.', font=(FONT, 10), background=BG, foreground=INK)
        style.configure('Console.TFrame', background=BG)
        style.configure('Console.Header.TFrame', background=SURFACE)
        style.configure('Console.Card.TFrame', background=SURFACE, bordercolor=BORDER, relief='flat')
        style.configure('Console.Vertical.TSeparator', background=BORDER, darkcolor=BORDER, lightcolor=BORDER)
        style.configure('Console.Status.TFrame', background=BG)
        style.configure('Console.Title.TLabel', background=SURFACE, foreground=INK, font=(FONT, 15, 'bold'))
        style.configure('Console.HeaderInfo.TLabel', background=SURFACE, foreground=MUTED)
        style.configure('Console.Online.TLabel', background=SURFACE, foreground=SUCCESS)
        style.configure('Console.Card.TLabel', background=SURFACE, foreground=INK)
        style.configure('Console.Muted.TLabel', background=SURFACE, foreground=MUTED)
        style.configure('Console.Section.TLabel', background=SURFACE, foreground=INK, font=(FONT, 12, 'bold'))
        style.configure('Console.Channel.TLabel', background=SURFACE, foreground=INK, font=(FONT, 10, 'bold'))
        style.configure('Console.On.TLabel', background=SURFACE, foreground=SUCCESS)
        style.configure('Console.Off.TLabel', background=SURFACE, foreground=MUTED)
        style.configure('Console.Unknown.TLabel', background=SURFACE, foreground='#744A1F')
        style.configure('Console.Status.TLabel', background=BG, foreground=INK)
        style.configure('Console.Error.TLabel', background=BG, foreground='#932E2E')
        for field in ('TEntry', 'TCombobox'):
            style.configure(field, padding=(6, 4), fieldbackground=SURFACE, background=SURFACE,
                            bordercolor='#A4B1C3', lightcolor=SURFACE, darkcolor=SURFACE,
                            arrowcolor=MUTED)
            style.map(field, fieldbackground=[('disabled', BG), ('readonly', SURFACE)],
                      bordercolor=[('focus', PRIMARY), ('active', PRIMARY)],
                      background=[('active', '#E6F0FF'), ('readonly', SURFACE)])
        # Clam uses white text for focused readonly boxes. Our field stays
        # white when the popup is dismissed, even without a selected range.
        style.map('TCombobox', foreground=[('disabled', MUTED), ('!disabled', INK)],
                  selectforeground=[('focus', INK), ('!focus', INK)],
                  selectbackground=[('focus', '#D6E7FF'), ('!focus', SURFACE)])
        style.configure('TLabelframe', bordercolor=BORDER, relief='solid', borderwidth=1)
        style.configure('TLabelframe.Label', font=(FONT, 10, 'bold'))
        style.configure('TNotebook', borderwidth=0, tabmargins=0, bordercolor=BORDER, lightcolor=BG, darkcolor=BG)
        style.configure('TNotebook.Tab', padding=(16, 5), borderwidth=0)
        style.map('TNotebook.Tab', padding=[('selected', (16, 5)), ('!selected', (16, 5))],
                  background=[('selected', PRIMARY), ('!selected', '#E4EAF2')],
                  foreground=[('selected', SURFACE), ('!selected', INK)])
        style.configure('TMenubutton', background=SURFACE, bordercolor=BORDER, padding=(10, 5))
        for prefix, color in (('Console', PRIMARY), ('Console.Complete', SUCCESS),
                              ('Console.Incomplete', '#AA6C1E')):
            style.configure(f'{prefix}.Horizontal.TProgressbar', background=color, troughcolor=BORDER,
                            bordercolor=BORDER, borderwidth=0, lightcolor=color, darkcolor=color, thickness=5)
        _button_styles(root, style)
