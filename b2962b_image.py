"""Right-click actions shared by the scope and the full-resolution GFET plots."""
import ctypes as ct
from datetime import datetime
from functools import lru_cache
from io import BytesIO
from math import hypot
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import time
import tkinter as tk
from tkinter import filedialog, messagebox

from PIL import Image, ImageDraw, ImageFont


def dib_bytes(image):
    """CF_DIB starts with the bitmap info header, without the 14-byte BMP header."""
    buffer = BytesIO()
    image.convert('RGB').save(buffer, 'BMP')
    return buffer.getvalue()[14:]


def copy_image(image, owner):
    user = ct.WinDLL('user32', use_last_error=True)
    kernel = ct.WinDLL('kernel32', use_last_error=True)
    ptr = ct.c_void_p
    kernel.GlobalAlloc.argtypes = [ct.c_uint, ct.c_size_t]
    kernel.GlobalAlloc.restype = ptr
    kernel.GlobalLock.argtypes = [ptr]
    kernel.GlobalLock.restype = ptr
    kernel.GlobalUnlock.argtypes = [ptr]
    kernel.GlobalFree.argtypes = [ptr]
    kernel.GlobalFree.restype = ptr
    user.OpenClipboard.argtypes = [ptr]
    user.SetClipboardData.argtypes = [ct.c_uint, ptr]
    user.SetClipboardData.restype = ptr
    data = dib_bytes(image)
    handle = kernel.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
    if not handle:
        raise ct.WinError(ct.get_last_error())
    try:
        address = kernel.GlobalLock(handle)
        if not address:
            raise ct.WinError(ct.get_last_error())
        try:
            ct.memmove(address, data, len(data))
        finally:
            kernel.GlobalUnlock(handle)
        for _ in range(6):
            if user.OpenClipboard(owner):
                break
            time.sleep(.02)
        else:
            raise OSError('剪贴板正被占用，请稍后再试。')
        try:
            if not user.EmptyClipboard() or not user.SetClipboardData(8, handle):  # CF_DIB
                raise ct.WinError(ct.get_last_error())
            handle = None  # Windows owns the allocation after SetClipboardData.
        finally:
            user.CloseClipboard()
    finally:
        if handle:
            kernel.GlobalFree(handle)


def save_png(image, path):
    """Avoid truncating a previous export when encoding or writing fails."""
    path = Path(path)
    with NamedTemporaryFile(dir=path.parent, suffix='.png', delete=False) as temp:
        pending = Path(temp.name)
    try:
        image.save(pending, 'PNG', dpi=image.info.get('dpi', (192, 192)))
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


class ImageMenu:
    """Snapshot before posting so acquisition and repainting can continue."""
    def __init__(self, canvas, snapshot, folder, stem):
        self.canvas = canvas
        self.snapshot = snapshot
        self.folder = folder
        self.stem = stem
        self.menu = tk.Menu(canvas, tearoff=False)
        self.toast = None
        self.timer = None
        canvas.bind('<Button-3>', self.popup, add='+')
        canvas.bind('<Button-1>', lambda e: canvas.focus_set(), add='+')
        canvas.bind('<Control-c>', lambda e: self.shortcut(False), add='+')
        canvas.bind('<Control-s>', lambda e: self.shortcut(True), add='+')

    def notify(self, text):
        if self.toast is not None:
            self.canvas.after_cancel(self.timer)
            self.toast.destroy()
        label = self.toast = tk.Label(self.canvas, text=text, bg='#244360', fg='white',
                                      padx=12, pady=6, font=('Microsoft YaHei UI', 10))
        label.place(relx=.5, rely=1, y=-10, anchor='s')
        def dismiss():
            self.toast = None
            label.destroy()
        self.timer = self.canvas.after(1900, dismiss)

    def get_images(self, event):
        try:
            return self.snapshot(event)
        except Exception as error:
            messagebox.showerror('无法生成图片', str(error), parent=self.canvas.winfo_toplevel())
            return None

    def shortcut(self, save):
        images = self.get_images(None)
        if images:
            self.action(images[0][1], self.stem, save)
        return 'break'

    def popup(self, event):
        self.canvas.focus_set()
        images = self.get_images(event)
        if not images:
            return 'break'
        menu = self.menu
        menu.delete(0, 'end')
        for index, (title, image) in enumerate(images):
            if index:
                menu.add_separator()
            name = self.stem + ('_' + title if index else '')
            caption = '整张图片' if not index and len(images) > 1 else title
            if caption.startswith('I–V'):
                caption = ' ' + caption
            menu.add_command(label='复制' + caption, accelerator='' if index else 'Ctrl+C',
                             command=lambda im=image, n=name: self.action(im, n, False))
            menu.add_command(label='导出' + caption + '为 PNG…', accelerator='' if index else 'Ctrl+S',
                             command=lambda im=image, n=name: self.action(im, n, True))
        menu.tk_popup(event.x_root, event.y_root)
        return 'break'

    def action(self, image, stem, save):
        window = self.canvas.winfo_toplevel()
        try:
            if not save:
                copy_image(image, window.winfo_id())
                self.notify('图片已复制')
                return
            folder = Path(self.folder()).expanduser()
            name = filedialog.asksaveasfilename(
                parent=window, title='导出图片', initialdir=str(folder) if folder.is_dir() else None,
                initialfile=f'{stem}_{datetime.now():%Y%m%d_%H%M%S}.png',
                filetypes=[('PNG 图片', '*.png')], defaultextension='.png', confirmoverwrite=True)
            if not name:
                return
            path = Path(name)
            if path.suffix.lower() != '.png':
                raise ValueError('请使用 .png 文件扩展名。')
            save_png(image, path)
            self.notify('PNG 图片已保存')
        except Exception as error:
            messagebox.showerror('导出图片失败' if save else '复制图片失败', str(error), parent=window)


@lru_cache(maxsize=12)
def chart_font(mono, size):
    directory = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
    for filename in (['consola.ttf'] if mono else []) + ['msyh.ttc', 'simhei.ttf', 'simsun.ttc']:
        if (directory / filename).is_file():
            return ImageFont.truetype(str(directory / filename), size)
    from matplotlib import get_data_path
    fallback = Path(get_data_path()) / 'fonts' / 'ttf' / 'DejaVuSans.ttf'
    return ImageFont.truetype(str(fallback), size)


def _dashed(draw, points, dash, color, width):
    # Carry the pattern across vertices, including very short segments.
    index, remaining = 0, dash[0]
    for (x, y), (x1, y1) in zip(points, points[1:]):
        dx, dy = x1-x, y1-y
        length = hypot(dx, dy)
        pos = 0
        while pos < length:
            step = min(remaining, length-pos)
            end = pos + step
            if index % 2 == 0:
                draw.line((x + dx*pos/length, y + dy*pos/length,
                           x + dx*end/length, y + dy*end/length), fill=color, width=width)
            pos = end
            remaining -= step
            if remaining < 1e-8:
                index = (index + 1) % len(dash)
                remaining = dash[index]


def canvas_png(canvas, scale=2):
    """Render Tk chart primitives directly, independent of window occlusion or desktop DPI."""
    result_size = (canvas.winfo_width()*scale, canvas.winfo_height()*scale)
    # Supersample thin strokes when the canvas is small enough.
    smooth = result_size[0] * result_size[1] <= 2500000
    if smooth:
        scale *= 2
    image = Image.new('RGB', (canvas.winfo_width()*scale, canvas.winfo_height()*scale),
                      canvas.cget('background'))
    draw = ImageDraw.Draw(image)
    for item in canvas.find_all():
        kind = canvas.type(item)
        color = canvas.itemcget(item, 'fill')
        xy = [p*scale for p in canvas.coords(item)]
        if kind == 'text':
            face = canvas.itemcget(item, 'font')
            family = canvas.tk.call('font', 'actual', face, '-family')
            size = int(canvas.tk.call('font', 'actual', face, '-size'))
            pixels = abs(size) if size < 0 else size * canvas.winfo_fpixels('1i') / 72
            font = chart_font(family == 'Consolas', round(pixels*scale))
            anchor = {'center': 'mm', 'w': 'lm', 'e': 'rm', 'n': 'mt'}[canvas.itemcget(item, 'anchor')]
            draw.text(tuple(xy), canvas.itemcget(item, 'text'), fill=color, font=font, anchor=anchor)
        elif kind == 'oval':
            draw.ellipse(xy, fill=color)
        elif kind == 'line':
            width = max(1, round(float(canvas.itemcget(item, 'width'))*scale))
            dash = canvas.itemcget(item, 'dash')
            if dash:
                _dashed(draw, list(zip(xy[::2], xy[1::2])), [int(n)*scale for n in dash.split()], color, width)
            else:
                draw.line(xy, fill=color, width=width)
    return image.resize(result_size, Image.Resampling.LANCZOS) if smooth else image
