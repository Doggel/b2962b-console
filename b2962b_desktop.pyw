"""Start the B2962B console in Windows without a terminal window."""

import sys
from tkinter import Tk, messagebox, ttk


def main():
    from b2962b_output_control import run_window

    run_window()


def check_ui():
    """Verify that the packaged application can initialize Tcl, Tk and ttk."""
    root = Tk()
    try:
        root.withdraw()
        ttk.Style(root).theme_use('clam')
        ttk.Combobox(root, values=('CH1', 'CH2'), state='readonly').pack()
        root.update_idletasks()
    finally:
        root.destroy()


if __name__ == '__main__':
    if sys.argv[1:] == ['--check-ui']:
        check_ui()
    else:
        try:
            main()
        except Exception as error:
            messagebox.showerror('B2962B 控制台 · 启动失败', str(error) or type(error).__name__)
