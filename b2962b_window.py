"""Window placement and hover help shared by the B2962B desktop views."""

import ctypes
from ctypes import wintypes
import sys
import tkinter as tk
from tkinter import ttk


if sys.platform == 'win32':
    class MonitorInfo(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('monitor', wintypes.RECT), ('work', wintypes.RECT),
                    ('flags', wintypes.DWORD)]

    user32 = ctypes.WinDLL('user32')
    monitor_from_point = user32.MonitorFromPoint
    monitor_from_point.argtypes = (wintypes.POINT, wintypes.DWORD)
    monitor_from_point.restype = wintypes.HANDLE
    get_monitor_info = user32.GetMonitorInfoW
    get_monitor_info.argtypes = (wintypes.HANDLE, ctypes.POINTER(MonitorInfo))
    get_monitor_info.restype = wintypes.BOOL


def _work_area(window, x, y):
    if sys.platform == 'win32':
        monitor = monitor_from_point(wintypes.POINT(x, y), 2)  # Nearest monitor.
        info = MonitorInfo(size=ctypes.sizeof(MonitorInfo))
        if get_monitor_info(monitor, ctypes.byref(info)):
            return info.work.left, info.work.top, info.work.right, info.work.bottom
    left, top = window.winfo_vrootx(), window.winfo_vrooty()
    return left, top, left + window.winfo_vrootwidth(), top + window.winfo_vrootheight()


def _place(window, x, y, width, height, area):
    left, top, right, bottom = area
    x = max(left, min(x, right - width))
    y = max(top, min(y, bottom - height))
    window.geometry(f'+{x}+{y}')


def show_main_window(window):
    window.update_idletasks()
    # Windows places the primary display's origin at (0, 0).
    left, top, right, bottom = _work_area(window, 0, 0)
    _size_window(window, (left + right) // 2, (top + bottom) // 2)
    window.attributes('-topmost', True)
    window.deiconify()
    window.lift()
    window.after_idle(window.focus_force)
    window.after(350, window.attributes, '-topmost', False)


def center_dialog(dialog, owner):
    dialog.update_idletasks()
    border = max(0, owner.winfo_rootx() - owner.winfo_x())
    caption = max(0, owner.winfo_rooty() - owner.winfo_y())
    x = owner.winfo_rootx() + owner.winfo_width() // 2
    y = owner.winfo_rooty() + owner.winfo_height() // 2
    _size_window(dialog, x, y, side=2 * border, vertical=caption + border)


def _size_window(window, x, y, *, side=24, vertical=84):
    area = _work_area(window, x, y)
    side, vertical = max(side, 24), max(vertical, 68)
    width = min(window.winfo_reqwidth(), area[2] - area[0] - side)
    height = min(window.winfo_reqheight(), area[3] - area[1] - vertical)
    minimum_width, minimum_height = window.minsize()
    window.minsize(min(minimum_width, width), min(minimum_height, height))
    window.geometry(f'{width}x{height}')
    _place(window, x - (width + side) // 2, y - (height + vertical) // 2,
           width + side, height + vertical, area)


class ScrollableFrame(ttk.Frame):
    def __init__(self, parent, *, width, height, background, style='TFrame', padding=0):
        super().__init__(parent, style=style)
        self.pointer_combobox = None
        self.canvas = tk.Canvas(self, width=width, height=height, background=background, highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky='nsew')
        self.scrollbar = ttk.Scrollbar(self, orient='vertical', command=self.canvas.yview)
        self.scrollbar.grid(row=0, column=1, sticky='ns')
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.interior = ttk.Frame(self.canvas, style=style, padding=padding)
        self.item = self.canvas.create_window(0, 0, window=self.interior, anchor='nw')
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.bind('<Configure>', self._resize)
        self.interior.bind('<Configure>', self._scroll_region)
        owner = self.winfo_toplevel()
        owner.bind('<MouseWheel>', self._wheel, add='+')
        owner.bind('<FocusIn>', self._focus, add='+')

    def _resize(self, event):
        self.canvas.itemconfigure(self.item, width=event.width)
        self._scroll_region()

    def _scroll_region(self, event=None):
        height = self.interior.winfo_reqheight()
        self.canvas.configure(scrollregion=(0, 0, self.canvas.winfo_width(), height))
        if height <= self.canvas.winfo_height():
            self.scrollbar.grid_remove()
            self.canvas.yview_moveto(0)
        else:
            self.scrollbar.grid()

    @staticmethod
    def _within(widget, frame):
        while widget is not None:
            if widget is frame:
                return True
            widget = getattr(widget, 'master', None)
        return False

    def _wheel(self, event):
        if event.delta and self._within(event.widget, self) and self.canvas.yview() != (0.0, 1.0):
            direction = -1 if event.delta > 0 else 1
            self.canvas.yview_scroll(direction * max(1, abs(event.delta) // 120), 'units')
            return 'break'

    def bind_combobox(self, combobox):
        def scroll(event):
            self._wheel(event)
            return 'break'

        def open_from_pointer(event):
            if combobox.instate(['disabled']):
                return
            self.pointer_combobox = combobox
            if str(combobox.tk.call('focus')) == str(combobox):
                return
            top = combobox.winfo_rooty()
            combobox.focus_set()
            # Let FocusOut validation and its layout settle before Tk places
            # the dropdown. Compensate if a validation message moves the field.
            combobox.after_idle(post, event.x, event.y, top)
            return 'break'

        def post(x, y, top):
            combobox.update_idletasks()
            if not combobox.winfo_exists() or not combobox.winfo_viewable():
                return
            if str(combobox.tk.call('focus')) != str(combobox):
                return
            delta = combobox.winfo_rooty() - top
            if delta:
                height = self.interior.winfo_reqheight()
                self.canvas.yview_moveto((self.canvas.canvasy(0) + delta) / height)
            combobox.tk.call('ttk::combobox::Press', '', str(combobox), x, y)

        combobox.bind('<MouseWheel>', scroll, add='+')
        combobox.bind('<ButtonPress-1>', open_from_pointer, add='+')

    def reveal(self, widget):
        if not widget.winfo_exists() or not widget.winfo_viewable():
            return
        height = self.interior.winfo_reqheight()
        if height <= self.canvas.winfo_height():
            return
        top = widget.winfo_rooty() - self.interior.winfo_rooty()
        bottom = top + widget.winfo_height()
        offset = self.canvas.canvasy(0)
        if top < offset:
            self.canvas.yview_moveto(max(0, top - 4) / height)
        elif bottom > offset + self.canvas.winfo_height():
            self.canvas.yview_moveto((bottom - self.canvas.winfo_height() + 4) / height)

    def _focus(self, event):
        if self.pointer_combobox is not None or self._within(event.widget, self.interior):
            self.after_idle(self._reveal_focus, event.widget)

    def _reveal_focus(self, widget):
        # The Combobox list owns focus while open. Restoring focus after a mouse
        # choice or Escape must leave the viewport where the user clicked.
        if str(widget.tk.call('focus')) != str(widget) or widget is self.pointer_combobox:
            return
        self.pointer_combobox = None
        if self._within(widget, self.interior):
            self.reveal(widget)


def align_buttons(*rows):
    """Lay out related actions on a grid with shared dimensions and spacing."""
    rows[0][0].update_idletasks()
    width = max(button.winfo_reqwidth() for row in rows for button in row)
    height = max(button.winfo_reqheight() for row in rows for button in row)
    for row in rows:
        frame = row[0].master
        frame.rowconfigure(0, minsize=height)
        for index, button in enumerate(row):
            column = 2 * index
            if index:
                frame.columnconfigure(column - 1, minsize=8)
            frame.columnconfigure(column, minsize=width)
            button.grid(row=0, column=column, sticky='nsew')


class Tooltip:
    def __init__(self, widget, text):
        self.widget = widget
        self.text = text
        self.timer = None
        self.popup = None
        widget.bind('<Enter>', self.schedule, add='+')
        for event in ('<Leave>', '<ButtonPress>', '<KeyPress>', '<Unmap>', '<Destroy>'):
            widget.bind(event, self.hide, add='+')

    def schedule(self, event):
        self.hide()
        self.timer = self.widget.after(1000, self.show)

    def show(self):
        self.timer = None
        widget = self.widget
        x, y = widget.winfo_pointerxy()
        if not widget.winfo_viewable() or widget.winfo_containing(x, y) is not widget:
            return
        popup = self.popup = tk.Toplevel(widget)
        popup.withdraw()
        popup.overrideredirect(True)
        popup.transient(widget.winfo_toplevel())
        ttk.Label(popup, text=self.text, justify='left', wraplength=280, padding=(9, 6),
                  background='#FFF8DC', foreground='#283747', relief='solid', borderwidth=1).pack()
        popup.update_idletasks()
        width, height = popup.winfo_reqwidth(), popup.winfo_reqheight()
        area = _work_area(widget, x, y)
        top = y + 20 if y + 20 + height <= area[3] else y - height - 8
        _place(popup, x + 14, top, width, height, area)
        popup.deiconify()

    def hide(self, event=None):
        if self.timer is not None:
            self.widget.after_cancel(self.timer)
            self.timer = None
        if self.popup is not None:
            self.popup.destroy()
            self.popup = None
