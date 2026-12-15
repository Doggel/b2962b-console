"""Time traces with independent vertical scales. Display history is bounded."""
from collections import deque
import tkinter as tk
from tkinter import font

from b2962b_axes import SCALES, time_tick
from PIL import ImageDraw

from b2962b_image import canvas_png, chart_font
from .engine import METRICS

COLORS = {1: '#52E0DF', 2: '#FFBC62'}
BG = '#101E32'


class ScopePlot(tk.Canvas):
    def __init__(self, master):
        super().__init__(master, width=920, height=340, bg=BG, highlightthickness=0)
        self.face = font.Font(self, family='Microsoft YaHei UI', size=10)
        self.mono = font.Font(self, family='Consolas', size=11)
        self.span = 30
        self.show_iv = True
        self.layout = None
        self.units = {key: unit for key, (_, unit) in METRICS.items()}
        self.rows = deque(maxlen=12000)
        self.frozen = None
        self.channels, self.metrics = (1,), ('Current',)
        self.bind('<Configure>', lambda e: self.draw())

    def reset(self, channels, metrics):
        self.channels, self.metrics = channels, metrics
        self.rows.clear()
        self.frozen = None
        self.draw()

    def hold(self):
        self.frozen = tuple(self.rows) if self.frozen is None else None
        self.draw()

    def label(self, x, y, value, color='#B9CADD', anchor='w', face=None):
        self.create_text(x, y, anchor=anchor, text=value, fill=color, font=face or self.mono)

    def draw(self):
        self.layout = None
        self.delete('all')
        width, height = self.winfo_width(), self.winfo_height()
        if width < 200 or height < 100:
            return
        rows = self.rows if self.frozen is None else self.frozen
        if not rows:
            self.label(width / 2, height / 2, '等待采集', anchor='center', face=self.face)
            return
        # Trace batches arrive in channel order, not timestamp order.
        latest = max(t for t, _ in rows)
        span = self.span or (latest - min(t for t, _ in rows)) or 1.
        x0 = max(0., latest - span) if self.span else min(t for t, _ in rows)
        visible = [(t, data) for t, data in rows if t >= x0]
        left, right = self.mono.measure('-9.999e+00') + 20, width - 40
        line = self.face.metrics('linespace')
        iv_left = width
        if self.show_iv and {'Current', 'Voltage'} <= set(self.metrics):
            split = max(int(width * .57), left + self.mono.measure('0' * 41))
            if width - split > self.mono.measure('0' * 32):
                iv_left = split
                self.draw_iv(visible, split, width, height, line)
                right = split - 42
        lane = (height - 2 * line) / len(self.metrics)
        self.layout = (iv_left, lane, line)
        divisions = max(2, min(10, int((right - left) / self.mono.measure('000000000'))))
        for i in range(divisions + 1):
            ratio = i / divisions
            tick = time_tick(x0 + span * ratio, span, divisions)
            self.label(left + (right-left)*ratio, height-line, tick, anchor='center')
        self.label(right+30, height-line, 's', anchor='e')
        for j, key in enumerate(self.metrics):
            top = j * lane + line + 12
            bottom = (j + 1) * lane - 8
            title, unit = METRICS[key][0], self.units[key]
            factor = SCALES[key][unit]
            self.label(14, j*lane+line*.8, f'{title}  ({unit})', '#FFFFFF', face=self.face)
            for idx, ch in enumerate(reversed(self.channels)):
                value = next((d[ch, key] for _, d in reversed(visible) if (ch, key) in d), None)
                text = '—' if value is None else f'{value * factor:.7g}'
                self.label(right-idx*self.mono.measure('CH1  -1.234567e+00   '), j*lane+line*.8,
                           f'CH{ch}  {text}', COLORS[ch], 'e')
            if bottom <= top:
                continue
            nums = [v for _, data in visible for ch in self.channels if (v := data.get((ch, key))) is not None]
            if not nums:
                self.label(left, (top+bottom)/2, '无有效读数，请检查测量设置', face=self.face)
                continue
            lo, hi = min(nums), max(nums)
            pad = (hi-lo)*.1 or max(abs(hi)*.02, 1e-9)
            lo, hi = lo-pad, hi+pad
            for i in range(divisions+1):
                x = left+(right-left)*i/divisions
                self.create_line(x, top, x, bottom, fill='#20354C')
            ticks = max(1, min(4, int((bottom-top)/(line+5))))
            for i in range(ticks+1):
                y = bottom-(bottom-top)*i/ticks
                self.create_line(left, y, right, y, fill='#30465D')
                self.label(left-9, y, f'{(lo+(hi-lo)*i/ticks)*factor:.4g}', anchor='e')
            for ch in self.channels:
                segments = [[]]
                for t, data in visible:
                    if (ch, key) not in data:
                        continue
                    v = data[ch, key]
                    if v is None:
                        if segments[-1]:
                            segments.append([])
                        continue
                    segments[-1].extend((left+(right-left)*((t-x0)/span),
                                         bottom-(bottom-top)*(v-lo)/(hi-lo)))
                for points in segments:
                    if len(points) >= 4:
                        self.create_line(points, fill=COLORS[ch], width=2, dash=() if ch==1 else (7, 3))
                    if points:
                        x, y = points[-2:]
                        self.create_oval(x-3, y-3, x+3, y+3, fill=COLORS[ch], outline='')


    def snapshot(self, event):
        if self.layout is None:
            return []
        scale = 2
        full = canvas_png(self, scale)
        images = [('图片', full)]
        split, lane, line = self.layout
        width, height = full.size
        if event is None or (split*scale == width and len(self.metrics) == 1):
            return images
        if event.x >= split and split*scale < width:
            iv = full.crop((split*scale+scale, 0, width, height))
            # The time plots normally carry the channel legend. Keep it on
            # the standalone I–V image as well.
            draw = ImageDraw.Draw(iv)
            size = int(line*.78*scale)
            for j, ch in enumerate(reversed(self.channels)):
                draw.text((iv.width-(12+j*52)*scale, line*.8*scale), f'CH{ch}', fill=COLORS[ch],
                          anchor='rm', font=chart_font(True, size))
            images.append(('I–V 图', iv))
        else:
            # Each time plot uses the same horizontal axis at the bottom.
            index = min(len(self.metrics)-1, max(0, int(event.y // lane)))
            y0, y1 = round(index*lane*scale), round((index+1)*lane*scale)
            axis = height-2*line*scale
            w = split*scale
            single = full.crop((0, y0, w, y1+height-axis))
            single.paste(full.crop((0, axis, w, height)), (0, y1-y0))
            images.append((METRICS[self.metrics[index]][0] + '–时间图', single))
        return images

    def draw_iv(self, visible, split, width, height, line):
        # Pair only readings from the same point of the same channel.
        pairs = {ch: [(d.get((ch, 'Voltage')), d.get((ch, 'Current')))
                      for _, d in visible if (ch, 'Current') in d] for ch in self.channels}
        valid = [(v, i) for points in pairs.values() for v, i in points if v is not None and i is not None]
        u, a = self.units['Voltage'], self.units['Current']
        self.create_line(split, 12, split, height-12, fill='#30465D')
        self.label(split+16, line*.8, f'I–V   ·   电流 ({a})', '#FFFFFF', face=self.face)
        if not valid:
            return
        left, right = split + self.mono.measure('-9.999e+00') + 16, width - 42
        top, bottom = line+12, height-3*line
        if bottom <= top:
            return
        self.label((left+right)/2, height-line, f'电压 ({u})', anchor='center', face=self.face)
        def bounds(values):
            lo, hi = min(values), max(values)
            pad = (hi-lo)*.06 or max(abs(hi)*.02, 1e-9)
            return lo-pad, hi+pad

        xs, ys = zip(*valid)
        xmin, xmax = bounds(xs)
        ymin, ymax = bounds(ys)
        nx = max(1, min(5, int((right-left)/self.mono.measure('-9.99e+00 '))))
        ny = max(1, min(6, int((bottom-top)/(line+6))))
        for j in range(nx+1):
            x = left+(right-left)*j/nx
            self.create_line(x, top, x, bottom, fill='#20354C')
            value = (xmin+(xmax-xmin)*j/nx)*SCALES['Voltage'][u]
            self.label(x, bottom+line*.8, f'{value:.3g}', anchor='center')
        for j in range(ny+1):
            y = bottom-(bottom-top)*j/ny
            self.create_line(left, y, right, y, fill='#30465D')
            value = (ymin+(ymax-ymin)*j/ny)*SCALES['Current'][a]
            self.label(left-9, y, f'{value:.4g}', anchor='e')
        for ch, series in pairs.items():
            points = []
            for v, i in series + [(None, None)]:
                if v is None or i is None:
                    if len(points) >= 4:
                        self.create_line(points, fill=COLORS[ch], width=2, dash=() if ch==1 else (7, 3))
                    if points:
                        x, y = points[-2:]
                        self.create_oval(x-3, y-3, x+3, y+3, fill=COLORS[ch], outline='')
                    points = []
                else:
                    points.extend((left+(right-left)*(v-xmin)/(xmax-xmin),
                                   bottom-(bottom-top)*(i-ymin)/(ymax-ymin)))
