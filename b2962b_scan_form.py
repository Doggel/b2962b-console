"""Editable B2962B scan parameters backed by the existing SCPI planner."""

import json
import math
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import tomllib

from b2962b_configure import TRIGGERS, build_plan
from b2962b_window import ScrollableFrame, Tooltip, align_buttons, center_dialog


SOURCES = {'电压源': 'voltage', '电流源': 'current'}
MODES = {'线性扫描': 'linear', '对数扫描': 'log', '列表扫描': 'list', '固定偏置': 'fixed'}
TRIGGER_CHOICES = sorted(TRIGGERS, key=lambda name: (name.startswith('EXT'), len(name), name))
TOML_FILE_TYPES = [('TOML 参数文件', '*.toml'), ('所有文件', '*.*')]


def scan_checkbox(parent, **options):
    """Use the native Windows checkmark throughout the scan form."""
    style_name = scan_checkbox_style(parent)
    return ttk.Checkbutton(parent, style=style_name, **options)


def scan_checkbox_style(window):
    style = ttk.Style(window)
    name = 'ScanForm.TCheckbutton'
    indicator = 'ScanForm.indicator'
    if 'vista' not in style.theme_names():
        return 'TCheckbutton'
    if indicator not in style.element_names():
        style.element_create(indicator, 'from', 'vista', 'Checkbutton.indicator')
        layout = style.layout('TCheckbutton')

        def replace_indicator(elements):
            for index, (element, options) in enumerate(elements):
                if element == 'Checkbutton.indicator':
                    elements[index] = (indicator, options)
                elif 'children' in options:
                    replace_indicator(options['children'])

        replace_indicator(layout)
        style.layout(name, layout)
    return name


def read_template(path):
    return tomllib.loads(path.read_text(encoding='utf-8-sig'))


def write_preset(path, profile):
    """Write the scan schema's booleans, numbers, strings and arrays to TOML."""
    def section(values, header=''):
        if header:
            yield f'\n[{header}]\n'
        for key, value in values.items():
            if not isinstance(value, dict):
                yield f'{key} = {json.dumps(value, ensure_ascii=False, allow_nan=False)}\n'
        for key, value in values.items():
            if isinstance(value, dict):
                yield from section(value, f'{header}.{key}' if header else key)

    contents = ''.join(section(profile))
    temp = NamedTemporaryFile(dir=path.parent, delete=False, mode='w', encoding='utf-8')
    temp_path = Path(temp.name)
    try:
        with temp:
            temp.write(contents)
        temp_path.replace(path)
    finally:
        temp_path.unlink(missing_ok=True)


def read_last_profile(preference, template):
    try:
        profile = json.loads(preference.read_text(encoding='utf-8'))
        build_plan(profile)
        return profile
    except (OSError, ValueError, TypeError):
        return read_template(template)


class ChannelFields:
    def __init__(self, scroll, channel):
        self.scroll = scroll
        page = scroll.interior
        self.channel = channel
        self.fields = {}
        self.widgets = {}
        self.labels = {}
        self.errors = {}
        self.loaded = {}
        self.stacked = None
        self.enabled = tk.BooleanVar(page)
        self.round_trip = tk.BooleanVar(page)
        self.pulse = tk.BooleanVar(page)
        self.measure_voltage = tk.BooleanVar(page)
        self.measure_current = tk.BooleanVar(page)
        scan_checkbox(page, text=f'下发 CH{channel} 参数', variable=self.enabled).grid(
            column=0, row=0, columnspan=2, sticky='w', pady=(0, 7))
        self.source = source = ttk.LabelFrame(page, text='源与扫描', padding=9)
        self.sense = sense = ttk.LabelFrame(page, text='测量与定时', padding=9)
        source.grid(row=1, column=0, sticky='nsew', padx=(0, 6))
        sense.grid(row=1, column=1, sticky='new', padx=(6, 0))
        for column in range(2):
            page.columnconfigure(column, weight=1)
        for section in (source, sense):
            section.columnconfigure(1, weight=1)

        self.add(source, 0, 'source', '源模式', SOURCES)
        self.add(source, 1, 'mode', '扫描方式', MODES)
        self.add(source, 2, 'initial', '初始输出')
        self.add(source, 3, 'compliance', '限值')
        self.add(source, 4, 'start', '起点')
        self.add(source, 5, 'stop', '终点')
        self.add(source, 6, 'step', '步长')
        self.add(source, 7, 'points', '点数')
        self.add(source, 8, 'values', '列表值（逗号分隔）')
        self.widgets['round_trip'] = scan_checkbox(source, text='往返扫描', variable=self.round_trip)
        self.widgets['round_trip'].grid(row=18, column=0, columnspan=2, sticky='w', pady=2)
        self.widgets['pulse'] = scan_checkbox(source, text='脉冲输出', variable=self.pulse,
                                               command=self.update_fields)
        self.widgets['pulse'].grid(row=20, column=0, columnspan=2, sticky='w', pady=2)
        self.add(source, 11, 'delay_s', '脉冲延时 (s)')
        self.add(source, 12, 'width_s', '脉冲宽度 (s)')

        measure = ttk.Frame(sense)
        measure.grid(row=0, column=0, columnspan=2, sticky='w')
        scan_checkbox(measure, text='测量电压', variable=self.measure_voltage).pack(side='left', padx=(0, 6))
        scan_checkbox(measure, text='测量电流', variable=self.measure_current).pack(side='left')
        self.add(sense, 1, 'wire', '接线方式', ('2', '4'))
        self.add(sense, 2, 'nplc', '积分时间 (NPLC 或 auto)')
        self.trigger_choices = ttk.Button(sense, style='Form.Console.Soft.TButton', command=self.toggle_trigger, takefocus=True)
        self.trigger_choices.grid(row=6, column=0, columnspan=2, sticky='w', pady=(6, 0))
        self.advanced = ttk.Frame(sense)
        self.advanced.columnconfigure(1, weight=1)
        self.advanced.grid(row=7, column=0, columnspan=2, sticky='ew', pady=(6, 0))
        self.add(self.advanced, 0, 'trigger_source', '源触发', TRIGGER_CHOICES)
        self.add(self.advanced, 1, 'trigger_acquire', '测量触发', TRIGGER_CHOICES)
        self.add(self.advanced, 2, 'period_s', '定时周期 (s)')
        self.add(self.advanced, 3, 'source_delay_s', '源触发延时 (s)')
        self.add(self.advanced, 4, 'acquire_delay_s', '测量触发延时 (s)')
        self.add(self.advanced, 5, 'source_count', '源触发次数')
        self.add(self.advanced, 6, 'acquire_count', '测量触发次数')
        self.add(self.advanced, 7, 'repeat', '重复次数')
        label_width = max(label.winfo_reqwidth() for label in self.labels.values()
                          if label.master in (sense, self.advanced)) + 8
        sense.columnconfigure(0, minsize=label_width)
        self.advanced.columnconfigure(0, minsize=label_width)
        ttk.Label(self.advanced, text='触发次数留空时按本轮点数计算。\nBUS、INT 和 EXT 需要相应触发事件。',
                  justify='left').grid(row=16, column=0, columnspan=2, sticky='w', pady=(8, 0))

    def reflow(self, width):
        page = self.source.master
        stacked = width < self.source.winfo_reqwidth() + self.sense.winfo_reqwidth() + 38
        if self.stacked == stacked:
            return
        self.stacked = stacked
        self.source.grid_configure(columnspan=2 if stacked else 1, padx=0 if stacked else (0, 6))
        self.sense.grid_configure(row=2 if stacked else 1, column=0 if stacked else 1,
                                  columnspan=2 if stacked else 1, padx=0 if stacked else (6, 0),
                                  pady=(8, 0) if stacked else 0)

    def toggle_trigger(self):
        self.show_trigger(not self.advanced.winfo_manager())

    def show_trigger(self, visible):
        if visible:
            self.advanced.grid()
        else:
            self.advanced.grid_remove()
        action = '收起' if visible else '展开'
        self.trigger_choices.configure(text=f'{action}高级触发与定时')

    def add(self, pane, row, key, label, options=None):
        self.labels[key] = ttk.Label(pane, text=label)
        self.labels[key].grid(row=2 * row, column=0, sticky='w', padx=(0, 8), pady=2)
        value = self.fields[key] = tk.StringVar(pane)
        if options:
            widget = ttk.Combobox(pane, textvariable=value, values=list(options), width=16, state='readonly')
            widget.bind('<<ComboboxSelected>>', lambda event: self.update_fields())
            self.scroll.bind_combobox(widget)
        else:
            widget = ttk.Entry(pane, textvariable=value, width=18, style='ScanField.TEntry')
            widget.bind('<FocusOut>', lambda event: self.validate_field(key))
        widget.grid(row=2 * row, column=1, sticky='ew', pady=2)
        self.widgets[key] = widget
        self.errors[key] = ttk.Label(pane, foreground='#932E2E', justify='left', wraplength=240)
        self.errors[key].grid(row=2 * row + 1, column=0, columnspan=2, sticky='w')
        self.errors[key].grid_remove()

    def load(self, values):
        self.loaded = values
        default_source = 'voltage' if self.channel == 1 else 'current'
        default_mode = 'linear' if self.channel == 1 else 'fixed'
        pulse = values.get('pulse', {})
        trigger = values.get('trigger', {})
        measurement = values.get('measure', ['voltage', 'current'])
        sweep_values = values.get('values', [])
        source_choices = {value: label for label, value in SOURCES.items()}
        mode_choices = {value: label for label, value in MODES.items()}
        defaults = {
            'source': source_choices[values.get('source', default_source)],
            'mode': mode_choices[values.get('mode', default_mode)],
            'initial': values.get('initial', 0),
            'compliance': values.get('compliance', 0.001 if self.channel == 1 else 0.2),
            'start': values.get('start', 0), 'stop': values.get('stop', 0.1),
            'step': values.get('step', '' if 'points' in values else 0.01),
            'points': values.get('points', 11),
            'values': ', '.join(str(number) for number in sweep_values) if isinstance(sweep_values, list) else '',
            'delay_s': pulse.get('delay_s', 0.001), 'width_s': pulse.get('width_s', 0.01),
            'wire': values.get('wire', 2),
            'nplc': values.get('nplc', values.get('current_nplc', values.get('voltage_nplc', 'auto'))),
            'trigger_source': trigger.get('source', 'AINT'),
            'trigger_acquire': trigger.get('acquire', 'AINT'),
            'period_s': trigger.get('period_s', 0.1),
            'source_delay_s': trigger.get('source_delay_s', 0),
            'acquire_delay_s': trigger.get('acquire_delay_s', 0),
            'source_count': trigger.get('source_count', ''),
            'acquire_count': trigger.get('acquire_count', ''), 'repeat': trigger.get('repeat', 1),
        }
        for key, value in defaults.items():
            self.fields[key].set(str(value))
        self.enabled.set(values.get('enabled', self.channel == 1))
        self.round_trip.set(values.get('round_trip', False))
        self.pulse.set(bool(pulse))
        self.measure_voltage.set('voltage' in measurement)
        self.measure_current.set('current' in measurement)
        self.update_fields()
        for key in self.errors:
            self.mark_field(key)
        self.show_trigger(any(value != {'source': 'AINT', 'acquire': 'AINT', 'repeat': 1,
                                        'source_delay_s': 0, 'acquire_delay_s': 0}.get(key)
                              for key, value in trigger.items()))

    def update_fields(self):
        mode = MODES.get(self.fields['mode'].get())
        voltage = SOURCES.get(self.fields['source'].get()) == 'voltage'
        unit = 'V' if voltage else 'A'
        self.labels['compliance'].configure(text='限流 (A)' if voltage else '限压 (V)')
        for key, label in {'initial': '初始输出', 'start': '起点', 'stop': '终点', 'step': '步长'}.items():
            self.labels[key].configure(text=f'{label} ({unit})')
        ranged = mode in ('linear', 'log')
        pulse_enabled = mode != 'fixed' and self.pulse.get()
        timed = any(self.fields[k].get() == 'TIM' for k in ('trigger_source', 'trigger_acquire'))
        legacy = mode == 'linear' and self.uses_legacy_points()
        self.labels['points'].configure(text='点数（步长留空时使用）' if legacy else '点数')
        for key, enabled in {'start': ranged, 'stop': ranged, 'step': mode == 'linear',
                             'points': mode == 'log' or legacy,
                             'values': mode == 'list', 'round_trip': ranged, 'pulse': mode != 'fixed',
                             'delay_s': pulse_enabled, 'width_s': pulse_enabled, 'period_s': timed}.items():
            widgets = [self.widgets[key]]
            if key in self.labels:
                widgets.append(self.labels[key])
            for widget in widgets:
                if enabled:
                    widget.grid()
                else:
                    widget.grid_remove()
            if not enabled and key in self.errors:
                self.mark_field(key)

    def uses_legacy_points(self):
        return not self.fields['step'].get().strip() and 'points' in self.loaded and 'step' not in self.loaded

    def mark_field(self, key, message=''):
        label = self.errors[key]
        self.widgets[key].state(['invalid' if message else '!invalid'])
        if message:
            label.configure(text=message)
            label.grid()
        else:
            label.grid_remove()

    def parse_field(self, key):
        text = self.fields[key].get().strip()
        if key in ('source_count', 'acquire_count') and not text:
            return None
        if key == 'nplc' and text.lower() == 'auto':
            return 'auto'
        if key == 'step' and self.uses_legacy_points():
            return None
        if key == 'values':
            values = [float(value) for value in re.split(r'[,，\s]+', text) if value]
            if values and all(math.isfinite(value) for value in values):
                return values
            raise ValueError('请输入至少一个有限数值。')
        value = int(text) if key in ('wire', 'points', 'source_count', 'acquire_count', 'repeat') else float(text)
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError('请输入有限数值。')
        return value

    def validate_field(self, key):
        if key == 'step':
            self.update_fields()
        if self.widgets[key].winfo_manager():
            try:
                self.parse_field(key)
            except ValueError:
                self.mark_field(key, self.field_hint(key))
            else:
                self.mark_field(key)

    @staticmethod
    def field_hint(key):
        if key == 'values':
            return '请输入用逗号分隔的数字。'
        if key in ('points', 'source_count', 'acquire_count', 'repeat'):
            return '请输入整数。'
        if key == 'nplc':
            return '请输入数值或 auto。'
        return '请输入有效数值。'

    def read(self, *, include_disabled=False):
        if not include_disabled and not self.enabled.get():
            return {**self.loaded, 'enabled': False}

        def field(key):
            return self.fields[key].get().strip()

        def numeric(key):
            try:
                value = self.parse_field(key)
            except ValueError as error:
                raise ValueError(f'ch{self.channel}.{key} {self.field_hint(key)}') from error
            self.mark_field(key)
            return value

        mode = MODES[field('mode')]
        settings = {
            'enabled': self.enabled.get(), 'source': SOURCES[field('source')], 'mode': mode,
            'initial': numeric('initial'), 'compliance': numeric('compliance'),
            'measure': [name for name, checked in (('voltage', self.measure_voltage), ('current', self.measure_current))
                        if checked.get()],
            'wire': numeric('wire'), 'nplc': numeric('nplc'),
        }
        if mode in ('linear', 'log'):
            settings.update(start=numeric('start'), stop=numeric('stop'), round_trip=self.round_trip.get())
            key = 'points' if mode == 'log' or self.uses_legacy_points() else 'step'
            settings[key] = numeric(key)
        if mode == 'list':
            settings['values'] = numeric('values')
        if mode != 'fixed' and self.pulse.get():
            settings['pulse'] = {key: numeric(key) for key in ('delay_s', 'width_s')}
        trigger = settings['trigger'] = {
            'source': field('trigger_source'), 'acquire': field('trigger_acquire'),
            'source_delay_s': numeric('source_delay_s'), 'acquire_delay_s': numeric('acquire_delay_s'),
            'repeat': numeric('repeat'),
        }
        if 'TIM' in (trigger['source'], trigger['acquire']):
            trigger['period_s'] = numeric('period_s')
        for key in ('source_count', 'acquire_count'):
            if field(key):
                trigger[key] = numeric(key)
        return settings


def edit_scan_parameters(parent, starting, template_path):
    dialog = tk.Toplevel(parent)
    dialog.withdraw()
    dialog.title('B2962B 扫描参数')
    dialog.transient(parent)
    layout = ttk.Frame(dialog, padding=12)
    layout.pack(fill='both', expand=True)
    style = ttk.Style(dialog)
    style.map('ScanField.TEntry', fieldbackground=[('invalid', '#FDEBEC')])
    grouped = tk.BooleanVar(dialog)
    group_check = scan_checkbox(layout, text='CH1 和 CH2 同步分组', variable=grouped)
    group_check.pack(anchor='w', pady=(0, 6))
    Tooltip(group_check, '协调双通道的扫描和采样时序。下发时两路都需启用，并匹配触发设置。')
    footer = ttk.Frame(layout)
    footer.pack(side='bottom', fill='x', pady=(8, 0))
    status = tk.StringVar(dialog)
    status_label = ttk.Label(footer, textvariable=status, wraplength=670, justify='left')
    status_label.pack(fill='x', pady=(0, 6))
    layout.bind('<Configure>', lambda event: status_label.configure(wraplength=max(100, event.width - 24)))
    tabs = ttk.Notebook(layout, width=760, height=390)
    tabs.pack(fill='both', expand=True)
    tabs.enable_traversal()
    channels = {}
    pages = {}
    for channel in (1, 2):
        page = ScrollableFrame(tabs, width=760, height=390, background=style.lookup('TFrame', 'background'),
                               padding=8)
        tabs.add(page, text=f'CH{channel}')
        pages[channel] = page
        form = channels[channel] = ChannelFields(page, channel)
        page.interior.bind('<Configure>', lambda event, fields=form: fields.reflow(event.width), add='+')

    selected = None
    preset_path = None

    def load(profile):
        grouped.set(profile.get('group_channels', False))
        for ch, form in channels.items():
            form.load(profile.get(f'ch{ch}', {}))
        status.set('线性扫描按步长计算点数。启用某路后才会下发该路参数。')

    def reload():
        try:
            load(read_template(template_path))
        except (OSError, ValueError, KeyError) as error:
            status.set(f'无法读取 TOML：{error}')

    def current_profile(*, include_disabled=False):
        return {'group_channels': grouped.get(), **{
            f'ch{ch}': form.read(include_disabled=include_disabled) for ch, form in channels.items()
        }}

    def show_error(error):
        text = str(error)
        match = re.match(r'ch([12])(?:\.(?:trigger\.|pulse\.)?([a-z_]+))?', text)
        if match:
            ch = int(match[1])
            form = channels[ch]
            key = match[2]
            if key == 'source' and '.trigger.' in text:
                key = 'trigger_source'
            elif key == 'acquire':
                key = 'trigger_acquire'
            elif key is None and ('step 的整数倍' in text or '由步长计算' in text):
                key = 'step'
            elif key is None and '起止值' in text:
                key = 'stop'
            if key in form.fields and form.widgets[key].winfo_manager():
                tabs.select(pages[ch])
                widget = form.widgets[key]
                if widget.master is form.advanced:
                    form.show_trigger(True)
                detail = text[match.end():].lstrip()
                label = form.labels[key].cget('text')
                form.mark_field(key, detail)
                widget.focus_set()
                dialog.after_idle(pages[ch].reveal, widget)
                text = f'CH{ch}「{label}」{detail}'
        status.set(text)

    def import_preset():
        nonlocal preset_path
        name = filedialog.askopenfilename(parent=dialog, title='导入扫描参数', filetypes=TOML_FILE_TYPES,
                                          initialdir=(preset_path or template_path).parent)
        if not name:
            return
        path = Path(name)
        try:
            profile = read_template(path)
            build_plan(profile, preset=True)
            load(profile)
        except (OSError, ValueError, KeyError) as error:
            messagebox.showwarning('无法导入参数', str(error), parent=dialog)
            return
        preset_path = path
        status.set(f'已导入 {path.name}。如需应用到仪器，请点「下发参数」。')

    def save_preset():
        nonlocal preset_path
        try:
            profile = current_profile(include_disabled=True)
            build_plan(profile, preset=True)
            initial = preset_path or template_path
            filename = 'b2962b_preset.toml' if initial == template_path else initial.name
            name = filedialog.asksaveasfilename(parent=dialog, title='保存扫描参数', filetypes=TOML_FILE_TYPES,
                                                initialdir=initial.parent, initialfile=filename,
                                                defaultextension='.toml')
            if not name:
                return
            path = Path(name)
            if path.resolve() == template_path.resolve():
                address = read_template(template_path).get('address', '')
                profile = {'address': address, **profile}
            write_preset(path, profile)
        except (ValueError, KeyError) as error:
            show_error(error)
            return
        except OSError as error:
            messagebox.showwarning('无法保存参数', str(error), parent=dialog)
            return
        preset_path = path
        status.set(f'已保存参数到 {path}')

    def submit(apply_settings):
        nonlocal selected
        try:
            profile = current_profile()
            _, group, plans = build_plan(profile)
        except (ValueError, KeyError) as error:
            show_error(error)
            return
        if apply_settings:
            selected = profile, group, plans
            dialog.destroy()
        else:
            status.set('  ·  '.join(f'CH{ch} 每轮 {points} 点，源触发 {timing[0][1]} 次，测量触发 {timing[1][1]} 次'
                                     for ch, (_, _, timing, points, _) in plans.items()))

    buttons = ttk.Frame(footer)
    buttons.pack(fill='x', pady=(4, 0))
    template_actions = ttk.Frame(buttons)
    apply_actions = ttk.Frame(buttons)
    buttons.columnconfigure(0, weight=1)
    template_actions.grid(row=0, column=0, sticky='w')
    apply_actions.grid(row=0, column=1, sticky='e', padx=(24, 0))
    presets = ttk.Menubutton(template_actions, text='参数模板', takefocus=True)
    preset_menu = tk.Menu(presets, tearoff=False)
    for text, command in (('导入 TOML…', import_preset), ('保存为 TOML…', save_preset), ('载入默认模板', reload)):
        preset_menu.add_command(label=text, command=command)
    presets.configure(menu=preset_menu)
    Tooltip(presets, '导入或保存两路 TOML 参数，也可载入程序自带的默认模板。')
    preview = ttk.Button(template_actions, style='Form.Console.Soft.TButton', text='预览点数', command=lambda: submit(False))
    Tooltip(preview, '计算每轮扫描的点数及触发次数。')
    cancel = ttk.Button(apply_actions, style='Form.Console.Soft.TButton', text='取消', command=dialog.destroy)
    apply = ttk.Button(apply_actions, text='下发参数', command=lambda: submit(True), style='Form.Console.Blue.TButton')
    align_buttons((presets, preview), (cancel, apply))
    Tooltip(apply, '检查设置，并将勾选通道的参数写入仪器。')
    dialog.bind('<Escape>', lambda event: dialog.destroy())

    load(starting)
    dialog.update_idletasks()
    wide_footer = template_actions.winfo_reqwidth() + apply_actions.winfo_reqwidth() + 24

    def align_footer(event):
        stacked = event.width < wide_footer
        template_actions.grid_configure(sticky='e' if stacked else 'w')
        apply_actions.grid_configure(row=int(stacked), column=int(not stacked),
                                     padx=0 if stacked else (24, 0), pady=(8, 0) if stacked else 0)

    buttons.bind('<Configure>', align_footer)
    dialog.minsize(template_actions.winfo_reqwidth() + 24, 340)
    center_dialog(dialog, parent)
    dialog.deiconify()
    dialog.grab_set()
    dialog.focus_set()
    parent.wait_window(dialog)
    return selected
