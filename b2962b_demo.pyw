"""Start a clearly labeled, hardware-free copy of the console."""

from pathlib import Path
import sys
from tkinter import messagebox

from b2962b_output_control import run_window
from b2962b_simulator import SimulatedB2962B


def main():
    base = (Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False)
            else Path(__file__).resolve().parent / 'dist' / 'simulator')
    run_window(simulator=SimulatedB2962B(base / '模拟数据'))


if __name__ == '__main__' and sys.argv[1:] == ['--check-ui']:
    from b2962b_desktop_check import check_ui
    check_ui()
elif __name__ == '__main__':
    try:
        main()
    except Exception as error:
        messagebox.showerror('B2962B 模拟器 · 启动失败', str(error) or type(error).__name__)
