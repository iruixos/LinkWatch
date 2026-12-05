"""Build the versioned source release and checksum with the Python standard library."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from installer import PROGRAM_FILES, SUPPORT_FILES
from linkwatch.core import VERSION


def build():
    root = Path(__file__).resolve().parent
    prefix = f'iruixos-linkwatch-{VERSION}'
    dist = root / 'dist'
    dist.mkdir(exist_ok=True)
    paths = {Path('linkwatch') / name for name in PROGRAM_FILES}
    paths.update(map(Path, SUPPORT_FILES))
    paths.update(map(Path, ('install.sh', 'install-traffic-helper.sh', 'native/traffic-counter.c',
                            'build_release.py', '.gitignore')))
    paths.update(p.relative_to(root) for p in (root / 'tests').iterdir()
                 if p.is_file() and p.suffix in {'.py', '.c'})

    with TemporaryDirectory(dir=dist) as temp:
        archive = Path(temp) / f'{prefix}.zip'
        with ZipFile(archive, 'w') as bundle:
            for path in sorted(paths):
                entry = ZipInfo(f'{prefix}/{path.as_posix()}')
                entry.create_system = 3
                entry.external_attr = (0o100755 if path.suffix == '.sh' else 0o100644) << 16
                bundle.writestr(entry, (root / path).read_bytes(), compress_type=ZIP_DEFLATED)
        checksum = Path(temp) / 'SHA256SUMS'
        checksum.write_text(f'{sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n')
        archive.replace(dist / archive.name)
        checksum.replace(dist / checksum.name)
    print(dist / archive.name)


if __name__ == '__main__':
    build()
