"""Sign or verify LinkWatch AppImage release assets offline. Never publishes anything."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time

from linkwatch.core import VERSION

UPDATER = Path(__file__).resolve().parent / 'packaging/updater'
sys.path.insert(0, str(UPDATER))
from installation import digest, matches
from releases import EDITIONS, LIMIT, MAX_SIZE, NAME, UpdateError, authenticate, require, suffix

PUBLIC = UPDATER / 'public.pem'


def targets(images):
    der = subprocess.check_output(['openssl', 'pkey', '-pubin', '-in', PUBLIC, '-outform', 'DER'])
    fingerprint = hashlib.sha256(der).hexdigest()
    result = []
    for image in sorted(images):
        match = re.fullmatch(r'LinkWatch-' + re.escape(VERSION) + r'-(x86_64(?:-system-qt|-v3)?)'
                             r'(?:-r([1-9][0-9]{0,8}))?\.AppImage', image.name)
        require(match and match[1] in EDITIONS and match[2] != '1', f'Unexpected asset {image.name}')
        edition, revision = match[1], int(match[2] or 1)
        require(all(t['edition'] != edition for t in result), f'Duplicate {edition}')
        st = image.lstat()
        require(stat.S_ISREG(st.st_mode) and 20 <= st.st_size <= MAX_SIZE, 'Invalid file type or size')
        info = dict(app='LinkWatch', channel='stable', edition=edition, version=VERSION,
                    revision=revision, key_sha256=fingerprint)
        with image.open('rb') as stream:
            header = stream.read(20)
        require(header[:6] == b'\x7fELF\x02\x01' and header[8:11] == b'AI\x02'
                and header[18:] == b'\x3e\x00' and matches(image, info),
                f'Wrong AppImage, edition, version, revision or key for {image.name}')
        result.append(dict(name=image.name, edition=edition, revision=revision,
                           size=st.st_size, sha256=digest(image)))
    return result


def run(args):
    items = targets(args.images)
    tag = f'v{VERSION}' + suffix(max(item['revision'] for item in items))
    manifest = args.out / NAME
    signature = args.out / (NAME + '.sig')
    if args.action == 'create':
        require(not args.out.exists(), 'Use a new metadata directory')
        require(1 <= args.days <= 365, 'Choose a lifetime of 1 to 365 days')
        for path in (args.key, args.passphrase_file):
            if path:
                mode = path.lstat().st_mode
                require(stat.S_ISREG(mode) and mode & 0o077 == 0,
                        'Keep the signing files private (chmod 600)')
        with args.key.open('rb') as stream:
            require(stream.readline().strip() == b'-----BEGIN ENCRYPTED PRIVATE KEY-----',
                    'Expected an encrypted PKCS#8 Ed25519 key')
        doc = dict(app='LinkWatch', channel='stable', platform='linux-appimage', version=VERSION,
                   schema=1, expires=int(time.time()) + 86400 * args.days, tag=tag, targets=items)
        raw = (json.dumps(doc, sort_keys=True, indent=2) + '\n').encode()
        with tempfile.TemporaryDirectory(prefix='sign-linkwatch-') as tmp:
            message = Path(tmp) / NAME
            message.write_bytes(raw)
            password = ['-passin', f'file:{args.passphrase_file}'] if args.passphrase_file else []
            proof = subprocess.check_output(['openssl', 'pkeyutl', '-sign', '-inkey', args.key,
                                             *password, '-rawin', '-in', message])
    else:
        with manifest.open('rb') as stream:
            raw = stream.read(LIMIT + 1)
        with signature.open('rb') as stream:
            proof = stream.read(65)
    for item in items:
        authenticate(raw, proof, PUBLIC, item['edition'])
    require(json.loads(raw)['targets'] == items, 'Asset set, edition, size or hash mismatch')
    if args.action == 'create':
        args.out.mkdir(parents=True, exist_ok=False)
        with manifest.open('xb') as stream:
            stream.write(raw)
        with signature.open('xb') as stream:
            stream.write(proof)
    print(f'Verified LinkWatch {tag} against the bundled public key')
    for item in items:
        print(f"{item['sha256']}  {item['name']}")
    print(manifest, signature, sep='\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    for action in ('create', 'verify'):
        command = commands.add_parser(action)
        command.add_argument('--out', type=Path, required=True, help='Metadata directory')
        if action == 'create':
            command.add_argument('--key', type=Path, required=True, help='Encrypted private PEM file')
            command.add_argument('--passphrase-file', type=Path, help='Read the passphrase from an owner-only file')
            command.add_argument('--days', type=int, default=180)
        command.add_argument('images', type=Path, nargs='+')
    try:
        run(parser.parse_args())
    except (OSError, UpdateError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
