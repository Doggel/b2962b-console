"""Offline initialization check for both Windows packages."""

from tkinter import Tk, ttk


def check_ui():
    """Verify that the packaged application can initialize Tcl, Tk and ttk."""
    root = Tk()
    try:
        root.withdraw()
        from b2962b_console_view import ConsoleView
        ConsoleView._configure_styles(root)
        styles = ttk.Style(root)
        for name in ('TCombobox', 'Console.TCombobox'):
            box = ttk.Combobox(root, values=('CH1', 'CH2'), state='readonly', style=name)
            box.current(0)
            box.pack()
            box.state(['focus'])
            for ink, fill in [('foreground', 'fieldbackground'), ('selectforeground', 'selectbackground')]:
                fg = styles.lookup(name, ink, box.state())
                bg = styles.lookup(name, fill, box.state())
                if root.winfo_rgb(fg) == root.winfo_rgb(bg):
                    raise RuntimeError(f'{name}: invisible focused text')
        from b2962b_scope.plot import ScopePlot
        from b2962b_image import dib_bytes
        plot = ScopePlot(root)
        plot.pack()
        root.update_idletasks()
        # A hidden root may keep its children at 1x1 until first map.
        plot.winfo_width = lambda: 920
        plot.winfo_height = lambda: 340
        plot.reset((1,), ('Current', 'Voltage'))
        plot.rows.append((0., {(1, 'Current'): .001, (1, 'Voltage'): .05}))
        plot.draw()
        image = plot.snapshot(None)[0][1]
        if image.size != (1840, 680) or len(dib_bytes(image)) < 1840 * 680 * 3:
            raise RuntimeError('Chart rendering failed')
    finally:
        root.destroy()
