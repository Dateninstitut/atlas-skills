"""The private folder of a scan. It keeps the finished part until the result is saved, so that an interrupted scan continues
where it stopped. It lies in the account of the person who scans, on the computer's own disk, readable by that account only."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
if str(HERE / 'scripts') not in sys.path:
    sys.path[:0] = [str(HERE), str(HERE / 'scripts')]
import portable

KEEP_DAYS = 14
META = 'scan.json'
CACHE = 'spec-cache.private.sqlite'
_NAME = re.compile(r'scan-[0-9a-f]{24}')


def base(work=None):
    """The folder of this program in the account, or below the place given with --work."""
    home = Path.home()
    if work:
        place = Path(os.path.expanduser(str(work))) / 'Atlas scan'
    elif sys.platform == 'darwin':
        place = home / 'Library' / 'Application Support' / 'Atlas scan'
    elif os.name == 'nt':
        place = Path(os.environ.get('LOCALAPPDATA') or home / 'AppData' / 'Local') / 'Atlas scan'
    else:
        place = Path(os.environ.get('XDG_CACHE_HOME') or home / '.cache') / 'atlas-scan'
    return Path(os.path.realpath(place))


def program_digest():
    """Another version of the scanner may read a file differently, so it never continues the work of this one."""
    digest = hashlib.sha256()
    for path in sorted(HERE.rglob('*')):
        if path.suffix in ('.py', '.json') and '__pycache__' not in path.parts:
            digest.update(path.relative_to(HERE).as_posix().encode() + b'\0' + path.read_bytes())
    return digest.hexdigest()


def private(folder):
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    if os.name != 'nt':
        os.chmod(folder, 0o700)
    return folder


def folder_of(edition, roots, work=None):
    key = json.dumps([program_digest(), edition, [str(root) for root in roots]])
    return base(work) / ('scan-' + hashlib.sha256(key.encode('utf-8', 'surrogatepass')).hexdigest()[:24])


def now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def write(folder, **values):
    """Note what this folder belongs to. The note is replaced in one step, so it is never half written."""
    row = {**(read(folder) or {}), **values, 'last': now().isoformat()}
    path = folder / (META + '.new')
    path.write_text(json.dumps(row, ensure_ascii=True), encoding='utf-8')
    portable.retry(lambda: os.replace(path, folder / META))
    return row


def read(folder):
    try:
        row = json.loads(portable.retry(lambda: (folder / META).read_text(encoding='utf-8')))
        return row if isinstance(row, dict) else None
    except (OSError, ValueError):
        return None


def folders(work=None):
    try:
        found = [path for path in base(work).iterdir() if _NAME.fullmatch(path.name) and path.is_dir() and not path.is_symlink()]
    except OSError:
        return []
    return sorted(found)


def remove(folder):
    """Remove one private folder. Only a folder this program made has the name and the place."""
    if _NAME.fullmatch(folder.name) and folder.parent.name in ('Atlas scan', 'atlas-scan') and not folder.is_symlink():
        portable.remove_tree(folder)


def in_use(folder):
    """True while a scan holds the lock in this folder."""
    return held(folder / 'spec-run.lock')


def held(path):
    """True while a running process holds the lock of this file."""
    try:
        descriptor = os.open(path, os.O_RDWR)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    try:
        portable.lock(descriptor)
        return False
    except OSError:
        return True
    finally:
        os.close(descriptor)


def expire(work=None):
    """Remove what was left for longer than KEEP_DAYS. Nobody comes back for it, and it lists the names of files."""
    oldest = now() - timedelta(days=KEEP_DAYS)
    for folder in folders(work):
        row = read(folder)
        try:
            last = datetime.fromisoformat(row['last']) if row else datetime.fromtimestamp(folder.stat().st_mtime, timezone.utc)
        except (KeyError, TypeError, ValueError, OSError):
            continue
        if last < oldest and not in_use(folder):
            remove(folder)


def unfinished(work=None):
    """The interrupted scans of this version that can continue, the latest first."""
    found = []
    for folder in folders(work):
        row = read(folder)
        if not row or row.get('finished') or not (folder / CACHE).is_file() or in_use(folder):
            continue
        try:
            if folder_of(row['edition'], row['sources'], work) != folder:
                continue
            found.append(dict(edition=row['edition'], sources=row['sources'], save=row.get('save'), last=row['last'],
                              done=row.get('done', 0), files=row.get('files', 0), include=row.get('include', [])))
        except (KeyError, TypeError):
            continue
    return sorted(found, key=lambda row: row['last'], reverse=True)


def forget(work=None):
    """Remove the saved part of every scan that is not running. Returns how many were removed."""
    removed = 0
    for folder in folders(work):
        if not in_use(folder):
            remove(folder)
            removed += 1
    return removed
