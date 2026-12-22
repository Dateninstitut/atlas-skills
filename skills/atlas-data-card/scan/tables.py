"""The tables of a result, made once and written three times: to spec.json, Inventory.xlsx and Data Card.pdf.

    File inventory    Crawl, Full dataset, Totals, Key figures, Contents, By category, the formats of the main kind, Top-level folders,
                      Not read or not counted, and where there are any: Programming languages, Commits by year, CAD programs, Game engines
    Projects          (CAD) every project by ID
    Repositories      every Git repository by the ID of its folder, without clones
    Folders           every folder by ID, subfolders included
    All Files         every counted file by ID, in one row
    By Year           files by last-modified year

A table is {"columns": […], "rows": [[…], …]}. The long lists are written row by row, so an archive of millions of files does not
have to fit into memory a second time. Only IDs and counts are written, never a name."""
import json
import time

from categories import FORMAT_CATEGORIES, FORMAT_TITLE, in_order
import contents
from edition import BRAND, EDITION, VERSION
from records import COLUMNS, SEALED_MAIL, require

IN_ROOT = '(files in root folder)'
UNKNOWN = 'Unknown'
TOTALS = {
    'general': (['Documents (text, spreadsheet, presentation, PDF)'], 'Unique documents by name and size'),
    'cad': (['3D model files (part, assembly, neutral, mesh)', 'Drawings (CAD drawing, DWG and DXF)'], 'Unique 3D model files by name and size'),
    'lab': (['Data files (instrument, imaging, sequence, table, molecule)'], 'Unique data files by name and size'),
    'gaming': (['Game files (project, replay, 3D model, texture, sound bank)'], 'Unique game files by name and size')}[EDITION]
UNREAD = {'protected': 'Key and password files', 'offline': 'Files stored online only', 'changed': 'Files changed during the scan', 'timeout': 'Files over the time limit'}
OMITTED = {'name': 'Folders named like a key store', 'denied': 'Folders without access', 'offline': 'Folders stored online only', 'partial': 'Folders listed only in part',
           'metadata': 'Entries without size or date'}


def gigabytes(size):
    """Exact to the byte: 1 GB is 1,000,000,000 bytes."""
    return None if size is None else round(size / 10 ** 9, 9)


class Unit:
    """One unit of size for a whole report, chosen from its total, with one decimal."""
    def __init__(self, total):
        self.name, self.divisor = next((name, divisor) for name, divisor, least in (('GB', 1e9, 1e10), ('MB', 1e6, 1e7), ('KB', 1e3, 1e6), ('bytes', 1, 0)) if total >= least)

    def __call__(self, size):
        return f'{size:,}' if self.divisor == 1 else '<0.1' if size and size / self.divisor < .05 else f'{size / self.divisor:,.1f}'


def readable(size):
    unit = Unit(size)
    return f'{unit(size)} {unit.name}'


def day(seconds):
    return time.strftime('%Y-%m-%d', time.gmtime(seconds))


def moment(nanoseconds):
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(nanoseconds // 10 ** 9))


def table(columns, rows):
    return {'columns': columns, 'rows': rows}


# --------------------------------------------------------------------------- the first page
def key_figures(inventory, found, history, facts, structure, spec):
    """What the scan counted inside the files. Every industry has fixed lines; 0 means that none was found."""
    exports, drawings = inventory.checks.exports, spec.get('drawings') or {}
    reviewed, with_ticket, with_chat = exports.linked()

    def dated(kind, name):
        first, last = exports.spans.get(kind, (None, None))
        return {f'First {name}': first, f'Last {name}': last}
    period = history.period(inventory.scan_year)
    lines = {}
    if EDITION == 'cad':
        parts = found.rows[contents.ROW['parts']][2]
        lines.update({'3D parts': parts, '3D parts with a drawing of the same name': found.drawn, '3D parts in several revisions': found.revised,
                      'Drawing sheets': drawings.get('sheets', 0), 'Drawings in several revisions': (drawings.get('revisions') or {}).get('drawings', 0),
                      'Lines in bills of materials': sum(inventory.checks.lines.values())})
    elif EDITION == 'lab':
        lines['Instrument runs'] = structure['runs']['folders']
    elif EDITION == 'gaming':
        lines['Game projects'] = sum(found.engines.values())
    lines.update({
        'Git repositories': history.repositories, 'Git repositories without readable history': history.unread, 'Commits': len(history.commits),
        'First commit': period and day(period[0]), 'Last commit': period and day(period[1]), 'People with commits': history.people,
        'Files of source code': sum(row[0] for row in found.languages.values()), 'Lines of source code': sum(row[1] for row in found.languages.values()), 'Test files': found.tests,
        'Copyleft licence files': ', '.join(sorted(inventory.checks.copyleft)) or 'None',
        'Pull requests': exports.number('pulls'), **dated('pulls', 'pull request'), 'Pull requests with a review': reviewed, 'Pull requests with a ticket': with_ticket,
        'Pull requests with a chat message': with_chat, 'Tickets': exports.number('tickets'), **dated('tickets', 'ticket'), 'Chat messages': exports.number('chat'),
        'Chat channels': exports.channels, **dated('chat', 'chat message'),
        'Customer records': exports.number('customers'), 'Email messages': facts['messages'], 'Files inside archives': facts['members'],
        'Files inside archives with new content': facts['new_members']})
    return lines


def gaps(inventory, archives, system_disk):
    """[what, whether it is in the totals, folders, files, bytes] of everything that was not read or not counted. None: not known."""
    checks, lists, stats = inventory.checks, inventory.sources.lists, inventory.sources.stats
    unread = {}
    if inventory.unchecked[0]:
        for state, first, entry in zip(checks.states, checks.first, inventory.entries):
            if not first and entry.size:
                row = unread.setdefault(UNREAD.get(state, 'Files that could not be read'), [0, 0])
                row[0] += 1
                row[1] += entry.size
    rows = [[label, True, 0, *row] for label, row in sorted(unread.items(), key=lambda item: -item[1][0])]
    sealed = facts_of_mail(inventory)
    if sealed[0]:
        rows.append(['Outlook and Notes files, messages not counted', True, 0, *sealed])
    closed = archives['partly_readable'] + sum(archives['not_opened'].values())
    if closed:
        rows.append(['Archives not opened or read in part', True, 0, closed, checks.closed_bytes])
    if system_disk:
        rows.append(['System folders of the start disk', False, None, None, None])

    def total(found, key):
        return None if any(row[key] is None for row in found) else sum(row[key] for row in found)
    for reason, label in OMITTED.items():
        found = [listing.omissions[reason] for listing in lists if reason in listing.omissions]
        if found:
            rows.append([label, False, *(total(found, key) for key in ('folders', 'files', 'bytes'))])
    if stats['hidden_entries']:
        rows.append(['Hidden files', False, 0, *(total([listing.hidden for listing in lists], key) for key in ('files', 'bytes'))])
    if stats['symlinks'] + stats['special_files']:
        rows.append(['Links and devices', False, 0, stats['symlinks'] + stats['special_files'], 0])
    if any(listing.system for listing in lists):
        rows.append(['Recycle bins and snapshots', False, sum(listing.system for listing in lists), None, None])
    return rows


def facts_of_mail(inventory):
    """(files, bytes) of the mailboxes that are never opened."""
    rows = [inventory.formats[key] for key in SEALED_MAIL if key in inventory.formats]
    return sum(row[0] for row in rows), sum(row[1] for row in rows)


def first_page(inventory, found, history, facts, structure, spec, storage, created, system_disk):
    """The sheet "File inventory": {title: {label: value} or a table}."""
    several = inventory.several
    main_labels, unique_label = TOTALS
    totals = {'Files': inventory.files, 'Folders': inventory.folders, 'Total size (GB)': gigabytes(inventory.bytes),
              **{label: inventory.main[k][0] for k, label in enumerate(main_labels)},
              'Unique files by name and size': inventory.unique_names, unique_label: inventory.unique_main}
    if EDITION == 'cad':
        codes, with_first, with_all = inventory.project_counts
        totals.update({'Project or job codes found in folder paths': codes, '... with 3D model files': with_first, '... with 3D model files and drawings': with_all})
    # The same files by their content, which also finds a duplicate under another name. The four add up to all files.
    totals.update({'Unique files by content': inventory.distinct[0], 'Duplicates': inventory.copies[0], 'Empty files': inventory.empty[0], 'Files not read': inventory.unchecked[0]})
    formats = {}
    for (key, category), (files, size) in inventory.forms.items():
        if category in FORMAT_CATEGORIES and key not in ('No suffix', 'Other'):
            row = formats.setdefault(key, [0, 0])
            row[0] += files
            row[1] += size
    tops = []
    for number, tree in enumerate(inventory.trees, 1):
        source = [f'Source {number}'] if several else []
        direct = tree.direct['']
        tops.append([*source, IN_ROOT, direct[0], gigabytes(direct[1]), *direct[2:]])
        for path in tree.order:
            if path and '/' not in path:
                row = [None] * (2 + len(COLUMNS)) if tree.closed(path) else tree.total[path]
                tops.append([*source, tree.ids[path], row[0], gigabytes(row[1]), *row[2:]])
    months = lambda span: None if span[0] is None else ' to '.join(day(value // 10 ** 9)[:7] for value in span)
    dataset = [[f'Source {number} (files)', tree.total[''][0], gigabytes(tree.total[''][1]), months(inventory.period[number - 1])] for number, tree in enumerate(inventory.trees, 1)]
    if facts['messages']:
        dataset.append(['Email in these files (messages)', facts['messages'], gigabytes(sum(row['bytes'] for row in inventory.checks.mail.values())), None])
    missing = gaps(inventory, spec['methodology']['archives'], system_disk)
    names = [f'Source {number}' for number in range(1, len(inventory.trees) + 1)]
    held = found.held_by_projects() if inventory.projects else None
    page = {
        'Crawl': {'Storage system': '; '.join(f'{name}: {kind}' for name, kind in zip(names, storage)) if several else storage[0], 'Root path or alias': ', '.join(names),
                  'Crawl tool': f'{BRAND["product"]} scanner {VERSION}', 'Crawl date': created.strftime('%Y-%m-%d'),
                  'Left out': 'Listed under Not read or not counted' if any(not row[1] for row in missing) else 'Nothing'},
        'Full dataset': table(['Source and unit', 'Files or records', 'Size (GB)', 'Period'], dataset),
        'Totals': totals,
        'Key figures': key_figures(inventory, found, history, facts, structure, spec),
        'Contents': table(['Content', 'Files', 'Size (GB)', 'Unique files', 'Unique size (GB)', *(['Projects'] if held else []), 'Formats'],
                          [[label, row[0], gigabytes(row[1]), row[2], gigabytes(row[3]), *([held[k]] if held else []), ', '.join(found.formats_of(k)) or None]
                           for k, (label, row) in enumerate(zip(contents.LABELS, found.rows))]),
        'By category': table(['Category', 'Files', 'Size (GB)'],
                             [[name, files, gigabytes(size)] for name, (files, size) in ((name, inventory.categories.get(name, (0, 0))) for name in in_order(inventory.categories))]),
        FORMAT_TITLE: table(['Extension', 'Files', 'Size (GB)'],
                            [[key, files, gigabytes(size)] for key, (files, size) in sorted(formats.items(), key=lambda item: (-item[1][0], item[0]))]),
        'Top-level folders': table([*(['Source'] if several else []), 'Folder', 'Files', 'Size (GB)', *COLUMNS], tops),
        'Not read or not counted': table(['Item', 'Counted', 'Folders', 'Files', 'Size (GB)'],
                                         [[label, 'Yes' if counted else 'No', folders, files, gigabytes(size)] for label, counted, folders, files, size in missing])}
    if found.languages:
        page['Programming languages'] = table(['Language', 'Files', 'Lines'], [[name, *row] for name, row in sorted(found.languages.items(), key=lambda item: (-item[1][1], item[0]))])
    if history.commits:
        page['Commits by year'] = table(['Year', 'Commits', 'People'], history.years(inventory.scan_year))
    for title, heading, counts in (('CAD programs', 'Program', found.programs), ('Game engines', 'Engine', found.engines)):
        if counts:
            page[title] = table([heading, 'Unique files' if title == 'CAD programs' else 'Projects'], [[name, number] for name, number in sorted(counts.items(), key=lambda item: (-item[1], item[0]))])
    return page


# --------------------------------------------------------------------------- the lists
def _files(inventory, found, when):
    several, coded = inventory.several, EDITION == 'cad'
    for position, (entry, kind, year) in enumerate(inventory.file_rows(), 1):
        tree, key = inventory.trees[entry.root], kind[0]
        parent = entry.rel.rpartition('/')[0]
        folder = tree.ids[parent] if parent else IN_ROOT
        row = [inventory.file_id(position), tree.top_ids[parent] if parent else IN_ROOT, folder,
               None if 'suffix' in key else key.lower() if key != 'Other' else inventory.unregistered_of.get(position), inventory.shown[position - 1],
               contents.LABELS[found.of[position - 1]], entry.size, None if year == UNKNOWN else when(entry.mtime_ns), *inventory.status_of(position)]
        if coded:
            row.append(inventory.project_of(entry))
        yield [f'Source {entry.root + 1}', *row] if several else row


def _folders(inventory):
    for number, tree in enumerate(inventory.trees, 1):
        for name, depth, _, _, _, total in tree.rows():
            total = total or [None] * (2 + len(COLUMNS))
            row = [name, depth, total[0], gigabytes(total[1]), *total[2:]]
            yield [f'Source {number}', *row] if inventory.several else row


def lists(inventory, found, when=moment):
    """(name, columns, rows, number of rows) of every list. when: how a time is written."""
    head = ['Source'] if inventory.several else []
    years = [[None if year == UNKNOWN else year, row[0], gigabytes(row[1]), *row[2:], inventory.unique_years[year][0], gigabytes(inventory.unique_years[year][1])]
             for year, row in sorted(inventory.years.items(), key=lambda item: (item[0] == UNKNOWN, item[0]))]
    out = []
    if found.projects:
        out.append(('Projects', ['Project ID', 'Unique files', 'Unique size (GB)', *contents.LABELS], ([code, row[0], gigabytes(row[1]), *row[2:]] for code, row in sorted(found.projects.items())),
                    len(found.projects)))
    if found.repositories:
        out.append(('Repositories', [*head, 'Folder ID', 'Commits', 'First commit', 'Last commit', 'People', 'Files of source code', 'Lines of source code', 'Main language'],
                    ([*([f'Source {source + 1}'] if head else []), inventory.trees[source].ids[folder], commits, start and day(start), end and day(end), *rest]
                     for source, folder, commits, start, end, *rest in found.repositories), len(found.repositories)))
    return [*out, ('Folders', [*head, 'Folder ID (incl. subfolders)', 'Depth', 'Files', 'Size (GB)', *COLUMNS], _folders(inventory), inventory.folders),
            ('All Files', [*head, 'File ID', 'Top-level folder', 'Folder ID', 'Ext', 'Category', 'Content', 'Size (bytes)', 'Modified (UTC)', 'Status', 'Duplicate of',
                           *(['Project ID'] if EDITION == 'cad' else [])], _files(inventory, found, when), inventory.files),
            ('By Year', ['Last-modified year', 'Files', 'Size (GB)', *COLUMNS, 'Unique files', 'Unique size (GB)'], iter(years), len(years))]


encode = json.JSONEncoder(ensure_ascii=False, allow_nan=False).encode


def add_inventory(path, page, inventory, found, on_rows=None):
    """Append the inventory to spec.json as its last part. The file is complete JSON before and after."""
    def compact(value):
        """A value or a row on one line; a size without an exponent."""
        if isinstance(value, list):
            return '[' + ','.join(map(compact, value)) + ']'
        if isinstance(value, float):
            text = f'{value:.9f}'.rstrip('0')
            return text + '0' if text.endswith('.') else text
        return encode(value)

    def put(value, indent):
        """Every line of a table on a line of its own."""
        if 'columns' not in value:
            return '{' + ','.join(f'\n{indent}  {compact(key)}: {compact(item)}' for key, item in value.items()) + f'\n{indent}}}'
        rows = ','.join(f'\n{indent}    {compact(row)}' for row in value['rows'])
        return f'{{\n{indent}  "columns": {compact(value["columns"])},\n{indent}  "rows": [{rows}{chr(10) + indent + "  " if rows else ""}]\n{indent}}}'
    with open(path, 'r+', encoding='utf-8', newline='\n') as stream:
        end = stream.seek(0, 2)
        stream.seek(end - 3)
        require(stream.read() == '\n}\n')
        stream.seek(end - 3)
        stream.truncate()
        stream.write(',\n  "inventory": {\n    "schema": "atlas.inventory/1",\n    "File inventory": {' +
                     ','.join(f'\n      {compact(title)}: {put(value, " " * 6)}' for title, value in page.items()) + '\n    }')
        for name, columns, rows, expected in lists(inventory, found):
            stream.write(f',\n    {compact(name)}: {{\n      "columns": {compact(columns)},\n      "rows": [')
            written = 0
            for row in rows:
                stream.write((',\n        ' if written else '\n        ') + compact(row))
                written += 1
                if on_rows and written % 5000 == 0:
                    on_rows(5000)
            require(written == expected)
            stream.write('\n      ]\n    }' if written else ']\n    }')
        stream.write('\n  }\n}\n')
