"""Static deployment checks and Windows archive validation, without running the app."""
import argparse
import base64
import hashlib
from importlib.metadata import distribution
from pathlib import Path
import re
import stat
import subprocess
import sys
import zipfile

import yaml


ROOT = Path(__file__).resolve().parents[1]
INTERNAL = 'Yuban/_internal/'
DRIVER = 'playwright/driver/'
DRIVER_JSON = {DRIVER + 'package/' + name for name in (
    'browsers.json', 'package.json', 'lib/tools/cli-client/help.json')}


def digest(stream):
    checksum = hashlib.file_digest(stream, 'sha256').digest()
    return base64.urlsafe_b64encode(checksum).decode('ascii').rstrip('=')


def playwright_manifest():
    """Only ship data listed in the installed wheel's RECORD, never a browser profile."""
    from PyInstaller.utils.hooks import collect_data_files

    dist = distribution('playwright')
    if 'playwright==' + dist.version not in (ROOT/'requirements-dev.txt').read_text('utf-8').splitlines():
        raise ValueError('Playwright version differs from requirements-dev.txt')
    records = {p.as_posix(): p for p in dist.files or () if p.parts[0] == 'playwright'
               and p.suffix not in {'.py', '.pyc', '.pyo'}}
    if not (DRIVER_JSON | {DRIVER + 'node.exe', DRIVER + 'package/cli.js'}) <= records.keys():
        raise ValueError('The Windows Playwright driver is incomplete')
    # The official PyInstaller hook collects *all* package data. Reject additions
    # before packaging, including local browsers or files absent from RECORD.
    verified = {}
    for source, target in collect_data_files('playwright'):
        path = Path(source)
        name = (Path(target)/path.name).as_posix()
        record = records.get(name)
        if (not record or not record.hash or record.hash.mode != 'sha256'
                or (not name.startswith(DRIVER) and name != 'playwright/py.typed')
                or name in verified or path != record.locate() or path.resolve() != path):
            raise ValueError('Unexpected file in the Playwright data tree')
        with path.open('rb') as stream:
            if digest(stream) != record.hash.value:
                raise ValueError('Installed Playwright data differs from the wheel')
        verified[name] = (record.size, record.hash.value)
    if verified.keys() != records.keys():
        raise ValueError('Missing Playwright package data')
    return verified


def check_package(archive):
    """Reject unexpected local files before extraction, launch or publication."""
    docs = {'Yuban/README.md': ROOT/'README.md',
            'Yuban/QuickStart.txt': ROOT/'docs/assist-guide.md',
            **{'Yuban/docs/'+f: ROOT/'docs'/f for f in (
                'assist-guide.md', 'personal-seller.md', 'reconcile.md', 'vault.md', 'duty.md', 'login.md',
                'live.md', 'reception.md', 'fulfillment.md')}}
    driver = playwright_manifest()
    required = set(docs) | {'Yuban/Yuban.exe', INTERNAL+'web/dist/index.html'}
    required.update(INTERNAL + name for name in driver)
    seen = set()
    for item in archive.infolist():
        name = item.filename.replace('\\', '/')
        folded = name.casefold().removesuffix('/')
        parts = folded.split('/')
        if (parts[0] != 'yuban' or any(not p or p.endswith((' ', '.')) or ':' in p for p in parts)
                or folded in seen or '\0' in item.orig_filename or stat.S_ISLNK(item.external_attr >> 16)):
            raise ValueError('Unexpected ZIP path or duplicate entry')
        seen.add(folded)
        if any(p.startswith(('.env', '.git')) or p in (
                'data', 'logs', 'backups', 'private', 'cookies', 'sessions', 'screenshots',
                'browser_profiles', 'user_data', 'secrets', 'tokens', 'exports', 'accounts',
                'user data', 'user-data', 'profiles', 'login data', 'local state', '.local-browsers',
                'session storage', 'local storage', 'indexeddb') for p in parts):
            raise ValueError('Unexpected local data in Windows ZIP')
        if name.endswith('/'):
            if item.file_size:
                raise ValueError('Unexpected content in a directory entry')
            continue
        required.discard(name)
        if name in docs:
            if archive.read(item).replace(b'\r\n', b'\n') != docs[name].read_bytes().replace(b'\r\n', b'\n'):
                raise ValueError('Packaged documentation differs from the reviewed source')
        elif name not in ('Yuban/Yuban.exe', INTERNAL+'certifi/cacert.pem', INTERNAL+'base_library.zip'):
            relative = name.removeprefix(INTERNAL)
            if not name.startswith(INTERNAL):
                raise ValueError('Unexpected file outside the application runtime')
            if parts[2] == 'playwright':
                if relative not in driver or item.file_size != driver[relative][0]:
                    raise ValueError('Unexpected Playwright package file')
                with archive.open(item) as stream:
                    if digest(stream) != driver[relative][1]:
                        raise ValueError('Packaged Playwright data differs from the wheel')
                if relative in DRIVER_JSON or relative == DRIVER + 'node.exe':
                    continue
            if re.search(r'\.(?:db|sqlite3?)(?:-.*)?$|\.(?:log|bak|pem|key|pfx|p12|zip|har|csv|yuban|json|session|exe)$',
                         parts[-1]):
                raise ValueError('Unexpected local data or configuration in Windows ZIP')
    if required or archive.testzip() is not None:
        raise ValueError('Incomplete or corrupt Windows ZIP')
    print('Windows ZIP file list, Playwright driver and bundled guides checked')


def check_static():
    compose = yaml.safe_load((ROOT/'compose.yaml').read_text(encoding='utf-8'))
    service = compose['services']['yuban']
    assert service['ports']==['127.0.0.1:8765:8765']
    assert service['volumes']==['fish_store:/var/lib/yuban']
    assert 'fish_store' in compose['volumes']
    assert 'HEALTHCHECK' in (ROOT/'Dockerfile').read_text(encoding='utf-8')
    assert (ROOT/'web/dist/index.html').exists()
    subprocess.run([sys.executable, str(ROOT/'scripts/docker-smoke.py'),'--check'],check=True)
    print('Static package checks passed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--driver', action='store_true')
    mode.add_argument('--zip', type=Path)
    args = parser.parse_args()
    if args.driver:
        print('Verified Playwright data files:', len(playwright_manifest()))
    elif args.zip:
        with zipfile.ZipFile(args.zip) as archive:
            check_package(archive)
    else:
        check_static()
