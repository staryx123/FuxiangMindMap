"""Build the portable release archive without modifying source files."""
import argparse
import json
from pathlib import Path
import re
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from updater import RELEASE_FILES, release_source


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'artifacts' / 'releases')
    parser.add_argument('--repository', help='GitHub owner/repo for the packaged configuration')
    args = parser.parse_args()
    version = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
    if not re.fullmatch(r'\d+\.\d+\.\d+', version):
        parser.error('Invalid release version')
    if args.repository and not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', args.repository):
        parser.error('Invalid repository')
    for name in RELEASE_FILES:
        if Path(name).name != name or not (ROOT / release_source(name)).is_file():
            parser.error(f'Missing or invalid release file: {name}')
    args.output_dir.mkdir(parents=True, exist_ok=True)
    target = args.output_dir / f'FuxiangMindMap-{version}.zip'
    with zipfile.ZipFile(target, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for name in RELEASE_FILES:
            if name == 'update_config.json' and args.repository:
                archive.writestr(name, json.dumps({'repository': args.repository}, ensure_ascii=False) + '\n')
            else:
                archive.write(ROOT / release_source(name), name)
    print(target)


if __name__ == '__main__':
    main()
