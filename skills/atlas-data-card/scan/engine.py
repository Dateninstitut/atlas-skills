"""One scan: list the selected places, read every file once, and save the inventory, the data card and their data.

The finished part is kept in a private folder while the scan runs, so an interrupted scan continues. Nothing is written to a
selected place unless the person chooses to save there, and nothing here opens a network connection."""
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import csv
import json
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time

import card
import contents
from drives import is_system_disk, kind, plain
import edition
import formatspec
import portable
import profiler
import records
from records import require
import report
import repositories
import saved
import structure
import tables
from spec_taxonomy import is_sensitive_folder
from walk import SYSTEM_DISK, Sources, observe_formats, offline

MAC_SYSTEM_DISK = frozenset(['applications', 'library', 'system', 'volumes', 'private', 'opt', 'usr', 'bin', 'sbin', 'cores', 'dev', 'etc',
                             'home', 'net', 'tmp', 'var', 'developer'])
RESULT = 'Atlas scan'
BY_NAME = 'Left out because of its name'
PRIVATE = 'Private - do not send'
LOW_SPACE = 5 * 10 ** 9
MOST_ISSUES = 200_000


class Problem(Exception):
    """Something the person can put right. The text says what to do."""


class Interrupted(Exception):
    """The scan stopped before the end. The finished part is saved."""
    def __init__(self, text, lost=None):
        super().__init__(text)
        self.lost = lost


# --------------------------------------------------------------------------- what is scanned
def left_out_at_top(path):
    """On the disk the computer starts from, the system and its programs are left out. Every other drive is scanned whole."""
    if not is_system_disk(path):
        return frozenset()
    return MAC_SYSTEM_DISK if sys.platform == 'darwin' else SYSTEM_DISK[os.name]


def choose(sources):
    """The selected folders, drives and network shares, in one fixed order. One that lies inside another is part of it."""
    found = []
    for text in sources:
        text = str(text).strip()
        if not text:
            continue
        shown = plain(text)
        try:
            path = portable.canonical(text) if portable.WINDOWS else Path(os.path.realpath(os.path.expanduser(text)))
            info = os.stat(path)
        except (OSError, ValueError) as error:
            raise Problem(f'{shown} cannot be reached. Connect the drive or check the path, then start again.') from error
        if not stat.S_ISDIR(info.st_mode):
            raise Problem(f'{shown} is a file. Choose the folder that holds it.')
        if is_sensitive_folder(path.name):
            raise Problem(f'{shown} is hidden or named like a folder for keys and passwords. Choose another folder.')
        if offline(os.lstat(path)):
            raise Problem(f'{shown} is stored online only. Make it available on this computer first.')
        try:
            os.listdir(path)
        except OSError as error:
            hint = (' Allow Terminal in System Settings, Privacy & Security, Full Disk Access.' if sys.platform == 'darwin' else '')
            raise Problem(f'This computer does not allow opening {shown}.{hint}') from error
        found.append(path)
    if not found:
        raise Problem('Choose at least one folder or drive.')
    kept = []
    for path in sorted(set(found), key=lambda p: (len(p.parts), str(p))):
        if not any(other in path.parents for other in kept):
            kept.append(path)
    return sorted(kept, key=str)


def included(roots, folders):
    """[[source, path]] of folders that an earlier scan left out because of their names."""
    found = []
    for text in folders:
        path = portable.canonical(text) if portable.WINDOWS else Path(os.path.realpath(os.path.expanduser(str(text).strip())))
        index = next((index for index, root in enumerate(roots) if root in path.parents), None)
        if index is None or not path.is_dir():
            raise Problem(f'{plain(path)} is not a folder inside the selected folders or drives.')
        found.append([index, path.relative_to(roots[index]).as_posix()])
    return found


def tools(roots):
    """Extraction programs already on this computer. Never one from a selected place, a shell shim or an arbitrary PATH entry."""
    inside = [Path(plain(root)) for root in roots if not is_system_disk(root)]

    def outside(path):
        return not any(root == path or root in path.parents for root in inside)
    if sys.platform == 'darwin':
        trusted = {'bsdtar': '/usr/bin/tar'} if Path('/usr/bin/tar').is_file() else {}
        for brew in (Path('/opt/homebrew'), Path('/usr/local')):
            for program, formula in (('7zz', '7zip'), ('7z', 'p7zip')):
                try:
                    path = (brew / 'bin' / program).resolve(strict=True)
                    if not path.is_relative_to(brew / 'Cellar' / formula):
                        continue
                    if formula == 'p7zip':
                        path = (path.parents[1] / 'lib/p7zip/7z').resolve(strict=True)
                    if (path.is_relative_to(brew / 'Cellar' / formula) and outside(path) and not path.stat().st_mode & stat.S_IWOTH
                            and path.is_file() and os.access(path, os.X_OK)):
                        trusted.setdefault(program, str(path))
                except (OSError, ValueError, RuntimeError):
                    continue
        return trusted
    if portable.WINDOWS:
        found = {}
        tar = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'tar.exe'
        if tar.is_file():
            found['bsdtar'] = str(tar)
        seven = portable.windows_seven_zip()
        if seven and outside(Path(seven)):
            found['7z'] = seven
        return found
    return {name: path for name, path in formatspec.spec_archives.probe_tools(search_path='/usr/bin:/bin').items() if outside(Path(path))}


# --------------------------------------------------------------------------- while it runs
class Progress:
    """Counts of finished files at most twice a second."""
    def __init__(self, emit, folder, files, size, done, done_size, _stream):
        self.emit, self.folder = emit, folder
        self.files, self.size, self.done, self.done_size = files, size, done, done_size
        self.started, self.first_size, self.shown, self.noted = time.monotonic(), done_size, 0, 0
        self.emit('reading', files=files, bytes=size, done=done, read=done_size, continued=done)
        self.continued = done
        saved.write(folder, files=files, done=done)

    def add(self, size):
        self.done += 1
        self.done_size += size
        self.tick()

    def tick(self):
        now = time.monotonic()
        if now - self.shown < .5 and self.done < self.files:
            return
        self.shown = now
        elapsed, read = now - self.started, self.done_size - self.first_size
        left = round((self.size - self.done_size) / (read / elapsed)) if read and elapsed > 5 else None
        self.emit('reading', files=self.files, bytes=self.size, done=self.done, read=self.done_size, continued=self.continued, left=left)
        if now - self.noted > 10:
            self.noted = now
            note([self])


@contextmanager
def awake():
    """Keep the computer from going to sleep while the scan runs. The screen may still go dark."""
    helper = None
    if sys.platform == 'darwin' and Path('/usr/bin/caffeinate').is_file():
        try:
            helper = subprocess.Popen(['/usr/bin/caffeinate', '-i', '-m', '-w', str(os.getpid())], stdin=subprocess.DEVNULL,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass
    elif portable.WINDOWS:
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)
    try:
        yield
    finally:
        if helper:
            helper.terminate()
            helper.wait()
        elif portable.WINDOWS:
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)


@contextmanager
def scratch(folder):
    """Every temporary file of the scan stays in its private folder."""
    place, before = folder / 'tmp', tempfile.tempdir
    portable.remove_tree(place) if place.exists() else None
    place.mkdir(mode=0o700)
    tempfile.tempdir = str(place)
    try:
        yield
    finally:
        tempfile.tempdir = before
        portable.remove_tree(place)


# --------------------------------------------------------------------------- the block Atlas reads
def atlas_block(inventory, checks, spec, columns, shape, changes):
    """Counts under fixed keys for the project in Atlas. No name, no path and no content is in it."""
    stats, total = inventory.sources.stats, spec['totals']
    rows = {}
    for key, (files, size) in inventory.formats.items():
        name = {'No suffix': 'OTHER', 'Other': 'OTHER', 'mbox (no suffix)': 'MBOX', 'eml (no suffix)': 'EML'}.get(key, key.upper())
        row = rows.setdefault(name, dict(format=name, files=0, size=0))
        row['files'] += files
        row['size'] += size
    details = {'kind': edition.EDITION}
    archives = spec['methodology']['archives']
    members, closed = facts_of(spec, checks)
    if archives['opened']:
        details['archives'] = dict(opened=archives['opened'], files=members, added=min(total['unique_contents'] - checks.unique, members - closed),
                                   **({'closed': closed} if closed else {}))
    sealed = [inventory.formats[key] for key in records.SEALED_MAIL if key in inventory.formats]
    mail = dict(messages=checks.messages, repeated=checks.repeated, files=sum(row[0] for row in sealed), bytes=sum(row[1] for row in sealed))
    if edition.EDITION != 'lab' and (mail['messages'] or mail['files']):
        details['mail'] = mail
    if (any(shape[part][key] for part, key in (('runs', 'folders'), ('caches', 'files'), ('versions', 'older_files')))
            or any(shape['programs'].values()) or any(any(row['stages']) for row in shape['stages']['levels'])):
        details['structure'] = shape
    if columns['files_with_matches']:
        details['personal'] = dict(checked=columns['files_checked'], matched=columns['files_with_matches'], labels=columns['labels'])
    states = Counter(state for state, first in zip(checks.states, checks.first) if not first)
    unread = sum(states.values()) - states['protected'] - states['changed']
    left_out = [row for listing in inventory.sources.lists for row in listing.choices]
    gaps = dict(
        folders=stats['unreadable_folders'], unmeasured=stats['unreadable_entries'], unread=unread,
        changed=min(inventory.files - unread, max(states['changed'], changes['changed'] + changes['missing'])),
        archives=archives['partly_readable'] + sum(archives['not_opened'].values()), archiveBytes=checks.closed_bytes,
        skipped=stats['credential_folders'], skippedFiles=sum(row['files'] or 0 for row in left_out),
        skippedUncounted=sum(row['files'] is None for row in left_out))
    if not gaps['archives']:
        gaps['archiveBytes'] = 0
    if any(gaps.values()):
        details['gaps'] = {key: value for key, value in gaps.items() if value}
    return dict(rows=sorted(rows.values(), key=lambda row: (-row['files'], row['format'])), copies=inventory.copies[0], details=details)


def facts_of(spec, checks):
    """(files inside archives, those of them that were counted without being read)."""
    total = spec['totals']
    members = total['files'] - total['held_files']
    closed = members - (total['hashed_files'] - checks.hashed)
    require(0 <= closed <= members and total['unique_contents'] >= checks.unique)
    return members, closed


# --------------------------------------------------------------------------- the result
def save_place(path):
    place = Path(os.path.realpath(os.path.expanduser(str(path))))
    try:
        place.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=place):
            pass
    except OSError as error:
        raise Problem(f'The result cannot be saved in {place}. Choose another folder.') from error
    return place


def save_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8', newline='\n')


def write_names(folder, inventory, roots, left_out):
    """The list that connects the IDs in spec.json with names. It stays on this computer."""
    folder.mkdir(mode=0o700)
    bases = [plain(root) for root in roots]

    def full(index, rel):
        return os.path.join(bases[index], *rel.split('/')) if rel else bases[index]
    with open(folder / 'File names.csv', 'w', encoding='utf-8-sig', newline='', errors='backslashreplace') as stream:
        writer = csv.writer(stream)
        writer.writerow(['File ID', 'Folder ID', 'File', 'SHA-256'])
        for position, entry in enumerate(inventory.entries, 1):
            digest = inventory.checks.digests[32 * position - 32:32 * position]
            writer.writerow([inventory.file_id(position), inventory.trees[entry.root].ids[entry.rel.rpartition('/')[0]],
                             '(protected name)' if entry.credential else full(entry.root, entry.rel), digest.hex() if any(digest) else ''])
    with open(folder / 'Folder names.csv', 'w', encoding='utf-8-sig', newline='', errors='backslashreplace') as stream:
        writer = csv.writer(stream)
        writer.writerow(['Source', 'Folder ID', 'Folder'])
        for number, tree in enumerate(inventory.trees):
            for path in tree.order:
                writer.writerow([f'Source {number + 1}', tree.ids[path], full(number, path)])
    if left_out:
        with open(folder / 'Left out.csv', 'w', encoding='utf-8-sig', newline='', errors='backslashreplace') as stream:
            writer = csv.writer(stream)
            writer.writerow(['Reason', 'Files', 'Folder or file'])
            writer.writerows([reason, files, full(index, rel)] for reason, files, index, rel in left_out)
    if inventory.projects:
        with open(folder / 'Project codes.csv', 'w', encoding='utf-8-sig', newline='', errors='backslashreplace') as stream:
            writer = csv.writer(stream)
            writer.writerow(['Project ID', 'Code'])
            writer.writerows([number, code] for code, (number, _) in inventory.projects.items())


def publish(staged, place, created):
    """Give the finished folder its name in one step. An earlier result is never replaced."""
    name = f'{RESULT} {created.astimezone().strftime("%Y-%m-%d %H-%M")}'
    for number in range(1, 100):
        target = place / (name if number == 1 else f'{name} ({number})')
        if not target.exists():
            try:
                portable.retry(lambda: os.rename(staged, target))
                return target
            except OSError:
                if target.exists():
                    continue
                raise
    raise FileExistsError(f'{name} exists already')


def counted_down(total, emit):
    done = [0]

    def more(rows):
        done[0] += rows
        emit('writing', rows=total, done=min(done[0], total))
    return more


def run(sources, save, *, emit, work=None, include=(), workers=None, stop_after=None):
    """Scan the sources and return the numbers of the closing summary. Raises Problem or Interrupted."""
    roots = choose(sources)
    allowed = included(roots, include)
    place = save_place(save)
    saved.expire(work)
    folder = saved.private(saved.folder_of(edition.EDITION, roots, work))
    if saved.read(folder) is None:
        saved.write(folder, edition=edition.EDITION, sources=[str(root) for root in roots], started=saved.now().isoformat())
    saved.write(folder, save=str(place), include=[str(path) for path in include], finished=None)
    issues = {}                                     # what could not be counted or read, for the private list

    def on_issue(reason, index, relative):
        if len(issues) < MOST_ISSUES:
            issues[reason, None, index, relative] = True
    if shutil.disk_usage(folder).free < LOW_SPACE:
        emit('notice', text='This computer has less than 5 GB of free space. Large archives may be counted without being opened.')
    own = set()
    for path in (saved.base(work), Path(__file__).resolve().parents[1]):
        info = os.stat(path)
        own.add((info.st_dev, info.st_ino))
    reading = []                                    # the progress of the pass that reads the files
    try:
        with awake(), scratch(folder):
            for attempt in (1, 2):
                try:
                    result = _scan(roots, place, folder, emit, on_issue, own, allowed, workers, stop_after, reading, issues)
                    break
                except sqlite3.DatabaseError as error:
                    fault = getattr(error, 'sqlite_errorcode', 0) & 0xff
                    if fault == sqlite3.SQLITE_FULL:
                        note(reading)
                        raise Interrupted('The disk of this computer is full. The finished part is saved. Free some space, then start the same scan again to continue.') from error
                    # The saved part cannot be read, for example after a power cut. It is only a shortcut: read again.
                    if attempt == 2 or fault not in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
                        raise
                    issues.clear()
                    emit('notice', text='The saved part of this scan could not be read. The scan starts from the beginning.')
                    for name in (saved.CACHE, saved.CACHE + '-wal', saved.CACHE + '-shm', saved.CACHE + '-journal'):
                        portable.remove_file(folder / name)
    except formatspec.SourceLost as error:
        note(reading)
        name = plain(roots[error.args[0]])
        raise Interrupted(f'{name} is no longer connected. The finished part is saved. Connect it again and continue.', name) from None
    except (formatspec.SpecInterrupted, KeyboardInterrupt):
        note(reading)
        raise Interrupted('The scan stopped. The finished part is saved. Start the same scan again to continue.') from None
    except formatspec.SpecConfigError as error:
        raise Problem('This scan is already running.' if 'output folder' in str(error) else str(error)) from None
    if any(row['eligible'] for row in result['skipped']):
        # The person may still include one of these folders. That scan then reads only what is new.
        saved.write(folder, finished=saved.now().isoformat())
    else:
        saved.remove(folder)
    return result


def note(reading):
    """Write down how far the scan came, for the offer to continue it. A note that cannot be written ends no scan."""
    for progress in reading[-1:]:
        try:
            saved.write(progress.folder, files=progress.files, done=progress.done)
        except OSError:
            pass


def _scan(roots, place, folder, emit, on_issue, own, allowed, workers, stop_after, reading, issues):
    listings = Sources(emit, on_issue, allowed, frozenset(own), {i: left_out_at_top(root) for i, root in enumerate(roots)})
    state = {}

    def walk(paths):
        entries, stats = listings.scan(paths)
        if not entries:
            raise Problem('No files could be opened there. This account may not have access.' if stats['unreadable_entries'] or stats['unreadable_folders'] else
                          'No files were found there. Hidden files and folders named like key stores are left out.')
        return entries, stats

    def finish(paths, entries, stats, spec, connection):
        emit('sampling', files=len(entries))
        columns = state['columns'] = {}
        profile = profiler.profile(paths, folder, walked=(paths, entries, stats), totals=spec['totals'], workers=workers, columns=columns)
        emit('checking', files=len(entries))
        checks = state['checks'] = records.Checks(connection, entries, [listing.folders for listing in listings.lists], on_issue)
        changes = state['changes'] = listings.verify(paths)
        spec[edition.KEY] = edition.summarize(entries, profile['generated_at'])
        if changes:
            mark_partial(profile)
            profile['limitations'].append('A second listing at the end of the scan differed. The counts are those of the first listing.')
        require((profile['inventory']['files'], profile['inventory']['bytes']) == (len(entries), listings.bytes))
        state['profile'] = profile
        del checks

    def progress(*arguments):
        reading.append(Progress(emit, folder, *arguments))
        return reading[-1]
    for attempt in range(30):
        try:
            with observe_formats() as formats:
                spec = formatspec.run_spec([str(root) for root in roots], folder, workers=workers, tools=tools(roots), stop_after=stop_after, walked=finish,
                                           walker=walk, progress=progress, left_out=True)
            break
        except formatspec.SpecConfigError as error:
            if 'output folder' not in str(error) or attempt == 29:
                raise
            time.sleep(.5)                      # the scan stopped a moment ago still holds its lock
    checks, changes, profile = state['checks'], state['changes'], state['profile']
    stats, total = listings.stats, spec['totals']
    require((total['held_files'], total['held_bytes']) == (len(listings.entries), listings.bytes))
    records.check_formats(spec, formats)
    created = datetime.fromisoformat(profile['generated_at'])
    inventory = records.Inventory(listings, roots, checks, created.year)
    require({row['year']: (row['files'], row['bytes']) for row in spec[edition.KEY]['years']} == {year: tuple(row[:2]) for year, row in inventory.years.items()})
    # One number of copies in every result: counted files with the content of an earlier one. Empty files are no copies of each other.
    compared, duplicates = inventory.distinct[0] + inventory.copies[0], profile['metrics']['duplicate_files']
    duplicates.update(value=inventory.copies[0] if compared else None, denominator=compared, coverage={**duplicates['coverage'], 'hashed_files': compared},
                      method='exact full-byte SHA-256 comparison of the counted files; copies beyond the first file of each content; empty files and files inside archives left out')
    shape = records.add_structures(shapes(listings, inventory))
    spec[edition.KEY].update(atlas_block(inventory, checks, spec, state['columns'], shape, changes))
    history, held = repositories.History(), [sorted([*listing.git, *listing.bare]) for listing in listings.lists]
    if any(held):
        emit('history', repositories=sum(map(len, held)))
        for index, (root, paths) in enumerate(zip(roots, held)):
            for path in paths:
                history.add(root / path, (index, path.rpartition('/')[0] if path.rpartition('/')[2] == '.git' else path))
    found = contents.Contents(inventory, [[path.rpartition('/')[0] for path in listing.git] + listing.bare + listing.linked for listing in listings.lists], history)
    members, _ = facts_of(spec, checks)
    facts = dict(members=members, new_members=(spec.get('archives') or {}).get('total', {}).get('new_files', 0), messages=checks.messages)
    rows = inventory.files + inventory.folders
    counted = counted_down(rows, emit)
    emit('writing', rows=rows, done=0)
    staged = place / f'.atlas-scan-{secrets.token_hex(8)}'       # with the rights of its place; Windows would keep those of tempfile for good
    try:
        staged.mkdir()
        for name, data in (('spec.json', spec), ('profile.json', profile)):
            save_json(staged / name, data)
        report.read(staged / 'profile.json', staged / 'spec.json')
        for key in ('formats', 'years'):            # checked against the counted files above; the inventory lists both
            del spec[edition.KEY][key]
        save_json(staged / 'spec.json', spec)
        storage, system_disk = [kind(root) for root in roots], any(map(is_system_disk, roots))
        page = tables.first_page(inventory, found, history, facts, shape, spec, storage, created, system_disk)
        with open(staged / 'Data Card.pdf', 'xb') as stream:
            card.write_card(stream, page, inventory, found, history, spec, storage, created, system_disk, profile['scope']['enumeration_complete'])
        tables.add_inventory(staged / 'spec.json', page, inventory, found, counted)
        write_names(staged / PRIVATE, inventory, roots, [*((BY_NAME, row['files'], *row['identity']) for row in listings.choices), *issues])
        if os.name != 'nt':
            os.chmod(staged, 0o755)
        target = publish(staged, place, created)
    except OSError as error:
        raise Problem(f'The result cannot be saved in {place}: {error.strerror or error}. The finished part is kept. Start the same scan again, if needed with another folder.') from error
    finally:
        if staged.exists():
            portable.remove_tree(staged)
    denied = sum(state == 'Access denied' for listing in listings.lists for state in listing.folders.values())
    result = dict(folder=str(target), files=inventory.files, bytes=inventory.bytes, folders=inventory.folders, copies=inventory.copies[0],
                  distinct=inventory.distinct[0], members=members, messages=checks.messages, main=[[label, *inventory.main[k]] for k, label in enumerate(records.COLUMNS)],
                  unchecked=inventory.unchecked[0], denied=denied, incomplete=stats['unreadable_folders'] - denied, unmeasured=stats['unreadable_entries'],
                  changed=sum(changes.values()), offline=stats['offline'], skipped=listings.choices, listed=bool(listings.choices or issues))
    return result


def mark_partial(value):
    if isinstance(value, dict):
        if 'enumeration_complete' in value:
            value['enumeration_complete'] = False
        for child in value.values():
            mark_partial(child)
    elif isinstance(value, list):
        for child in value:
            mark_partial(child)


def shapes(listings, inventory):
    """Runs, caches, versions, programs and stages, for each source on its own."""
    def first_bytes(entry):
        return None if entry.offline else formatspec.head_of(entry.path, 16) or None
    out, start = [], 0
    for listing in listings.lists:
        stop = start + len(listing.entries)
        out.append(structure.measure(edition.EDITION, listing.entries, listing.folders, inventory.kinds[start:stop], first_bytes))
        start = stop
    return out
