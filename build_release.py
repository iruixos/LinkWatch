"""Build the versioned source release and checksum with the Python standard library."""

from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from installer import PROGRAM_FILES, SUPPORT_FILES
from linkwatch.core import VERSION


def build(dist=None):
    root = Path(__file__).resolve().parent
    prefix = f'iruixos-linkwatch-{VERSION}'
    if dist is None:
        dist = root / 'dist'
    dist.mkdir(exist_ok=True)
    paths = {Path('linkwatch') / name for name in PROGRAM_FILES}
    paths.update(map(Path, SUPPORT_FILES))
    paths.add(Path(f'docs/readme-header-{VERSION}.png'))
    paths.update(map(Path, ('install.sh', 'build_release.py', 'sign_updates.py', '.gitignore', '.gitattributes')))
    paths.update(p.relative_to(root) for p in (root / 'tests').iterdir()
                 if p.is_file() and p.suffix in {'.py', '.c'})
    packaging = Path('packaging/appimage')
    paths.update(packaging / name for name in ('build.py', 'image.py', 'start.py', 'AppRun', 'arch-qt.sh',
                                               'system-qt.py', 'portable.py', 'portable_entry.py',
                                               'portable-runtime-x86_64'))
    paths.add(Path('.github/workflows/appimage.yml'))
    paths.update(Path('packaging/updater') / name for name in
                 ('coordination.py', 'supervisor.py', 'installation.py', 'releases.py', 'public.pem'))
    paths.update(p.relative_to(root) for p in (root / packaging / 'runtime-licenses').iterdir() if p.is_file())

    with TemporaryDirectory(dir=dist) as temp:
        archive = Path(temp) / f'{prefix}.zip'
        with ZipFile(archive, 'w') as bundle:
            for path in sorted(paths):
                entry = ZipInfo(f'{prefix}/{path.as_posix()}')
                entry.create_system = 3
                executable = path.suffix == '.sh' or path.name in {'AppRun', 'portable-runtime-x86_64'}
                entry.external_attr = (0o100755 if executable else 0o100644) << 16
                payload = (root / path).read_bytes()
                if path.name == 'public.pem' and not re.fullmatch(
                        rb'-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VwAyEA[A-Za-z0-9+/]{43}=\n'
                        rb'-----END PUBLIC KEY-----\n?', payload):
                    raise ValueError('Include only a single Ed25519 public key in public.pem')
                bundle.writestr(entry, payload, compress_type=ZIP_DEFLATED)
        checksum = Path(temp) / 'SHA256SUMS'
        checksum.write_text(f'{sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n')
        archive.replace(dist / archive.name)
        checksum.replace(dist / checksum.name)
    return dist / archive.name


if __name__ == '__main__':
    print(build())
