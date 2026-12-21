"""Build the Windows onedir application using the installed PyInstaller."""
import os
import hashlib
from pathlib import Path
import re
import stat
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'artifacts' / 'windows'
WORK = ROOT / 'artifacts' / 'pyinstaller-work'
RESOURCES = ('index.html', 'styles.css', 'app.js', 'glass.js', 'VERSION', 'update_config.json')
APP = OUTPUT / 'FuxiangMindMap'
MANIFEST = WORK / 'output-manifest.txt'


def inventory(directory):
    entries = {}
    for path in sorted(directory.rglob('*')):
        if path.is_symlink() or (getattr(path.lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise SystemExit(f'Unexpected link: {path}')
        if path.is_file():
            digest = hashlib.sha256()
            with path.open('rb') as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b''):
                    digest.update(block)
            entries[path.relative_to(directory).as_posix()] = digest.hexdigest()
    return entries


def manifest_text(entries):
    return ''.join(f'{digest}  {name}\n' for name, digest in entries.items())


def check_existing_output():
    if not APP.exists():
        return
    if APP.is_symlink() or not APP.is_dir() or not MANIFEST.is_file():
        raise SystemExit(f'Refusing to replace unrecognized output: {APP}')
    entries = inventory(APP)
    if MANIFEST.read_text(encoding='utf-8') != manifest_text(entries):
        raise SystemExit(f'Output has changed; refusing to replace: {APP}')
    expected_dirs = {parent for name in entries for parent in (APP / name).parents if parent != APP and APP in parent.parents}
    if any(path.is_dir() and path not in expected_dirs for path in APP.rglob('*')):
        raise SystemExit(f'Unexpected directory in output: {APP}')


def package_output(version):
    entries = inventory(APP)
    required = ['FuxiangMindMap.exe', *(f'_internal/{name}' for name in RESOURCES)]
    for name in required:
        if name not in entries:
            raise SystemExit(f'Missing packaged file: {name}')
    for suffix in ('/QtWebEngineProcess.exe', '/resources/qtwebengine_resources.pak'):
        if not any(('/' + name.lower()).endswith(suffix.lower()) for name in entries):
            raise SystemExit(f'Missing Qt WebEngine component: {suffix}')
    for name in entries:
        if name != 'FuxiangMindMap.exe' and not name.startswith('_internal/'):
            raise SystemExit(f'Unexpected output file: {name}')
    releases = ROOT / 'artifacts' / 'releases'
    releases.mkdir(parents=True, exist_ok=True)
    target = releases / f'FuxiangMindMap-{version}-Windows-x64.zip'
    if target.exists():
        raise SystemExit(f'Release archive already exists: {target}')
    temporary = target.with_suffix('.zip.tmp')
    with temporary.open('xb') as stream:
        with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for name in entries:
                archive.write(APP / name, f'FuxiangMindMap/{name}')
    with zipfile.ZipFile(temporary) as archive:
        expected = {f'FuxiangMindMap/{name}' for name in entries}
        if set(archive.namelist()) != expected or len(archive.namelist()) != len(expected):
            raise SystemExit('ZIP member verification failed')
        if archive.testzip() is not None:
            raise SystemExit('ZIP integrity verification failed')
        if sum(item.file_size for item in archive.infolist()) != sum((APP / name).stat().st_size for name in entries):
            raise SystemExit('ZIP uncompressed size verification failed')
    temporary.rename(target)
    print(f'{target} ({target.stat().st_size} bytes; {len(entries)} files)')
    MANIFEST.write_text(manifest_text(entries), encoding='utf-8')


def main():
    if os.name != 'nt':
        raise SystemExit('Windows is required for this build.')
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        raise SystemExit('Install PyInstaller 6.21.0 in the build environment first.')
    for name in ('app.py', *RESOURCES):
        if not (ROOT / name).is_file():
            raise SystemExit(f'Missing build input: {name}')
    version = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
    if not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise SystemExit('Invalid version')
    target = ROOT / 'artifacts' / 'releases' / f'FuxiangMindMap-{version}-Windows-x64.zip'
    if target.exists() or target.with_suffix('.zip.tmp').exists():
        raise SystemExit(f'Release archive or temporary file already exists: {target}')
    check_existing_output()
    command = [
        sys.executable, '-m', 'PyInstaller', '--noconfirm',
        '--onedir', '--windowed', '--name', 'FuxiangMindMap',
        '--contents-directory', '_internal', '--distpath', str(OUTPUT),
        '--workpath', str(WORK / 'build'), '--specpath', str(WORK),
        '--hidden-import', 'PySide6.QtWebChannel',
        '--hidden-import', 'PySide6.QtWebEngineCore',
        '--hidden-import', 'PySide6.QtWebEngineWidgets',
    ]
    for name in RESOURCES:
        command.extend(('--add-data', f'{ROOT / name};.'))
    command.append(str(ROOT / 'app.py'))
    WORK.mkdir(parents=True, exist_ok=True)
    subprocess.run(command, cwd=ROOT, check=True)
    package_output(version)
    print(OUTPUT / 'FuxiangMindMap' / 'FuxiangMindMap.exe')


if __name__ == '__main__':
    main()
