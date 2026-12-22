"""The inventory of one scan: every file and folder by an ID, added up once, with each total checked against the others.

Nothing is read again here. The names of files and folders stay in this process; what leaves it are IDs and counts."""
from array import array
from collections import Counter, defaultdict
import json
import re

from categories import MAIN_OF, shown
from contents import own_code
from edition import EDITION, MAIN, year_of
from exports import Exports
from projects import codes_of
from spec_content import message_key
from spec_taxonomy import raw_extension, RECORD_TYPES as LABELS

COLUMNS = [label for label, _ in MAIN['columns']]
COLUMN_OF = {category: k for k, (_, categories) in enumerate(MAIN['columns']) for category in categories}
ROOT = '(root)'
TEMPORARY = frozenset(['tmp', 'temp', 'lck', 'dwl', 'dwl2', 'swp', 'crdownload', 'laccdb', 'ldb'])
MAIL_KINDS = ('eml', 'mbox', 'implicit_mbox', 'maildir')
SEALED_MAIL = ('pst', 'ost', 'olm', 'nsf', 'msg')           # Outlook and Notes keep mail in files that are never opened


def require(condition):
    if not condition:
        raise ValueError('The totals of the scan do not agree. No result was saved.')


_kinds = {}


def describe(entry):
    """(format, category, role) of a file by its name, from the register of file types."""
    if entry.credential:
        found = 'Other', 'Protected file', ''
    else:
        name = entry.name.lower()
        key = raw_extension(name)
        if getattr(entry, 'inferred_mbox', False):
            found = 'mbox (no suffix)', 'Email', ''
        elif getattr(entry, 'message', False):
            found = 'eml (no suffix)', 'Email', ''
        elif key == 'olm':
            found = key, 'Email', ''
        else:
            if name == 'dockerfile' and name in LABELS:
                key = name
            elif name.count('.') >= 2 and '.'.join(name.rsplit('.', 2)[-2:]) in LABELS:
                key = '.'.join(name.rsplit('.', 2)[-2:])
            if not key:
                key = 'No suffix'
            elif key not in LABELS:
                key = 'Other'
            label = LABELS[key]
            if name.startswith('~$') or name.endswith('~') or raw_extension(name) in TEMPORARY:
                found = key, 'Lock / temp files (~$)', ''
            else:
                found = key, label['category'], label['role']
    return _kinds.setdefault(found, found)          # one tuple for all files of a kind


# A Maildir names each delivered message time.unique.host. A server adds the size (,S=2048) or, in cur, the flags (:2,S;
# exports to other file systems write ! or ; for the colon).
MAILDIR_NAME = re.compile(r'\d{9,10}[._][^/\s]*\.[^/\s]+')
MAILDIR_FIELD = re.compile(r',S=\d+|[:!;]2,[A-Za-z]*$')


def maildir_messages(folders):
    """Test for a message file in a Maildir: a regular file inside cur or new whose grandparent holds both. When an export
    kept cur or new alone, the file name must have the Maildir form with a size or flags field. Files in tmp are still being
    delivered and are not counted."""
    def test(rel):
        parent, _, name = rel.rpartition('/')
        box, _, leaf = parent.rpartition('/')
        if leaf not in ('cur', 'new'):
            return False
        prefix = box + '/' if box else ''
        return ((prefix + 'cur' in folders and prefix + 'new' in folders) or
                (MAILDIR_NAME.fullmatch(name) is not None and MAILDIR_FIELD.search(name) is not None))
    return test


class Checks:
    """What the full pass found for each file, in the order of the listing: its state and the first file with the same content."""
    def __init__(self, connection, entries, folders_of, on_issue):
        self.states, self.first = [], array('q')           # first: 1-based position of the first file with this content, 0 unknown
        self.mail = {kind: dict(files=0, bytes=0, messages=0, unread=0) for kind in MAIL_KINDS}
        self.mail_unopened = Counter()
        self.repeated = 0
        self.exports = Exports()                            # of chat, tickets, pull requests and customers
        self.code = {}                                      # position: (first position, language, lines) of code a person wrote
        self.lines, self.copyleft = {}, set()               # first position of a bill of materials: its lines; names of licences
        self.read = 0
        self.digests = bytearray()                          # the SHA-256 of every file, 32 bytes each, zeros if it was not read
        self.closed_bytes = 0                               # size of the archives that could not be opened
        groups, seen, packed = {}, set(), defaultdict(list)
        for owner, digest, body in connection.execute('SELECT file_id, sha, body FROM members WHERE sha IS NOT NULL AND instr(body, \'"records":\') > 0'):
            packed[owner].append((digest, body))
        inside = []
        tests = [maildir_messages(folders) for folders in folders_of]
        find = 'SELECT size, result FROM files WHERE id = ?'
        for position, entry in enumerate(entries, 1):
            row = connection.execute(find, (entry.id,)).fetchone()
            require(row is not None and row[0] == entry.size)
            data = json.loads(row[1])
            state, digest = data.get('status', 'ok'), data.get('sha')
            if entry.credential or entry.offline:
                require(not digest and state in ('protected', 'offline'))
            archive = data.get('arch')
            if archive and archive.get('kind') and not archive.get('ok'):
                self.closed_bytes += entry.size
            if not entry.credential:
                self._mail(entry, data, digest, state, tests[entry.root], seen)
            if digest:
                key = bytes.fromhex(digest)
                require(len(key) == 32)
                self.digests += key
                first, size = groups.setdefault(key, (position, entry.size))
                require(size == entry.size)
                self.first.append(first)
                self.read += 1
                if 'records' in data and first not in self.exports.kinds:
                    self.exports.add(first, data['records'], *entry.rel.rpartition('/')[::2])
                if data.get('lines'):
                    self.lines[first] = data['lines']
                if 'copyleft' in data:
                    self.copyleft.add(data['copyleft'])
                if 'code' in data and data['code'][2] and own_code(entry):
                    self.code[position] = first, *data['code'][:2]
            else:
                self.digests += bytes(32)
                self.first.append(0)
                if state not in ('protected', 'offline'):
                    on_issue('File not checked', entry.root, entry.rel)
            if entry.id in packed:
                inside += ((digest, entry.name, body) for digest, body in packed.pop(entry.id))
            self.states.append(state)
        self.unique = len(groups)
        for digest, archive, body in inside:                # exports inside archives, unless the same file also lies outside
            data, first = json.loads(body), groups.setdefault(digest, (-len(groups) - 1, 0))[0]
            if first not in self.exports.kinds:
                place, _, name = data['n'].rpartition('/')
                self.exports.add(first, data['records'], place.rstrip('!') or archive, name)

    def _mail(self, entry, data, digest, state, in_maildir, seen):
        entry.inferred_mbox = bool(data.get('inferred_mbox'))
        ext = 'mbox' if entry.inferred_mbox else raw_extension(entry.name)
        if ext in ('eml', 'mbox'):
            row = self.mail['implicit_mbox' if entry.inferred_mbox else ext]
            row['files'] += 1
            row['bytes'] += entry.size
            box = data.get('mbox') or {}
            messages = [data['mail']] if ext == 'eml' and data.get('mail') else box.get('messages', [])
            count = len(messages) if ext == 'eml' else box.get('count', 0)
            repeats = 0
            for message in messages:
                key = message_key(message)
                if key and key in seen:
                    repeats += 1
                elif key:
                    seen.add(key)
            row['messages'] += count - repeats
            self.repeated += repeats
            if not count or state != 'ok' or not digest:
                row['unread'] += 1
        elif ext in ('pst', 'ost', 'olm', 'emlx', 'msg', 'mbx', 'nsf'):
            self.mail_unopened[ext] += 1
        elif in_maildir(entry.rel):
            # One message per file. A file that could not be read is counted as unread, not as a message.
            entry.message = True
            row = self.mail['maildir']
            row['files'] += 1
            row['bytes'] += entry.size
            row['messages' if state == 'ok' and digest else 'unread'] += 1

    @property
    def messages(self):
        return sum(row['messages'] for row in self.mail.values())

    @property
    def hashed(self):
        return self.read


def check_formats(spec, observed):
    """The table by format of spec.json, counted a second time while it was built, agrees with its totals."""
    total = spec['totals']
    require(len(observed) == len(spec['all_formats']))
    held = [0, 0]
    inside = [0, 0]
    for row in spec['all_formats']:
        files, size, members, expanded, _, _ = observed[row['ext'], row['category']]
        require((files + members, size + expanded, members) == (row['files'], row['bytes'], row['archive_files']))
        held[0] += files
        held[1] += size
        inside[0] += members
        inside[1] += expanded
    require(sum(row[5] for row in observed.values()) == total['hashed_files'])
    require(len(set().union(*(row[4] for row in observed.values()))) == total['unique_contents'])
    require((held[0], held[1]) == (total['held_files'], total['held_bytes']))
    require((held[0] + inside[0], held[1] + inside[1]) == (total['files'], total['bytes']))


UNOPENED = ('Access denied', 'Online only')


class Tree:
    """The folders of one source: their IDs and their direct and total counts. The IDs follow the number of files, not a name."""
    def __init__(self, listing):
        self.listing = listing
        group = lambda: [0, 0] + [0] * len(COLUMNS)
        self.direct = {path: group() for path in listing.folders}
        self.total, self.ids, self.order, self.top_ids = {}, {}, [], {}

    def add(self, entry, column):
        parent = entry.rel.rpartition('/')[0]
        row = self.direct.get(parent)
        require(row is not None)
        row[0] += 1
        row[1] += entry.size
        if column is not None:
            row[2 + column] += 1

    def finish(self):
        folders = self.listing.folders
        total = self.total = {path: list(row) for path, row in self.direct.items()}
        children = defaultdict(list)
        for path in sorted((p for p in folders if p), key=lambda p: (-p.count('/'), p)):
            parent = path.rpartition('/')[0]
            require(parent in folders)
            children[parent].append(path)
            for k, value in enumerate(total[path]):
                total[parent][k] += value
        self.ids[''] = self.top_ids[''] = ROOT
        stack = ['']
        while stack:
            path = stack.pop()
            self.order.append(path)
            below = sorted(children[path], key=lambda p: (-total[p][0], p))
            for number, child in enumerate(below, 1):
                label = self.ids[path] + '/' + str(number).zfill(4) if path else 'Folder ' + str(number).zfill(3)
                self.ids[child] = label if len(label) <= 84 else 'Directory ' + str(len(self.ids)).zfill(8)
                self.top_ids[child] = self.top_ids[path] if path else label
            stack.extend(reversed(below))
        require(len(self.ids) == len(folders))
        # A folder that could not be listed holds an unknown number of files; the folders above it show what was found below them.
        self.below = set()
        for path, state in folders.items():
            if state not in ('Listed', 'Empty'):
                while path:
                    path = path.rpartition('/')[0]
                    self.below.add(path)

    def state(self, path):
        state = self.listing.folders[path]
        return 'Incomplete below' if state == 'Listed' and path in self.below else state

    def closed(self, path):
        return self.listing.folders[path] in UNOPENED

    def rows(self):
        """(ID, depth, state, parent ID, direct counts, total counts) of every folder, parents first; None for an unopened folder."""
        for path in self.order:
            closed = self.closed(path)
            yield (self.ids[path], path.count('/') + 1 if path else 0, self.state(path),
                   self.ids[path.rpartition('/')[0]] if path else None,
                   None if closed else self.direct[path], None if closed else self.total[path])


class Inventory:
    """The totals of the counted files, from one pass over the listing."""
    def __init__(self, sources, roots, checks, scan_year):
        self.sources, self.checks, self.scan_year = sources, checks, scan_year
        entries = self.entries = sources.entries
        self.width = max(6, len(str(len(entries))))
        self.trees = [Tree(listing) for listing in sources.lists]
        group = lambda: [0, 0] + [0] * len(COLUMNS)
        self.categories, self.formats, self.years = defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0]), defaultdict(group)
        self.forms = defaultdict(lambda: [0, 0])            # (format, category)
        self.main = [[0, 0] for _ in COLUMNS]
        self.unregistered, self.unregistered_of = {}, {}
        self.kinds, self.shown = [], []
        names, self.unique_names, self.unique_main = set(), 0, 0
        # Project and job codes in the names of folders, for CAD: {code: [number, files of each main kind]}
        self.codes = [codes_of(root.name, listing.folders) if EDITION == 'cad' else {} for root, listing in zip(roots, sources.lists)]
        self.projects = {}
        for codes in self.codes:
            for path in sorted(codes):
                self.projects.setdefault(codes[path], ['P' + str(len(self.projects) + 1).zfill(4), [0] * len(COLUMNS)])
        # Every counted file is one of these four: a first occurrence, a copy, empty, or not checked.
        self.distinct, self.copies, self.empty, self.unchecked = [0, 0], [0, 0], [0, 0], [0, 0]
        self.period = [[None, None] for _ in self.trees]    # first and last modification of the files of each source
        self.unique_years = defaultdict(lambda: [0, 0])
        for position, entry in enumerate(entries, 1):
            kind = describe(entry)
            self.kinds.append(kind)
            key, category, _ = kind
            column = COLUMN_OF.get(category)
            name = entry.name
            self.shown.append(shown(name, kind))
            same = hash((name.casefold(), entry.size))          # the same name and the same size, wherever the file lies
            if same not in names:
                names.add(same)
                self.unique_names += 1
                self.unique_main += column == 0
            code = self.codes[entry.root].get(entry.rel.rpartition('/')[0]) if column is not None else None
            if code:
                self.projects[code][1][column] += 1
            if key == 'Other' and not entry.credential:
                unknown = raw_extension(name)
                if unknown:
                    self.unregistered_of[position] = self.unregistered.setdefault(unknown, 'Type ' + str(len(self.unregistered) + 1).zfill(4))
            self.trees[entry.root].add(entry, column)
            year = year_of(entry.mtime_ns, scan_year)
            if year != 'Unknown':
                span = self.period[entry.root]
                span[:] = (entry.mtime_ns, entry.mtime_ns) if span[0] is None else (min(span[0], entry.mtime_ns), max(span[1], entry.mtime_ns))
            for row in (self.categories[self.shown[-1]], self.formats[key], self.years[year], self.forms[key, self.shown[-1]]):
                row[0] += 1
                row[1] += entry.size
            if column is not None:
                self.years[year][2 + column] += 1
                self.main[column][0] += 1
                self.main[column][1] += entry.size
            first = checks.first[position - 1]
            part = (self.empty if entry.size == 0 else self.unchecked if not first else self.distinct if first == position else self.copies)
            part[0] += 1
            part[1] += entry.size
            if part is self.distinct:
                self.unique_years[year][0] += 1
                self.unique_years[year][1] += entry.size
        self.files, self.bytes = len(entries), sources.bytes
        for tree in self.trees:
            tree.finish()
        self._agree()

    def _agree(self):
        """Every list and every block adds up to the counted total."""
        whole = (self.files, self.bytes)
        for table in (self.categories, self.formats, self.years, self.forms):
            require((sum(row[0] for row in table.values()), sum(row[1] for row in table.values())) == whole)
        require((sum(tree.total[''][0] for tree in self.trees), sum(tree.total[''][1] for tree in self.trees)) == whole)
        parts = (self.distinct, self.copies, self.empty, self.unchecked)
        require((sum(row[0] for row in parts), sum(row[1] for row in parts)) == whole)
        for k in range(len(COLUMNS)):
            require(self.main[k][0] == sum(row[0] for name, row in self.categories.items() if MAIN_OF.get(name) == k))
            require(self.main[k][0] == sum(row[2 + k] for row in self.years.values()) == sum(tree.total[''][2 + k] for tree in self.trees))

    @property
    def several(self):
        return len(self.trees) > 1

    @property
    def folders(self):
        return sum(len(tree.ids) for tree in self.trees)

    def file_id(self, position):
        return 'F' + str(position).zfill(self.width)

    def file_rows(self):
        """(entry, kind, year) of every counted file."""
        for entry, kind in zip(self.entries, self.kinds):
            yield entry, kind, year_of(entry.mtime_ns, self.scan_year)

    def project_of(self, entry):
        code = self.codes[entry.root].get(entry.rel.rpartition('/')[0])
        return self.projects[code][0] if code else None

    @property
    def project_counts(self):
        """Codes found, codes with files of the first main kind, codes with files of every main kind."""
        held = [row[1] for row in self.projects.values()]
        return len(held), sum(1 for row in held if row[0]), sum(1 for row in held if all(row))

    def is_unique(self, position):
        """Whether a file counts among the unique ones: it was read, holds something, and no file before it holds the same."""
        return self.checks.first[position - 1] == position and self.entries[position - 1].size > 0

    def status_of(self, position):
        """(status, ID of the first file with the same content if this is a duplicate)."""
        first = self.checks.first[position - 1]
        if not self.entries[position - 1].size:
            return 'Empty', None
        return ('Not read', None) if not first else ('Unique', None) if first == position else ('Duplicate', self.file_id(first))


def add_structures(rows):
    """One structure for all sources: each part is a sum, the levels by their number below the source."""
    out = json.loads(json.dumps(rows[0]))
    for row in rows[1:]:
        for part in ('runs', 'caches', 'versions', 'programs'):
            for key, value in row[part].items():
                out[part][key] += value
        for i, level in enumerate(row['stages']['levels']):
            if i == len(out['stages']['levels']):
                out['stages']['levels'].append(json.loads(json.dumps(level)))
                continue
            into = out['stages']['levels'][i]
            into['folders'] += level['folders']
            for key in ('stages', 'spread'):
                into[key] = [a + b for a, b in zip(into[key], level[key])]
    return out
