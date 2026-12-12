"""Create a generic portable ZIP and checksum; exclude all personal runtime state."""
import hashlib
import shutil
import zipfile
from importlib.metadata import distributions
from pathlib import Path


if __name__ == '__main__':
    root = Path(__file__).resolve().parent
    bundle = root / 'dist' / 'MusicWorkbench'
    if not (bundle / 'MusicWorkbench.exe').is_file(): raise SystemExit('Run build_windows.py first')
    for name in ('README.md', 'LICENSE'):
        shutil.copyfile(root / name, bundle / name)
    # Include available third-party license texts from the isolated build environment.
    for distribution in distributions():
        name = distribution.metadata.get('Name', 'dependency')
        for file in distribution.files or []:
            if file.name.upper().split('.')[0] not in {'LICENSE', 'LICENCE', 'COPYING', 'NOTICE'}: continue
            source = Path(distribution.locate_file(file))
            if not source.is_file(): continue
            destination = bundle / '_internal' / 'licenses' / name / file.name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
    output = root / 'dist' / 'MusicWorkbench-Windows-x64.zip'
    excluded_names = {'settings.json', 'ui-state.json', 'library-cache.json', 'startup-error.log', 'self-test.json'}
    excluded_folders = {'logs', 'backups', 'music', 'phone', 'lyrics-cache', '__pycache__'}
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for file in sorted(bundle.rglob('*')):
            if not file.is_file(): continue
            relative = file.relative_to(bundle)
            if relative.parts[0] in excluded_folders or (len(relative.parts) == 1 and file.name in excluded_names): continue
            archive.write(file, 'MusicWorkbench/' + relative.as_posix())
    checksum = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix('.zip.sha256').write_text(f'{checksum}  {output.name}\n', encoding='ascii')
    print(f'Created {output.name}: {output.stat().st_size} bytes; SHA256 {checksum}')
