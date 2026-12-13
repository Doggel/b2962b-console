"""Offline initialization check for both Windows packages."""

from tkinter import Tk, ttk


def check_ui():
    """Verify that the packaged application can initialize Tcl, Tk and ttk."""
    root = Tk()
    try:
        root.withdraw()
        from b2962b_console_view import ConsoleView
        ConsoleView._configure_styles(root)
        ttk.Combobox(root, values=('CH1', 'CH2'), state='readonly').pack()
        root.update_idletasks()
    finally:
        root.destroy()
