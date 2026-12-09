"""Preview GFET analysis files in the console without using the instrument connection."""

import os
from queue import Empty, Queue
from threading import Thread
import tkinter as tk
from tkinter import ttk

from b2962b_gfet_plot import display_ranges, display_voltage, plot_gfet
from b2962b_window import center_dialog


DIRAC_STATUS = {
    'No valid measurements': '无有效测量点',
    'Nonadjacent tied minima': '多处不相邻的并列最小值',
    'Minimum at valid sweep endpoint': '最小值位于有效区间端点',
    'Midpoint of tied minima': '相邻并列最小值的中点',
    'Minimum-current point': '电流最小点',
}


class GFETResultWindow:
    def __init__(self, owner, source):
        self.window = window = tk.Toplevel(owner)
        window.withdraw()
        window.title('GFET 扫描结果')
        window.transient(owner)
        window.configure(background='#FFFFFF')

        header = ttk.Frame(window, style='Console.Card.TFrame', padding=(16, 12, 16, 8))
        header.pack(fill='x')
        ttk.Label(header, text=source.name, style='Console.Section.TLabel', wraplength=590).pack(anchor='w')
        self.summary = ttk.Label(header, text='正在生成正向转移曲线和狄拉克点…',
                                 style='Console.Muted.TLabel', wraplength=590)
        self.summary.pack(anchor='w', pady=(4, 0))

        self.body = ttk.Frame(window, style='Console.Card.TFrame', width=700, height=432)
        self.body.pack(fill='both', expand=True, padx=12, pady=(0, 8))
        self.body.pack_propagate(False)
        footer = ttk.Frame(window, style='Console.Card.TFrame', padding=(12, 0, 12, 10))
        footer.pack(fill='x')
        self.folder_button = ttk.Button(footer, text='打开结果文件夹', command=self.open_folder,
                                        style='Console.Blue.TButton', state='disabled')
        self.folder_button.pack(side='right')
        self.folder_label = ttk.Label(footer, style='Console.Muted.TLabel', wraplength=480)
        self.folder_label.pack(side='left', fill='x', expand=True, padx=(0, 10))

        self.directory = None
        self.result = Queue()
        Thread(target=self.render, args=(source,)).start()
        window.after(70, self.receive)
        window.minsize(560, 380)
        center_dialog(window, owner)
        window.deiconify()

    def render(self, source):
        try:
            self.result.put((plot_gfet(source), None))
        except Exception as error:
            self.result.put((None, str(error) or type(error).__name__))

    def receive(self):
        try:
            result, error = self.result.get_nowait()
        except Empty:
            self.window.after(70, self.receive)
            return
        if error is not None:
            self.summary.configure(text='无法生成 GFET 结果')
            ttk.Label(self.body, text=error, style='Console.Card.TLabel', wraplength=500,
                      justify='left', padding=16).pack(anchor='nw')
            return

        self.directory = result.directory
        self.folder_label.configure(text=self.directory.name)
        self.folder_button.state(('!disabled',))
        estimates = sum(row.estimate_v is not None for row in result.dirac)
        self.summary.configure(text=f'正向扫描 {len(result.dirac)} 轮 · 已确定狄拉克点 {estimates} 个')
        tabs = ttk.Notebook(self.body)
        tabs.pack(fill='both', expand=True)
        for title, filename in (('转移曲线', 'transfer_curves.png'), ('狄拉克点', 'dirac_vs_sweep.png')):
            frame = ttk.Frame(tabs, style='Console.Card.TFrame')
            tabs.add(frame, text=title)
            try:
                self.preview(frame, self.directory / filename)
            except (OSError, ImportError):
                ttk.Label(frame, text='预览加载失败。可在结果文件夹中打开 PNG。',
                          style='Console.Card.TLabel', padding=12).pack(anchor='nw')
        self.numerical_results(tabs, result.dirac)

    @staticmethod
    def preview(frame, path):
        from PIL import Image, ImageTk

        with Image.open(path) as png:
            original = png.copy()
        canvas = tk.Canvas(frame, background='white', highlightthickness=0)
        canvas.pack(fill='both', expand=True)
        preview = canvas.create_image(0, 0)

        def resize(event):
            if event.width < 20 or event.height < 20:
                return
            scaled = original.copy()
            scaled.thumbnail((event.width - 12, event.height - 12), Image.Resampling.LANCZOS)
            canvas.photo = ImageTk.PhotoImage(scaled, master=canvas)
            canvas.coords(preview, event.width // 2, event.height // 2)
            canvas.itemconfigure(preview, image=canvas.photo)

        canvas.bind('<Configure>', resize)

    @staticmethod
    def numerical_results(tabs, results):
        frame = ttk.Frame(tabs, style='Console.Card.TFrame', padding=8)
        tabs.add(frame, text='数值明细')
        columns = (('sweep', '轮次', 48), ('dirac', '狄拉克点 (V)', 94), ('current', '最小电流 (μA)', 100),
                   ('candidates', '候选电压 (V)', 130), ('status', '判定', 155))
        table = ttk.Treeview(frame, columns=[key for key, _, _ in columns], show='headings')
        scrollbar = ttk.Scrollbar(frame, orient='vertical', command=table.yview)
        scrollbar.pack(side='right', fill='y')
        horizontal = ttk.Scrollbar(frame, orient='horizontal', command=table.xview)
        horizontal.pack(side='bottom', fill='x')
        table.configure(yscrollcommand=scrollbar.set, xscrollcommand=horizontal.set)
        table.pack(side='left', fill='both', expand=True)
        for key, title, width in columns:
            table.heading(key, text=title)
            table.column(key, width=width, minwidth=width, anchor='w' if key == 'status' else 'center')
        for index, row in enumerate(results, 1):
            table.insert('', 'end', values=(
                index,
                display_voltage(row.estimate_v) if row.estimate_v is not None else '—',
                display_voltage(row.min_ua) if row.min_ua is not None else '—',
                display_ranges(row.ranges_v) or '—',
                DIRAC_STATUS[row.status],
            ))

    def open_folder(self):
        try:
            os.startfile(self.directory)
        except OSError as error:
            self.folder_label.configure(text=f'无法打开结果文件夹：{error}')
