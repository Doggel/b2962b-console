"""In-process B2962B simulation for exercising the desktop console without VISA."""

from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass, replace
from math import exp, log, sin
from pathlib import Path
import re
from time import monotonic

from b2962b_configure import IDLE_ACTIONS, build_plan, configure, points_from_step
from b2962b_scan_form import read_last_profile, write_preset


CHANNELS = (1, 2)
IDENTITY = 'SIMULATED,B2962B,SIM-0001,1'
NO_READING = '9.91e37'
DEMO_TRIGGER = {'source': 'TIM', 'acquire': 'TIM', 'period_s': 0.2, 'source_count': 41, 'acquire_count': 41}
DEMO_PROFILE = {
    'group_channels': True,
    'ch1': {'enabled': True, 'source': 'voltage', 'mode': 'fixed', 'initial': 0.05,
            'compliance': 0.001, 'nplc': 0.1, 'trigger': DEMO_TRIGGER},
    'ch2': {'enabled': True, 'source': 'voltage', 'mode': 'linear', 'initial': 0,
            'start': -0.5, 'stop': 0.5, 'step': 0.025, 'compliance': 0.001, 'nplc': 0.1,
            'trigger': DEMO_TRIGGER},
}


@dataclass(frozen=True)
class SourceSeries:
    mode: str
    levels: tuple[float, ...]
    steps: int
    samples: int
    voltage_limit: float
    current_limit: float

    def at(self, index):
        step = min(index % self.samples, self.steps - 1, len(self.levels) - 1)
        return self.levels[step]


@dataclass
class ChannelRun:
    source: SourceSeries
    total: int
    interval: float
    settling: float
    measured: frozenset
    trace: bool
    gate: SourceSeries | None
    started: float | None
    stopped_count: int | None = None

    def available(self, now):
        if self.stopped_count is not None:
            return self.stopped_count
        if self.started is None or now < self.started + self.settling:
            return 0
        elapsed = now - self.started - self.settling
        return min(self.total, 1 + int(elapsed / self.interval))

    def reading(self, channel, field, index):
        if field == 'TIME':
            return f'{index * self.interval:.12g}'
        setting = self.source.at(index)
        if field == 'SOUR':
            return f'{setting:.12g}'
        if field not in self.measured:
            return NO_READING
        if self.source.mode == 'CURR':
            voltage = setting * 1500
            current = setting
        else:
            voltage = setting
            if channel == 1:
                gate = self.gate.at(index) if self.gate else 0
                conductance = 1.5e-4 + 8e-4 * (gate - 0.15) ** 2
                current = setting * conductance * (1 + 0.003 * sin(index / 4))
            else:
                current = setting * 1.6e-8
        value, limit = ((voltage, self.source.voltage_limit) if field == 'VOLT'
                        else (current, self.source.current_limit))
        return f'{max(-limit, min(limit, value)):.12g}'


class SimulatedB2962B:
    def __init__(self, directory, *, clock=monotonic):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        self.reset()
        template = self.directory / 'b2962b_scan.toml'
        if not template.exists():
            write_preset(template, DEMO_PROFILE)
        profile = read_last_profile(self.directory / '.b2962b_scan_form.json', template)
        _, grouped, channels = build_plan(profile)
        configure(self, grouped, channels)

    @contextmanager
    def connect(self):
        yield self, IDENTITY

    def reset(self):
        self.outputs = dict.fromkeys(CHANNELS, False)
        self.group = '(@1),(@2)'
        self.settings = {':FORM:ELEM:SENS': 'VOLT,CURR,RES,TIME,STAT'}
        self.functions = {ch: {'VOLT', 'CURR'} for ch in CHANNELS}
        self.lists = {}
        self.runs = {}
        self.errors = deque()
        for ch in CHANNELS:
            self.settings.update({
                f':SOUR{ch}:FUNC:MODE': 'VOLT', f':SOUR{ch}:VOLT:MODE': 'FIX',
                f':SOUR{ch}:VOLT': '0', f':SOUR{ch}:CURR': '0',
                f':SENS{ch}:VOLT:PROT': '0.2', f':SENS{ch}:CURR:PROT': '0.001',
                f':TRAC{ch}:FEED': 'SENS', f':TRAC{ch}:FEED:CONT': 'NEV', f':TRAC{ch}:TST:FORM': 'ABS',
            })

    def value(self, key, default=0):
        return float(self.settings.get(key, default))

    def source(self, ch):
        header = f':SOUR{ch}'
        mode = self.settings[f'{header}:FUNC:MODE']
        base = f'{header}:{mode}'
        shape = self.settings.get(f'{base}:MODE', 'FIX')
        if shape == 'LIST':
            levels = tuple(self.lists[f'{header}:LIST:{mode}'])
        elif shape == 'SWE':
            start, stop = (self.value(f'{base}:{key}') for key in ('STAR', 'STOP'))
            if self.settings[f'{header}:SWE:DIR'] == 'DOWN':
                start, stop = stop, start
            count = int(self.value(f'{base}:POIN'))
            if self.settings[f'{header}:SWE:SPAC'] == 'LOG':
                first, last = log(abs(start)), log(abs(stop))
                sign = 1 if start > 0 else -1
                levels = tuple(sign * exp(first + (last - first) * i / (count - 1)) for i in range(count))
            else:
                levels = tuple(start + (stop - start) * i / (count - 1) for i in range(count))
            levels = (start, *levels[1:-1], stop)
        else:
            levels = (self.value(f'{base}:TRIG', self.value(base)),)
        return SourceSeries(mode, levels, self.trigger_count(ch, 'TRAN'), self.trigger_count(ch, 'ACQ'),
                            self.value(f':SENS{ch}:VOLT:PROT'), self.value(f':SENS{ch}:CURR:PROT'))

    def trigger_count(self, ch, kind, arm=False):
        return int(self.value(f':{"ARM" if arm else "TRIG"}{ch}:{kind}:COUN', 1))

    def scanning(self, now):
        return any(run.available(now) < run.total and run.stopped_count is None for run in self.runs.values())

    def begin(self, channels):
        if self.scanning(self.clock()) or any(not self.outputs[ch] for ch in channels):
            self.errors.append('-221,"Simulation: trigger busy or output disabled"')
            return
        sources = {ch: self.source(ch) for ch in channels}
        gate = sources.get(2)
        if gate is None and self.outputs[2]:
            gate = self.source(2)
            gate = replace(gate, levels=(self.value(':SOUR2:VOLT'),)) if gate.mode == 'VOLT' else None
        if gate is not None and gate.mode != 'VOLT':
            gate = None
        now = self.clock()
        for ch, source in sources.items():
            triggers = [f':TRIG{ch}:{kind}' for kind in ('TRAN', 'ACQ')]
            types = [self.settings.get(f'{key}:SOUR', 'AINT') for key in triggers]
            delay = sum(self.value(f'{key}:DEL') for key in triggers)
            periods = [self.value(f'{key}:TIM') for key, trigger in zip(triggers, types) if trigger == 'TIM']
            interval = max(0.15, delay + 0.02, *periods)
            waits = any(trigger not in ('AINT', 'TIM') for trigger in types)
            self.runs[ch] = ChannelRun(
                source, source.samples * self.trigger_count(ch, 'ACQ', arm=True), interval, max(delay, 0.25),
                frozenset(self.functions[ch]), self.settings[f':TRAC{ch}:FEED:CONT'] == 'NEXT',
                gate, None if waits else now,
            )

    def send_trigger(self):
        now = self.clock()
        waiting = [run for run in self.runs.values() if run.started is None and run.stopped_count is None]
        for run in waiting:
            run.started = now
        return bool(waiting)

    def abort(self, channels):
        now = self.clock()
        for ch in channels:
            if ch in self.runs:
                self.runs[ch].stopped_count = self.runs[ch].available(now)

    @staticmethod
    def channel_list(argument):
        return tuple(int(ch) for ch in re.findall(r'[12]', argument))

    def write(self, command):
        head, _, arg = command.partition(' ')
        arg = arg.strip()
        if head == '*RST':
            self.reset()
        elif head == ':SYST:GRO:DEF':
            self.group = arg
        elif head == ':INIT':
            self.begin(self.channel_list(arg))
        elif head == ':ABOR':
            self.abort(self.channel_list(arg))
        elif match := re.fullmatch(r':OUTP([12])', head):
            ch = int(match[1])
            self.outputs[ch] = arg == 'ON'
            if not self.outputs[ch]:
                self.abort((ch,))
        elif match := re.fullmatch(r':SENS([12]):FUNC:(ON|OFF)', head):
            functions = self.functions[int(match[1])]
            (functions.add if match[2] == 'ON' else functions.discard)(arg.strip('"'))
        elif match := re.fullmatch(r'(:SOUR[12]:LIST:(?:VOLT|CURR))(:APP)?', head):
            values = [float(value) for value in arg.split(',')]
            if match[2]:
                self.lists[match[1]].extend(values)
            else:
                self.lists[match[1]] = values
        elif match := re.fullmatch(r':TRAC([12]):CLE', head):
            run = self.runs.get(int(match[1]))
            if run:
                run.trace = False
        elif match := re.fullmatch(r'(:SOUR[12]:(?:VOLT|CURR)):STEP', head):
            base = match[1]
            self.settings[head] = arg
            self.settings[f'{base}:POIN'] = str(points_from_step(
                self.value(f'{base}:STAR'), self.value(f'{base}:STOP'), float(arg), base))
        elif arg and (head.startswith((':SOUR', ':SENS', ':ARM', ':TRIG', ':TRAC')) or head == ':FORM:ELEM:SENS'):
            self.settings[head] = arg
        else:
            self.errors.append(f'-113,"Unsupported simulation command: {head}"')

    def query(self, command):
        head, _, arg = command.partition(' ')
        key = head.removesuffix('?')
        if key in self.settings:
            return self.settings[key]
        if head == ':SYST:ERR?':
            return self.errors.popleft() if self.errors else '0,"No error"'
        if head == ':SYST:GRO:DEF?':
            return self.group
        if head == ':STAT:OPER:COND?':
            return '1' if self.scanning(self.clock()) else str(IDLE_ACTIONS)
        if head == ':FORM?':
            return 'ASC'
        if head == '*OPC?':
            return '1'
        if head == '*IDN?':
            return IDENTITY
        if match := re.fullmatch(r':OUTP([12])\?', head):
            return str(int(self.outputs[int(match[1])]))
        if match := re.fullmatch(r'(:SENS[12]:(?:VOLT|CURR):PROT):(POS|NEG)\?', head):
            value = self.value(match[1])
            return str(value if match[2] == 'POS' else -value)
        if match := re.fullmatch(r':SENS([12]):FUNC:STAT\?', head):
            return str(int(arg.strip('"') in self.functions[int(match[1])]))
        if match := re.fullmatch(r'(:SOUR[12]:LIST:(?:VOLT|CURR)):POIN\?', head):
            return str(len(self.lists[match[1]]))
        if match := re.fullmatch(r':(?:ARM|TRIG)[12]:(?:TRAN|ACQ):COUN\?', head):
            return '1'
        if re.fullmatch(r':TRAC[12]:POIN\?', head):
            return '100000'
        if head == ':SYST:DATA:QUAN?':
            run = self.runs.get(self.channel_list(arg)[0])
            return str(run.available(self.clock()) if run else 0)
        if head.startswith(':FETC:ARR:'):
            ch = self.channel_list(arg)[0]
            run = self.runs.get(ch)
            field = key.rsplit(':', 1)[1]
            return ','.join(run.reading(ch, field, i) for i in range(run.available(self.clock()))) if run else ''
        if match := re.fullmatch(r':TRAC([12]):(POIN:ACT|DATA)\?', head):
            ch = int(match[1])
            run = self.runs.get(ch)
            available = run.available(self.clock()) if run and run.trace else 0
            if match[2] == 'POIN:ACT':
                return str(available)
            start, size = (int(part) for part in arg.split(','))
            fields = self.settings[':FORM:ELEM:SENS'].split(',')
            if start + size > available:
                self.errors.append('-222,"Simulation trace range out of bounds"')
                return ''
            return ','.join(run.reading(ch, field, index) for index in range(start, start + size)
                            for field in fields)
        raise RuntimeError(f'模拟器未实现查询 {command}')
