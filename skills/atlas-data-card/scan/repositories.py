"""The history of Git repositories: how many commits, from when to when, and by how many people.

The object store is read directly. No program is started, nothing is fetched, and files, messages and names in the history are not
looked at. Commits and people are kept as short checksums in this process, so a second clone of a repository adds nothing."""
from array import array
from collections import defaultdict
import hashlib
import mmap
import os
from pathlib import Path
import re
import stat
import struct
import sys
import time
import zlib

from profiler import open_nofollow

COMMIT, OFFSET, NAMED = 1, 6, 7         # types of objects in a pack: a commit, and a difference to another object
SECONDS = 180                           # for one repository
MOST_OBJECT = 1024 * 1024               # no commit is larger
_AUTHOR = re.compile(rb'^author (.*?) ?<([^<>\n]*)> (-?\d{1,12}) [+-]\d{4}$', re.M)
_PARENT = re.compile(rb'^parent ([0-9a-f]{40})$', re.M)
_BRANCH = re.compile(r'refs/(?:heads|tags|remotes)/.')


def _check(condition):
    if not condition:
        raise ValueError('damaged repository')


def _mapped(path):
    descriptor = open_nofollow(path)
    try:
        return mmap.mmap(descriptor, 0, access=mmap.ACCESS_READ)
    finally:
        os.close(descriptor)


def _inflated(data):
    return zlib.decompressobj().decompress(data, MOST_OBJECT)


def _patched(base, delta):
    """The object that a difference describes, from the object it is a difference to."""
    at = 0

    def number():
        nonlocal at
        value = shift = 0
        while True:
            byte = delta[at]
            at += 1
            value |= (byte & 127) << shift
            shift += 7
            if not byte & 128:
                return value
    _check(number() == len(base))
    size, out = number(), bytearray()
    while at < len(delta):
        step = delta[at]
        at += 1
        if step & 128:
            start = length = 0
            for k in range(4):
                if step >> k & 1:
                    start |= delta[at] << 8 * k
                    at += 1
            for k in range(3):
                if step >> 4 + k & 1:
                    length |= delta[at] << 8 * k
                    at += 1
            out += base[start:start + (length or 65536)]
        else:
            _check(step)
            out += delta[at:at + step]
            at += step
    _check(len(out) == size)
    return bytes(out)


class Pack:
    """One pack with its index, version 2. Objects are told by where they start."""
    def __init__(self, index, pack):
        self.data = _mapped(pack)
        with _mapped(index) as listed:
            _check(listed[:8] == b'\xfftOc\0\0\0\2' and self.data[:4] == b'PACK')
            count = struct.unpack_from('>I', listed, 8 + 255 * 4)[0]
            names = 8 + 256 * 4
            offsets = names + 24 * count
            large = offsets + 4 * count
            _check(len(listed) >= large + 40)
            self.names = listed[names:names + 20 * count]
            starts = array('I', listed[offsets:large])
            if sys.byteorder == 'little':
                starts.byteswap()
            self.starts = [start if start < 1 << 31 else struct.unpack_from('>Q', listed, large + 8 * (start & 0x7fffffff))[0] for start in starts]
        self.types, self.at = {}, None

    def close(self):
        self.data.close()

    def head(self, start):
        """(type, size, where the data begins, where the object it differs from begins)."""
        data, at = self.data, start
        byte = data[at]
        at += 1
        kind, size, shift = byte >> 4 & 7, byte & 15, 4
        while byte & 128:
            byte = data[at]
            at += 1
            size |= (byte & 127) << shift
            shift += 7
        base = None
        if kind == OFFSET:
            byte = data[at]
            at += 1
            back = byte & 127
            while byte & 128:
                byte = data[at]
                at += 1
                back = back + 1 << 7 | byte & 127
            base = start - back
            _check(0 < base < start)
        elif kind == NAMED:
            if self.at is None:
                self.at = {self.names[20 * k:20 * k + 20]: place for k, place in enumerate(self.starts)}
            base = self.at.get(data[at:at + 20])
            at += 20
            _check(base is not None)
        return kind, size, at, base

    def type(self, start):
        """The type of an object, through all the differences it is made of."""
        path, types = [], self.types
        while start not in types:
            kind = self.data[start] >> 4 & 7
            if kind < OFFSET:
                types[start] = kind
                break
            path.append(start)
            _check(len(path) < 100_000)
            start = self.head(start)[3]
        found = types[start]
        for place in path:
            types[place] = found
        return found

    def content(self, start):
        steps = []
        while True:
            kind, size, at, base = self.head(start)
            _check(size <= MOST_OBJECT and len(steps) < 10_000)
            data = _inflated(self.data[at:at + size + size // 1000 + 64])
            _check(len(data) == size)
            if base is None:
                break
            steps.append(data)
            start = base
        for step in reversed(steps):
            data = _patched(data, step)
        return data


def _tips(folder):
    """The commits that the branches and tags of a repository point to, as short checksums."""
    found = {}

    def add(name, value):
        _check(not re.fullmatch(r'[0-9a-f]{64}', value))        # a repository with another kind of checksum
        if _BRANCH.match(name) and re.fullmatch(r'[0-9a-f]{40}', value):
            found[name] = bytes.fromhex(value)[:8]
    packed, name = folder / 'packed-refs', ''
    if packed.is_file() and not packed.is_symlink():
        with open(packed, encoding='ascii', errors='replace') as lines:
            for line in lines:
                if line.startswith('^'):                    # the commit of the tag in the line before
                    add(name, line[1:].strip())
                elif not line.startswith('#'):
                    value, _, name = line.strip().partition(' ')
                    add(name, value)
    for part in ('heads', 'tags', 'remotes'):               # newer than what is packed
        for base, _, files in os.walk(folder / 'refs' / part):
            for name in files:
                path = Path(base) / name
                if not path.is_symlink() and path.stat().st_size < 256:
                    add(path.relative_to(folder).as_posix(), path.read_text('ascii', 'replace').strip())
    head = folder / 'HEAD'
    if head.is_file():                                      # a checkout without a branch
        add('refs/heads/HEAD', head.read_text('ascii', 'replace').strip())
    return set(found.values())


def _year(when, scan_year):
    """The year of a commit, or None: a date before 1990 or after the scan is a clock that was wrong."""
    year = time.gmtime(when).tm_year if 0 < when < 1 << 33 else 0
    return year if 1990 <= year <= scan_year else None


class History:
    """The repositories of a scan and their commits, each commit counted once."""
    def __init__(self):
        self.unread = 0
        self.commits = {}                   # short checksum of a commit: [time, person, the repositories that hold it as bits]
        self.tips = []                      # of each repository that was read: (number of commits, the commits its branches end with)
        self.about = []                     # of the same ones: [place, commits, first and last time, people]

    def add(self, folder, place=None):
        """Read the repository whose objects lie in folder (a .git folder or a bare repository). place: what the caller calls it."""
        try:
            folder = Path(folder)
            tips = _tips(folder)
            found = self._read(folder, time.monotonic() + SECONDS)
            _check(tips or not found)
            cut = folder / 'shallow'            # a clone without the whole history: what lies before these commits was left out
            ends = {bytes.fromhex(line)[:8] for line in cut.read_text('ascii').split()} if cut.is_file() else set()
        except (OSError, ValueError, IndexError, struct.error, zlib.error, OverflowError, TimeoutError):
            self.unread += 1
            return
        waiting, bit, number, tips = list(tips), 1 << len(self.tips), 0, tips & found.keys()
        times, people = [], set()
        while waiting:                      # only what the branches and tags hold, not what was replaced
            name = waiting.pop()
            row = found.pop(name, None)
            if row:
                number += 1
                people.add(row[1])
                if _year(row[0], time.gmtime().tm_year):
                    times.append(row[0])
                self.commits.setdefault(name, [*row[:2], 0])[2] |= bit
                waiting += () if name in ends else row[2]
        self.tips.append((number, tips))
        self.about.append([place, number, min(times, default=None), max(times, default=None), len(people - {None})])

    def single(self):
        """[(what is known about a repository, the places of it and its clones)], without empty ones. A clone: every commit is in another one."""
        whole, places = [], defaultdict(list)
        for number, (commits, tips) in enumerate(self.tips):
            held = -1 if commits else 0
            for name in tips:
                held &= self.commits[name][2]
            holders = []
            while held:
                holders.append((held & -held).bit_length() - 1)
                held &= held - 1
            for other in holders:
                places[other].append(self.about[number][0])
            if commits and number == max(holders, key=lambda other: (self.tips[other][0], -other)):
                whole.append(number)
        return [(self.about[number], places[number]) for number in whole]

    @property
    def repositories(self):
        return len(self.single()) + self.unread

    @staticmethod
    def _read(folder, until):
        """{short checksum: (time, person, short checksums of the commits before)} of all commits in the object store."""
        objects, found = folder / 'objects', {}
        _check(stat.S_ISDIR(os.lstat(objects).st_mode))

        def keep(name, data):
            head = data.partition(b'\n\n')[0]
            author = _AUTHOR.search(head)
            if author:
                robot = b'[bot]' in author[1].lower() or b'[bot]' in author[2].lower()
                found[name] = (int(author[3]), None if robot else hashlib.blake2b(author[2].strip().lower(), digest_size=8).digest(),
                               tuple(bytes.fromhex(name.decode())[:8] for name in _PARENT.findall(head)))
        packs = objects / 'pack'
        for index in sorted(packs.glob('*.idx')) if packs.is_dir() else ():
            pack = Pack(index, index.with_suffix('.pack'))
            try:
                data = pack.data
                for number, start in enumerate(pack.starts):
                    kind = data[start] >> 4 & 7
                    if kind == COMMIT or kind >= OFFSET and pack.type(start) == COMMIT:
                        keep(pack.names[20 * number:20 * number + 8], pack.content(start))
                    if number % 4096 == 0 and time.monotonic() > until:
                        raise TimeoutError
            finally:
                pack.close()
        for near in os.scandir(objects):
            if len(near.name) != 2 or not near.is_dir(follow_symlinks=False):
                continue
            for item in os.scandir(near.path):
                if len(item.name) == 38 and item.is_file(follow_symlinks=False):
                    descriptor = open_nofollow(item.path)
                    try:
                        data = os.read(descriptor, 65536)
                    finally:
                        os.close(descriptor)
                    if zlib.decompressobj().decompress(data, 7) == b'commit ':
                        keep(bytes.fromhex(near.name + item.name)[:8], _inflated(data).partition(b'\0')[2])
            if time.monotonic() > until:
                raise TimeoutError
        return found

    @property
    def people(self):
        """Different email addresses of authors, without the accounts of programs."""
        return len({person for _, person, _ in self.commits.values()} - {None})

    def years(self, scan_year):
        """[year, commits, people] of every year, None last."""
        found = {}
        for when, person, _ in self.commits.values():
            row = found.setdefault(_year(when, scan_year), [0, set()])
            row[0] += 1
            row[1].add(person)
        return [[year, row[0], len(row[1] - {None})] for year, row in sorted(found.items(), key=lambda item: (item[0] is None, item[0]))]

    def period(self, scan_year):
        """The times of the first and the last commit, or None."""
        times = [when for when, _, _ in self.commits.values() if _year(when, scan_year)]
        return (min(times), max(times)) if times else None
