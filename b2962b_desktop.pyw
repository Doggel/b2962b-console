"""Start the B2962B console in Windows without a terminal window."""

import sys
from tkinter import messagebox

from b2962b_desktop_check import check_ui


def main():
    from b2962b_output_control import run_window

    if sys.argv[1:] == ['--scope']:
        from b2962b_output_control import ROOT, connect, preferred_folder
        from b2962b_scope.panel import standalone
        standalone(connect, preferred_folder(base=ROOT))
    else:
        run_window()


if __name__ == '__main__':
    if sys.argv[1:] == ['--check-ui']:
        check_ui()
    else:
        try:
            main()
        except Exception as error:
            messagebox.showerror('B2962B 控制台 · 启动失败', str(error) or type(error).__name__)
