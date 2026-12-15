"""Run with python -m b2962b_scope from the source directory."""
from argparse import ArgumentParser
from importlib.util import find_spec
from pathlib import Path

from b2962b_output_control import connect, preferred_folder
from .panel import standalone


def main():
    parser = ArgumentParser()
    parser.set_defaults(demo=False)
    if find_spec('b2962b_simulator') is not None:
        parser.add_argument('--demo', action='store_true', help='Run offline, without VISA')
    args = parser.parse_args()
    base = Path(__file__).resolve().parents[1]
    if args.demo:
        from b2962b_simulator import SimulatedB2962B
        sim = SimulatedB2962B(base / 'build' / 'scope-demo')
        # Independent channels let the same offline window demonstrate
        # CH1 spot monitoring and a two-channel timed sweep.
        sim.group = '(@1),(@2)'
        sim.outputs.update({1: True, 2: True})
        standalone(sim.connect, sim.directory, True)
        return
    if not (base / 'b2962b_scan.toml').is_file() and (base.parent / 'b2962b_scan.toml').is_file():
        base = base.parent
    standalone(lambda: connect(base / 'b2962b_scan.toml'), preferred_folder(base / '.iv_export_folder', base))


if __name__ == '__main__':
    main()
