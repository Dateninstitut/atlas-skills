"""The listing of the selected folders, drives and network shares: read-only, through descriptors, without following a link.

Every source is walked once and gives one Listing. Sources puts them together for the one pass over all of them. See NOTICE.txt.
"""
from collections import Counter, defaultdict
from contextlib import contextmanager
import os
from pathlib import Path
import re
import stat
import time
import unicodedata

import formatspec
import portable
from profiler import open_nofollow
from spec_taxonomy import (is_sensitive_path, HASH_ONLY, CONTENT_DECIDED_EXTENSIONS, CONTENT_HEAD_BYTES, COMPRESSED_DATA,
                           content_kind, raw_extension)


class Item(formatspec.Entry):
    # cleared: a .asc or .spc file whose first bytes showed data. It is counted and checksummed, never parsed.
    # program: which program wrote a .prt or .asm file. belongs: 'run' or 'cache' for a file of an instrument run or an engine cache.
    # message: one email in a file of its own, without an extension (Maildir).
    __slots__ = ('offline','inferred_mbox','message','hash_only','cleared','program','belongs')


def offline(info):
    # macOS SF_DATALESS. Windows OFFLINE, RECALL_ON_OPEN, RECALL_ON_DATA_ACCESS.
    return bool(getattr(info, 'st_flags', 0) & 0x40000000 or
                getattr(info, 'st_file_attributes', 0) & (0x1000 | 0x40000 | 0x400000))


# What a system or a storage box keeps on a drive for itself: deleted files, snapshots, search indexes and previews. A company
# drive holds them at its top, a file server also below its shares. They are told by their exact names, left out and counted.
SYSTEM_FOLDERS = frozenset([
    '$recycle.bin', 'recycler', 'recycled', 'system volume information', '$windows.~bt', '$windows.~ws', '$winreagent', 'config.msi',
    'lost+found', '@eadir', '#recycle', '@recycle', '@recently-snapshot', '#snapshot', '~snapshot', '.snapshot', '.snapshots', '.zfs',
    '.spotlight-v100', '.trashes', '.trash', '.fseventsd', '.documentrevisions-v100', '.temporaryitems', '.apdisk'])
# On the disk the computer starts from, the folders of the system and its programs are left out as well, at the top only.
SYSTEM_DISK = {
    'nt': frozenset(['windows', 'windows.old', 'program files', 'program files (x86)', 'programdata', 'recovery', 'perflogs', 'msocache',
                     '$sysreset', '$getcurrent', 'boot', 'efi', 'documents and settings', 'onedrivetemp']),
    'posix': frozenset(['proc', 'sys', 'dev', 'run', 'tmp', 'boot', 'bin', 'sbin', 'lib', 'lib32', 'lib64', 'libx32', 'usr', 'etc', 'snap'])}
# Previews and folder settings that Windows hides on its own drives; on a network share they are visible to other systems.
SYSTEM_FILES = frozenset(['thumbs.db', 'ehthumbs.db', 'ehthumbs_vista.db', 'desktop.ini', 'icon\r'])
# The scanner's own results are never part of what it counts.
OWN_RESULT = re.compile(r'Atlas scan \d{4}-\d\d-\d\d \d\d-\d\d(?: \(\d+\))?')


def own_result(folder, name):
    return bool(OWN_RESULT.fullmatch(name)) and (folder / name / 'spec.json').is_file() and (folder / name / 'Inventory.xlsx').is_file()


class RecheckEntry:
    """Independent enumeration API for the second look at the same OS view."""
    def __init__(self, fd, parent, name):
        self.fd=fd
        self.name=name
        self.path=os.path.join(str(parent),name)
        self._info=None

    def stat(self, *, follow_symlinks):
        if follow_symlinks:
            raise ValueError('Links are excluded.')
        if self._info is None:
            self._info=(os.lstat(self.path) if portable.WINDOWS else
                        os.stat(self.name,dir_fd=self.fd,follow_symlinks=False))
        return self._info

    def is_symlink(self):
        return stat.S_ISLNK(self.stat(follow_symlinks=False).st_mode)


@contextmanager
def child_entries(fd, directory, verifying):
    target=portable.scandir_target(fd,directory)
    if verifying:
        names=os.listdir(target)
        yield (RecheckEntry(fd,directory,name) for name in names)
    else:
        with os.scandir(target) as entries:
            yield entries


def merge_amounts(row, amounts):
    for key, value in zip(('files', 'bytes'), amounts):
        row[key] = None if row[key] is None or value is None else row[key] + value


def metadata_only(root, initial, verifying):
    """Count regular entries only. Never open a file, follow a link or export child names."""
    pending = [(root, initial)]
    files = size = 0
    try:
        while pending:
            directory, info = pending.pop()
            if offline(info):
                return None, None
            fd = open_nofollow(directory, directory=True)
            try:
                if not portable.WINDOWS and not os.path.samestat(info, os.fstat(fd)):
                    return None, None
                with child_entries(fd, directory, verifying) as entries:
                    for item in entries:
                        meta = portable.entry_stat(item)
                        if portable.is_link_stat(meta):
                            continue
                        if stat.S_ISDIR(meta.st_mode):
                            pending.append((directory / item.name, meta))
                        elif stat.S_ISREG(meta.st_mode):
                            files += 1
                            size += meta.st_size
            finally:
                os.close(fd)
    except OSError:
        return None, None
    return files, size


class Listing:
    """The files and folders of one source."""
    def __init__(self, emit, on_issue, allowed=(), index=0, own=frozenset(), before=None, top=frozenset()):
        self.index = index
        self.top = top                      # names left out directly below the source: the system's own folders on its disk
        self.own = own                      # (device, file) of the folders the scanner itself writes to
        self.before = before or (lambda: (0, 0, 0))         # what the sources before this one hold, for the progress line
        self.report = emit
        self.on_issue = on_issue
        self.folders = {}
        self.stats = Counter()
        self.entries = []
        self.bytes = 0
        self.recheck = None
        self.allowed = [[number, unicodedata.normalize('NFC', path)] for number, path in allowed]
        self.choices = []
        self.omissions = {}
        self.hidden = dict(files=0, bytes=0)
        self.git = []                       # hidden .git folders: only the history of their commits is read
        self.linked = []                    # folders of code whose .git is a file
        self.system = 0                     # system folders left out by their exact names
        # Folders skipped by name that the person approved with --include, and the files counted inside them.
        self.approved = dict(folders=0, files=0, bytes=0)

    @property
    def included(self):
        return self.approved['folders'] > 0

    @property
    def bare(self):
        """The paths of Git repositories without a checkout: folders with HEAD, objects and refs."""
        found = []
        for entry in self.entries:
            parent, _, name = entry.rel.rpartition('/')
            prefix = parent + '/' if parent else ''
            if name == 'HEAD' and prefix + 'objects' in self.folders and prefix + 'refs' in self.folders:
                found.append(parent)
        return found

    def emit(self, phase):
        files, folders, size = self.before()
        self.report(phase, files=files + len(self.entries), folders=folders + len(self.folders), bytes=size + self.bytes)

    def omit(self, reason, amounts, folders=1):
        row = self.omissions.setdefault(reason, dict(reason=reason, folders=0, files=0, bytes=0))
        row['folders'] += folders
        merge_amounts(row, amounts)

    def scan(self, root, verifying=False):
        pending = [(root, '', False)]
        files, stats = self.entries, self.stats
        phase = 'verifying' if verifying else 'listing'
        last = 0
        while pending:
            directory, relative, inside_approved = pending.pop()
            if time.monotonic() - last >= .4:
                self.emit(phase)
                last = time.monotonic()
            any_entry, bad = False, False
            try:
                fd = open_nofollow(directory, directory=True)
                try:
                    info = os.fstat(fd)
                    if (info.st_dev, info.st_ino) in self.own:
                        continue
                    with child_entries(fd,directory,verifying) as entries:
                        for item in entries:
                            name = item.name
                            child = relative + '/' + name if relative else name
                            try:
                                if portable.is_link_entry(item):
                                    any_entry = True
                                    stats['symlinks'] += 1
                                    continue
                                hidden = name.startswith('.') or portable.hidden_entry(item)
                                info = portable.entry_stat(item)
                            except OSError:
                                any_entry = True
                                stats['unreadable_entries'] += 1
                                self.on_issue('File metadata unavailable',self.index,child)
                                bad = True
                                continue
                            if portable.is_link_stat(info):
                                any_entry = True
                                stats['symlinks'] += 1
                                continue
                            is_dir = stat.S_ISDIR(info.st_mode)
                            if is_dir and (name.lower() in SYSTEM_FOLDERS or not relative and name.lower() in self.top):
                                self.system += 1
                                continue
                            if is_dir and own_result(directory, name):
                                continue
                            any_entry = True
                            # The Finder hides what carries this mark, such as the Library folder of an account.
                            hidden = (hidden or bool(getattr(info, 'st_flags', 0) & stat.UF_HIDDEN) or not is_dir and name.lower() in SYSTEM_FILES)
                            if hidden:
                                stats['hidden_entries'] += 1
                                if is_dir:
                                    merge_amounts(self.hidden, metadata_only(directory / name, info, verifying))
                                    if name == '.git':
                                        self.git.append(child)
                                elif stat.S_ISREG(info.st_mode):
                                    merge_amounts(self.hidden, (1, info.st_size))
                                    if name == '.git':              # a submodule or a second working tree: its history lies elsewhere
                                        self.linked.append(relative)
                                continue
                            protected = is_sensitive_path((name,), directory=is_dir)
                            if is_dir:
                                # A folder skipped by name is counted only when the person names its exact place (--include).
                                identity = [self.index, child]
                                approved = protected and not offline(info) and [identity[0], unicodedata.normalize('NFC', identity[1])] in self.allowed
                                if approved:
                                    self.approved['folders'] += 1
                                    protected = False
                                if protected:
                                    stats['credential_folders'] += 1
                                    amounts = metadata_only(directory / name, info, verifying)
                                    self.omit('name', amounts)
                                    if not verifying:
                                        self.choices.append(dict(identity=identity, files=amounts[0], bytes=amounts[1],
                                                                 eligible=not offline(info)))
                                elif offline(info):
                                    self.omit('offline', (None, None))
                                    self.folders[child] = 'Online only'
                                    stats['unreadable_folders'] += 1
                                    stats['offline_folders'] += 1
                                    self.on_issue('Online-only folder',self.index,child)
                                else:
                                    pending.append((directory / name, child, inside_approved or approved))
                            elif stat.S_ISREG(info.st_mode):
                                keynote = cleared = False
                                extension = raw_extension(name)
                                hash_only = extension in HASH_ONLY or name.lower().endswith(COMPRESSED_DATA)
                                if protected and not offline(info) and extension == 'key':
                                    protected, keynote = formatspec.classify_file(str(directory / name), name)
                                elif (extension in CONTENT_DECIDED_EXTENSIONS and not offline(info) and not verifying
                                      and not name.startswith('.') and not is_sensitive_path((name[:-len(extension) - 1],))):
                                    # The first bytes decide: key material stays protected, measured data is
                                    # checksummed without parsing, anything else follows the edition's rule. A name
                                    # that is protected by its words is never opened, as for a .key file.
                                    kind = content_kind(extension, formatspec.head_of(str(directory / name), CONTENT_HEAD_BYTES),
                                                        info.st_size)
                                    if kind == 'key':
                                        protected = True
                                    elif kind == 'data':
                                        protected, cleared, hash_only = False, True, True
                                entry = Item(self.index, child, str(directory / name), info.st_size, info.st_mtime_ns,
                                             *portable.identity(info)[:2], protected)
                                entry.keynote = keynote
                                entry.cleared = cleared
                                entry.hash_only = hash_only
                                entry.offline = offline(info)
                                files.append(entry)
                                self.bytes += entry.size
                                if inside_approved:
                                    self.approved['files'] += 1
                                    self.approved['bytes'] += entry.size
                                if protected:
                                    stats['protected'] += 1
                                elif entry.offline:
                                    stats['offline'] += 1
                                    self.on_issue('Online-only file',self.index,child)
                                if len(files) % 512 == 0 and time.monotonic() - last >= .4:
                                    self.emit(phase)
                                    last = time.monotonic()
                            else:
                                stats['special_files'] += 1
                finally:
                    os.close(fd)
            except OSError as exc:
                stats['unreadable_folders'] += 1
                reason = 'Access denied' if isinstance(exc, PermissionError) and not any_entry else 'Listing incomplete'
                self.folders[relative] = reason
                self.omit('denied' if reason == 'Access denied' else 'partial', (None, None))
                self.on_issue(reason,self.index,relative)
                continue
            if bad:
                self.omit('metadata', (None, None), 0)
            self.folders[relative] = 'Listing incomplete' if bad else 'Listed' if any_entry else 'Empty'
        files.sort(key=lambda e: e.rel)
        self.emit(phase)

    def recheck_of(self, root):
        """The changes a second look at the same tree finds, without following links or reopening file data."""
        check = Listing(self.report, self.on_issue, self.allowed, self.index, self.own, self.before, self.top)
        check.scan(root, verifying=True)
        if check.folders.get('') not in ('Listed', 'Empty') and not check.entries:
            self.recheck = None
            self.on_issue('The selected folder could not be listed again', self.index, '')
            return Counter(selection_unavailable=1)
        self.recheck = dict(files=len(check.entries), bytes=check.bytes, subfolders=len(check.folders) - 1)
        prior = {e.rel: e for e in self.entries}
        changes = Counter()
        for item in check.entries:
            original = prior.pop(item.rel, None)
            if original is None:
                changes['added'] += 1
                self.on_issue('New file since listing', self.index, item.rel)
            elif (item.size, item.mtime_ns, item.dev, item.ino, item.offline) != (
                    original.size, original.mtime_ns, original.dev, original.ino, original.offline):
                changes['changed'] += 1
                self.on_issue('File changed since listing', self.index, item.rel)
        for name in prior:
            changes['missing'] += 1
            self.on_issue('File no longer listed', self.index, name)
        for name in set(self.folders) | set(check.folders):
            if self.folders.get(name) != check.folders.get(name):
                changes['folders_changed'] += 1
                self.on_issue('Folder listing changed', self.index, name)
        if check.omissions != self.omissions or check.approved != self.approved:
            changes['exclusion_or_error_count_delta'] += 1
        for key in ('credential_folders', 'special_files', 'symlinks', 'unreadable_entries'):
            diff = abs(self.stats[key] - check.stats[key])
            if diff:
                changes['exclusion_or_error_count_delta'] += diff
        return changes


class Sources:
    """The listings of all selected sources, for one pass: files that lie on two drives are found as copies."""
    def __init__(self, emit, on_issue, allowed=(), own=frozenset(), tops=None):
        self.make = lambda index: Listing(emit, on_issue, [list(row) for row in allowed], index, own, self.so_far,
                                          (tops or {}).get(index, frozenset()))
        self.lists, self.done = [], (0, 0, 0)
        self.entries, self.stats = [], Counter()

    def so_far(self):
        return self.done

    def _count(self, files, folders, size):
        self.done = tuple(a + b for a, b in zip(self.done, (files, folders, size)))

    def scan(self, roots):
        for index, root in enumerate(roots):
            listing = self.make(index)
            listing.scan(Path(root))
            if formatspec.root_identity(root) is None:
                raise formatspec.SourceLost(index)
            self.lists.append(listing)
            self.entries += listing.entries
            self.stats.update(listing.stats)
            self._count(len(listing.entries), len(listing.folders), listing.bytes)
        self.stats['orphan_volumes'] += formatspec.assign_parts([e for e in self.entries if not e.credential and not e.offline])
        return self.entries, self.stats

    def verify(self, roots):
        """Look at every source again. A drive that is gone now is not a change of its files: the finished part waits for it."""
        self.done = (0, 0, 0)
        changes = Counter()
        for listing, root in zip(self.lists, roots, strict=True):
            changes.update(listing.recheck_of(Path(root)))
            if listing.recheck is None and formatspec.root_identity(root) is None:
                raise formatspec.SourceLost(listing.index)
            self._count(len(listing.entries), len(listing.folders), listing.bytes)
        return changes

    @property
    def bytes(self):
        return sum(listing.bytes for listing in self.lists)

    @property
    def folders(self):
        """Every folder with its listing state, by (source, path)."""
        return {(listing.index, path): state for listing in self.lists for path, state in listing.folders.items()}

    @property
    def choices(self):
        return [row for listing in self.lists for row in listing.choices]


# One process per scan. The observer sees the same rows as spec.json; no path and no digest leaves it.
_active = None


@contextmanager
def observe_formats():
    global _active
    if _active is not None:
        raise RuntimeError('Another scan is active.')
    _active = defaultdict(lambda:[0,0,0,0,set(),0])
    try:
        yield _active
    finally:
        _active = None


def record_format(category, label, size, sha, inside):
    if _active is not None:
        slot = _active[label,category]
        idx = 2 if inside else 0
        slot[idx] += 1
        slot[idx+1] += size
        if sha:
            slot[4].add(sha)
            slot[5] += 1
