"""Create a Windows download from the built EXE and the generic settings."""

from importlib.metadata import distribution
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


ROOT = Path(__file__).resolve().parent
DIST = ROOT / 'dist'



def add_licenses(archive):
    python = Path(sys.base_prefix)
    archive.write(python / 'LICENSE.txt', 'third-party-licenses/CPython.txt')
    for notice in sorted((python / 'tcl').glob('*/license.terms')):
        archive.write(notice, f'third-party-licenses/{notice.parent.name}.txt')

    pending = [distribution(name) for name in ('matplotlib', 'Pillow')]
    plotting = {}
    while pending:
        package = pending.pop()
        key = canonicalize_name(package.name)
        if key not in plotting:
            plotting[key] = package
            for spec in package.requires or ():
                requirement = Requirement(spec)
                if requirement.marker is None or requirement.marker.evaluate({'extra': ''}):
                    pending.append(distribution(requirement.name))
    bundled = [distribution(name) for name in ('PyVISA', 'typing_extensions', 'PyInstaller')]
    for package in [*bundled, *plotting.values()]:
        name = package.name
        notices = [entry for entry in package.files or ()
                   if entry.name.upper().startswith(('LICENSE', 'COPYING', 'NOTICE'))]
        if not notices:
            raise RuntimeError(f'No license notices found for {name}')
        for entry in notices:
            archive.write(package.locate_file(entry), f'third-party-licenses/{name}/{entry.as_posix()}')


def package(name):
    folder = DIST / 'release' / name
    asset = DIST / f'{name}_Windows_x64.zip'
    exe = folder / f'{name}.exe'
    runtime = folder / '_internal'
    if not exe.is_file() or not runtime.is_dir():
        raise FileNotFoundError(folder)
    temp = NamedTemporaryFile(dir=DIST, suffix='.zip', delete=False)
    pending = Path(temp.name)
    try:
        with temp, ZipFile(temp, 'w', compression=ZIP_DEFLATED) as archive:
            archive.write(exe, exe.name)
            for path in sorted(runtime.rglob('*')):
                if path.is_file():
                    archive.write(path, path.relative_to(folder))
            if name == 'B2962B_Console':
                archive.write(ROOT / 'b2962b_scan.example.toml', 'b2962b_scan.toml')
            archive.write(ROOT / 'CHANGELOG.md', 'CHANGELOG.md')
            archive.write(ROOT / 'README.md', 'README.md')
            archive.write(ROOT / 'SCOPE.md', 'SCOPE.md')
            add_licenses(archive)
        pending.replace(asset)
    finally:
        pending.unlink(missing_ok=True)
    print(f'Created {asset}')


if __name__ == '__main__':
    package('B2962B_Console')
