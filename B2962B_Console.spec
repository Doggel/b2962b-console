# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path
import argparse

parser = argparse.ArgumentParser()
parser.add_argument('--simulator', action='store_true')
parser.add_argument('--onedir', action='store_true')
args = parser.parse_args()
simulator = args.simulator
name = 'B2962B_Simulator' if simulator else 'B2962B_Console'

root = Path(SPECPATH).resolve()
local_packages = root / '.packages'

a = Analysis(
    [str(root / ('b2962b_demo.pyw' if simulator else 'b2962b_desktop.pyw'))],
    pathex=[str(local_packages)] if local_packages.is_dir() else [],
    hiddenimports=[] if simulator else ['pyvisa.ctwrapper.highlevel'],
    excludes=['pyvisa'] if simulator else [],
    hooksconfig={'matplotlib': {'backends': ['Agg']}},
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    *([] if args.onedir else [a.binaries, a.datas]),
    exclude_binaries=args.onedir,
    name=name,
    upx=False,
    console=False,
)

if args.onedir:
    bundle = COLLECT(exe, a.binaries, a.datas, upx=False, name=name)
