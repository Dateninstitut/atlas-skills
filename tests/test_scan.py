"""The scan on two made-up drives and a small company, for all four industries. Uses generated files only and no network.

    python tests/test_scan.py"""
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent / 'skills' / 'atlas-data-card'
SCAN = SKILL / 'scan'
sys.path[:0] = [str(HERE)]
import samples

EDITIONS = {'general': 'general', 'cad': 'cad', 'bio': 'lab', 'gaming': 'gaming'}
MAIN = {'general': {'Documents': 12}, 'cad': {'3D files': 9, 'Drawings': 1}, 'bio': {'Data files': 3}, 'gaming': {'Game files': 1}}

PAGE = ['Crawl', 'Full dataset', 'Totals', 'Key figures', 'Contents', 'By category', '', 'Top-level folders', 'Not read or not counted', 'Programming languages']
FORMATS = {'general': 'Document formats', 'cad': 'CAD / 3D formats', 'bio': 'Data formats', 'gaming': 'Game formats'}
REST = ['Text document', 'Spreadsheet', 'Presentation', 'PDF', 'Email file', 'Image', 'Video', 'Audio', 'CAD and design', 'Database or data export', 'Code', 'Archive',
        'Lock / temp file', 'Other']
CATEGORIES = {
    'general': REST,
    'cad': ['CAD part', 'CAD assembly', 'Neutral / mesh 3D', '3D model / scene (DCC)', 'CAD drawing', '2D CAD (DWG/DXF)', 'CAD template / library', 'CAM / CNC program',
            'BOM / PDM record', 'PDF', 'Spreadsheet / document', 'Image', 'HDR / EXR / film frames', 'Video', 'Archive', 'Email', 'Lock / temp files (~$)', 'Other'],
    'bio': ['Instrument and signal files', 'Imaging', 'Sequence and alignment', 'Research tables and arrays', 'Molecules and structures', *REST],
    'gaming': ['Game projects and replays', '3D model / scene (DCC)', 'Textures and materials', 'Game audio banks', *REST]}


def command(*words):
    return [sys.executable, '-I', '-B', str(SCAN / 'scanner.py'), *map(str, words)]


def scan(edition, sources, out, work, *more, expect=0, confirm=True):
    words = [word for source in sources for word in ('--source', source)]
    done = subprocess.run(command('--edition', edition, *words, '--output', out, '--work', work, *(['--yes'] if confirm else []), *more), stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding='utf-8', timeout=600)
    if done.returncode != expect:
        raise AssertionError(f'{edition}: exit code {done.returncode}, expected {expect}\n{done.stdout[-3000:]}')
    return done.stdout


def result_of(out):
    folders = [path for path in Path(out).iterdir() if path.name.startswith('Atlas scan ')]
    assert len(folders) == 1, folders
    return folders[0]


def tables(path):
    from openpyxl import load_workbook
    book = load_workbook(path)
    return {sheet.title: [list(row) for row in sheet.iter_rows(values_only=True)] for sheet in book}


def blocks(rows):
    """The blocks of the first tab by title: {title: [row, …]}."""
    found, title = {}, None
    for number, row in enumerate(rows):
        filled = [value for value in row if value is not None]
        if len(filled) == 1 and (number == 0 or not any(value is not None for value in rows[number - 1])):
            title = filled[0]
            found[title] = []
        elif title and filled:
            found[title].append(row)
    return found


def spec_of(folder):
    return json.loads((folder / 'spec.json').read_text(encoding='utf-8'))


def rows_of(table):
    """The rows of a table of the inventory, each as {column: value}."""
    return [dict(zip(table['columns'], row, strict=True)) for row in table['rows']]


def text_of(folder):
    """(pages, text) of Data Card.pdf."""
    from pypdf import PdfReader
    pages = PdfReader(folder / 'Data Card.pdf').pages
    return pages, '\n'.join(page.extract_text() for page in pages)


def without_time(value):
    """The same results of two runs, apart from the moment of the run."""
    if isinstance(value, dict):
        return {key: without_time(item) for key, item in value.items() if key not in ('generated_at', 'asOf')}
    return [without_time(item) for item in value] if isinstance(value, list) else value


class FourIndustries(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.place = Path(tempfile.mkdtemp(prefix='atlas-test-')).resolve()
        cls.drives = samples.make(cls.place / 'data')
        with ThreadPoolExecutor(4) as pool:
            cls.logs = dict(zip(EDITIONS, pool.map(lambda e: scan(e, cls.drives, cls.place / e, cls.place / 'work'), EDITIONS)))
        cls.results = {edition: result_of(cls.place / edition) for edition in EDITIONS}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.place)

    def test_files_of_the_result(self):
        for folder in self.results.values():
            self.assertEqual(sorted(p.name for p in folder.iterdir()), ['Data Card.pdf', 'Inventory.xlsx', 'Private - do not send', 'profile.json', 'spec.json'])
            self.assertEqual((folder / 'Data Card.pdf').read_bytes()[:5], b'%PDF-')
        # Kept only because a folder was left out by its name and may still be included, and only until --forget.
        kept = self.place / 'work' / 'Atlas scan'
        self.assertTrue(all(json.loads((folder / 'scan.json').read_text())['finished'] for folder in kept.iterdir()))
        subprocess.run(command('--forget', '--work', self.place / 'work'), stdout=subprocess.DEVNULL, check=True)
        self.assertEqual(list(kept.iterdir()), [])

    def test_counts_match_the_hand_count(self):
        want = samples.EXPECTED
        for edition, folder in self.results.items():
            page = spec_of(folder)['inventory']['File inventory']
            totals = page['Totals']
            self.assertEqual((totals['Files'], totals['Folders'], totals['Unique files by name and size']), (want['files'], 26, 99))
            self.assertEqual(list(totals.values())[3:3 + len(MAIN[edition])], list(MAIN[edition].values()))
            unique = want['files'] - want['copies'] - want['empty'] - want['protected']
            self.assertEqual([totals[label] for label in ('Unique files by content', 'Duplicates', 'Empty files', 'Files not read')], [unique, want['copies'], want['empty'], want['protected']])
            figures = page['Key figures']
            self.assertEqual([figures[label] for label in ('Email messages', 'Files inside archives', 'Files inside archives with new content', 'Lines of source code', 'Tickets', 'Commits')],
                             [want['messages'], want['members'], 1, 1, 0, 0])
            self.assertEqual(figures.get('Instrument runs'), 2 if edition == 'bio' else None)
            self.assertEqual({row['Content']: (row['Files'], row['Unique files']) for row in rows_of(page['Contents']) if row['Files']}, samples.CONTENTS[EDITIONS[edition]])
            self.assertEqual([row[:4] for row in page['Not read or not counted']['rows']],
                             [['Key and password files', 'Yes', 0, 4], ['Outlook and Notes files, messages not counted', 'Yes', 0, 3], ['Folders named like a key store', 'No', 1, 2],
                              *([['Hidden files', 'No', 0, 2], ['Links and devices', 'No', 0, 1]] if samples.POSIX else []), ['Recycle bins and snapshots', 'No', 1, None]])
            shape = spec_of(folder)['atlas']['details']['structure']
            self.assertEqual(shape['stages']['levels'][0]['stages'], list(samples.STAGES[EDITIONS[edition]].values()))
            self.assertEqual([shape['runs'][key] for key in ('files', 'bytes')] + [shape['caches'][key] for key in ('files', 'bytes')], [3, 22, 1, 13])
            self.assertEqual((shape['programs']['creo'], shape['programs']['nx']), (2, 1))

    def test_every_file_is_there_once_and_every_table_adds_up(self):
        """An independent count: walk and read the drives here and compare with every list of the inventory."""
        def visible(root):
            for base, folders, files in os.walk(root):
                folders[:] = [f for f in folders if f not in ('Keychain', '$RECYCLE.BIN') and not f.startswith('.')]
                for name in files:
                    path = Path(base) / name
                    if not name.startswith('.') and not path.is_symlink():
                        yield path
        paths = [path for drive in self.drives for path in visible(drive)]
        count, size = len(paths), sum(path.stat().st_size for path in paths)
        digests = {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
        years = Counter(None if path.stat().st_mtime < 86400 else time.gmtime(path.stat().st_mtime).tm_year for path in paths)
        for edition, folder in self.results.items():
            data = spec_of(folder)['inventory']
            page, files, folders = data['File inventory'], rows_of(data['All Files']), rows_of(data['Folders'])
            self.assertEqual((len(files), sum(row['Size (bytes)'] for row in files)), (count, size))
            self.assertEqual(len({row['File ID'] for row in files}), count)
            with open(folder / 'Private - do not send' / 'File names.csv', encoding='utf-8-sig', newline='') as stream:
                names = list(csv.DictReader(stream))
            self.assertEqual([row['File ID'] for row in names], [row['File ID'] for row in files])
            self.assertEqual({row['File'] for row in names} - digests.keys(), {'(protected name)'})
            # The status of every file, from the bytes of the file itself.
            first = {}
            for row, name in zip(files, names):
                if name['File'] == '(protected name)':
                    want = 'Not read', None
                else:
                    digest = digests[name['File']]
                    self.assertEqual(name['SHA-256'], digest)
                    want = ('Empty', None) if not row['Size (bytes)'] else ('Duplicate', first[digest]) if digest in first else ('Unique', None)
                    first.setdefault(digest, row['File ID'])
                self.assertEqual((row['Status'], row['Duplicate of']), want)
            status = Counter(row['Status'] for row in files)
            self.assertEqual([status[key] for key in ('Unique', 'Duplicate', 'Empty', 'Not read')],
                             [page['Totals'][label] for label in ('Unique files by content', 'Duplicates', 'Empty files', 'Files not read')])
            # Every table is the sum of the same rows.
            for name in ('Contents', 'By category', 'Top-level folders'):
                self.assertEqual((sum(row['Files'] for row in rows_of(page[name])), round(sum(row['Size (GB)'] for row in rows_of(page[name])) * 1e9)), (count, size), name)
            for table, column in (('Contents', 'Content'), ('By category', 'Category')):
                rows = rows_of(page[table])
                self.assertEqual(len({row[column] for row in rows}), len(rows))
                self.assertEqual({row[column]: row['Files'] for row in rows if row['Files']}, dict(Counter(row[column] for row in files)))
            unique = Counter(row['Content'] for row in files if row['Status'] == 'Unique')
            self.assertEqual({row['Content']: row['Unique files'] for row in rows_of(page['Contents']) if row['Unique files']}, dict(unique))
            top = [row for row in folders if row['Depth'] == 0]
            self.assertEqual((sum(row['Files'] for row in top), round(sum(row['Size (GB)'] for row in top) * 1e9), len(folders)), (count, size, 26))
            by_year = rows_of(data['By Year'])
            self.assertEqual({row['Last-modified year']: row['Files'] for row in by_year}, dict(years))
            self.assertEqual(sum(row['Unique files'] for row in by_year), page['Totals']['Unique files by content'])

    def test_inventory_in_the_json(self):
        """The main output: the inventory form with its lists, inside spec.json. Inventory.xlsx holds the same tables."""
        for edition, folder in self.results.items():
            spec = spec_of(folder)
            self.assertEqual(list(spec)[-2:], ['atlas', 'inventory'])
            data, kinds = spec['inventory'], list(MAIN[edition])
            page = data['File inventory']
            self.assertEqual(list(data), ['schema', 'File inventory', *(['Projects'] if edition == 'cad' else []), 'Folders', 'All Files', 'By Year'])
            self.assertEqual(list(page), [name or FORMATS[edition] for name in PAGE] + (['CAD programs'] if edition == 'cad' else []))
            self.assertEqual([row[:2] for row in page['Full dataset']['rows']], [['Source 1 (files)', 96], ['Source 2 (files)', 4], ['Email in these files (messages)', 78]])
            self.assertRegex(page['Full dataset']['rows'][0][3], r'^2000-01 to 20\d\d-\d\d$')
            names = [row[0] for row in page['By category']['rows']]
            self.assertEqual(names[:len(CATEGORIES[edition]) - 1] + names[-1:], CATEGORIES[edition])
            self.assertEqual(data['All Files']['columns'], ['Source', 'File ID', 'Top-level folder', 'Folder ID', 'Ext', 'Category', 'Content', 'Size (bytes)', 'Modified (UTC)', 'Status', 'Duplicate of'] +
                             (['Project ID'] if edition == 'cad' else []))
            self.assertEqual(data['Folders']['columns'], ['Source', 'Folder ID (incl. subfolders)', 'Depth', 'Files', 'Size (GB)', *kinds])
            self.assertEqual(data['By Year']['columns'], ['Last-modified year', 'Files', 'Size (GB)', *kinds, 'Unique files', 'Unique size (GB)'])
            if edition == 'cad':
                self.assertEqual(Counter(row['Project ID'] for row in rows_of(data['All Files'])), {None: 91, 'P0001': 4, 'P0002': 5})
                self.assertEqual([row['Unique files'] for row in rows_of(data['Projects'])], [4, 5])
                self.assertIn('P0002,4712', (folder / 'Private - do not send' / 'Project codes.csv').read_text(encoding='utf-8-sig'))
            # Plain numbers and ISO times for every reader.
            text = (folder / 'spec.json').read_text(encoding='utf-8').partition('\n  "inventory": {')[2]
            self.assertNotRegex(text, r'\d[eE][-+]?\d')
            for row in rows_of(data['All Files']):
                self.assertRegex(row['Modified (UTC)'] or '2000-01-01T00:00:00Z', r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
            # The workbook says the same.
            sheets = tables(folder / 'Inventory.xlsx')
            self.assertEqual(list(sheets), list(data)[1:])
            for name in list(data)[2:]:
                rows = [[value.strftime('%Y-%m-%dT%H:%M:%SZ') if hasattr(value, 'strftime') else None if value == 'Unknown' else value for value in row] for row in sheets[name]]
                self.assertEqual(rows, [data[name]['columns'], *data[name]['rows']], name)
            first = blocks(sheets['File inventory'])
            self.assertEqual(list(first), list(page))
            for title, value in page.items():
                want = [value['columns'], *value['rows']] if 'columns' in value else [[label, item] for label, item in value.items() if item is not None]
                self.assertEqual([row[:len(line)] for row, line in zip(first[title], want, strict=True)], want, title)

    def test_report_to_read(self):
        """Data Card.pdf: one typeface in three sizes, each section and each line once, and the numbers of the inventory."""
        for edition, folder in self.results.items():
            pages, text = text_of(folder)
            self.assertLessEqual(len(pages), 3)
            fonts = {font['/BaseFont'].split('+')[1] for page in pages for font in page['/Resources']['/Font'].values() if '+' in font['/BaseFont']}
            self.assertEqual(fonts, {'Inter-Regular', 'Inter-Medium'})
            sizes = set()
            for page in pages:
                page.extract_text(visitor_text=lambda part, _, __, ___, size: sizes.add(round(size, 1)) if part.strip() else None)
            self.assertEqual(sizes, {9, 15, 28})
            self.assertEqual(re.findall(r'^(\d+)  ([A-Z].+)$', text, re.M), [(str(k), title) for k, title in enumerate((
                'Files', 'Key figures', 'Unique files by content', 'Unique files by year', 'All files by source', 'Not read or not counted', 'Definitions'), 1)])
            words, page = ' '.join(text.split()), spec_of(folder)['inventory']['File inventory']
            for label, name in (('Unique files', 'Unique files by content'), ('Duplicates', 'Duplicates'), ('Empty files', 'Empty files'), ('Files not read', 'Files not read'), ('All files', 'Files')):
                self.assertEqual(len(re.findall(rf' {label} {page["Totals"][name]} [\d,]+ ', words)), 1, label)
            for row in rows_of(page['Contents']):       # the formats, the projects of CAD, the files and their size, here in bytes
                shown = (row['Formats'] or '').upper().split(', ')
                numbers = (f'{row["Projects"]} ' if 'Projects' in row else '') + f'{row["Unique files"]} {round(row["Unique size (GB)"] * 1e9):,} '
                self.assertEqual(len(re.findall(rf' {re.escape(row["Content"])} (?:{re.escape(shown[0])}\S* (?:[^\d]\S* |\d more )*)?{re.escape(numbers)}', words, re.I)), 1, row['Content'])
            for line in ('Period Jan 2000 to ', 'Complete Yes ', 'Folders 26 ', 'Email messages 78 ', 'Files inside archives 2 (1 with new content) ', 'Source 1 Folder on this computer Jan 2000 to '):
                self.assertEqual(words.count(line), 1, line)
            self.assertNotIn('1 GB is', words)          # this small report counts in bytes

    def test_nothing_private_in_what_is_shared(self):
        from zipfile import ZipFile
        secrets = [b'private-name', b'drive a', b'anfrage', b'angebot', b'bracket', b'playtest notes', b'unlistedtype', b'patient_full_name', b'test person',
                   b'example.invalid', b'keychain', str(self.place).lower().encode(), Path.home().name.lower().encode()]
        for folder in self.results.values():
            shared = {name: (folder / name).read_bytes() for name in ('spec.json', 'profile.json')}
            with ZipFile(folder / 'Inventory.xlsx') as book:
                shared.update({name: book.read(name) for name in book.namelist()})
            shared['pdf'] = text_of(folder)[1].encode()
            for name, data in shared.items():
                for secret in secrets:
                    self.assertNotIn(secret, data.lower(), name)
        for edition, log in self.logs.items():
            self.assertNotIn('Private-name', log, edition)

    def test_block_for_atlas(self):
        for edition, folder in self.results.items():
            block = json.loads((folder / 'spec.json').read_text(encoding='utf-8'))['atlas']
            duplicates = json.loads((folder / 'profile.json').read_text(encoding='utf-8'))['metrics']['duplicate_files']
            self.assertEqual((duplicates['value'], duplicates['denominator']), (block['copies'], 94))      # 100 less 4 protected and 2 empty
            self.assertEqual((block['schema'], block['edition']), ('atlas.scan/1', EDITIONS[edition]))
            self.assertEqual(sum(row['files'] for row in block['rows']), samples.EXPECTED['files'])
            self.assertEqual(block['copies'], samples.EXPECTED['copies'])
            details = block['details']
            self.assertEqual(details['archives'], dict(opened=1, files=2, added=1))
            self.assertEqual(details.get('mail'), None if edition == 'bio' else dict(messages=78, repeated=1, files=3, bytes=48))
            self.assertEqual(details['gaps'], dict(skipped=1, skippedFiles=2))
            self.assertEqual((details['personal']['checked'], details['personal']['matched']), (4, 2))


@unittest.skipUnless(shutil.which('git'), 'needs git to make a repository')
class SmallCompany(unittest.TestCase):
    """Code with its history, exports of other systems, engineering projects and a game: what a scan can say about each."""
    @classmethod
    def setUpClass(cls):
        cls.place = Path(tempfile.mkdtemp(prefix='atlas-test-')).resolve()
        cls.firm = samples.make_company(cls.place)
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda e: scan(e, [cls.firm], cls.place / e, cls.place / 'work'), EDITIONS))
        cls.results = {edition: spec_of(result_of(cls.place / edition))['inventory'] for edition in EDITIONS}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.place, onexc=lambda remove, path, _: (os.chmod(path, 0o700), remove(path)))     # Git writes read-only files

    def test_each_file_has_its_content(self):
        for edition, data in self.results.items():
            page = data['File inventory']
            self.assertEqual((page['Totals']['Files'], page['Totals']['Duplicates']), (samples.COMPANY['files'], samples.COMPANY['duplicates']))
            rows = {row['Content']: (row['Files'], row['Unique files']) for row in rows_of(page['Contents'])}
            for name, want in samples.COMPANY_CONTENTS[EDITIONS[edition]].items():
                self.assertEqual(rows[name], want, (edition, name))
            self.assertEqual((sum(row[0] for row in rows.values()), sum(row[1] for row in rows.values())), (samples.COMPANY['files'], samples.COMPANY['files'] - samples.COMPANY['duplicates']))

    def test_code_and_its_history(self):
        page = self.results['general']['File inventory']
        figures = page['Key figures']
        self.assertEqual([figures[key] for key in ('Files of source code', 'Lines of source code', 'Test files', 'Copyleft licence files')], [4, 10, 2, 'LGPL'])
        self.assertEqual(page['Programming languages']['rows'], [['Python', 3, 6], ['TypeScript', 1, 4]])
        self.assertEqual([figures[key] for key in ('Git repositories', 'Git repositories without readable history', 'Commits', 'First commit', 'Last commit', 'People with commits')],
                         [1, 0, 3, '2021-03-04', '2022-07-08', 2])
        self.assertEqual(page['Commits by year']['rows'], [[2021, 1, 1], [2022, 2, 2]])
        # The clone is no second repository.
        row, = rows_of(self.results['general']['Repositories'])
        self.assertEqual(row.pop('Folder ID'), next(line['Folder ID'] for line in rows_of(self.results['general']['All Files']) if line['Ext'] == 'ts'))
        self.assertEqual(row, {'Commits': 3, 'First commit': '2021-03-04', 'Last commit': '2022-07-08', 'People': 2, 'Files of source code': 4, 'Lines of source code': 10, 'Main language': 'Python'})
        log = subprocess.run(['git', 'rev-list', '--all', '--count'], cwd=self.firm / 'Code' / 'app', stdout=subprocess.PIPE, encoding='utf-8', check=True)
        self.assertEqual(int(log.stdout), figures['Commits'])

    def test_records_of_two_exports_count_once(self):
        figures = self.results['general']['File inventory']['Key figures']
        self.assertEqual([figures[key] for key in ('Chat messages', 'Chat channels', 'Tickets', 'Pull requests', 'Customer records')], [6, 3, 6, 3, 2])
        self.assertEqual([figures[f'Pull requests with a {word}'] for word in ('review', 'ticket', 'chat message')], [2, 2, 1])
        self.assertEqual([figures[f'{word} {name}'] for name in ('pull request', 'ticket', 'chat message') for word in ('First', 'Last')],
                         ['2024-01-05', '2024-02-06', '2023-12-01', '2023-12-24', '2024-01-02', '2024-01-03'])
        words = ' '.join(text_of(result_of(self.place / 'general'))[1].split())
        for line in ('Pull requests 3 (Jan 2024 to Feb 2024) ', 'Pull requests with review 67%, ticket 67%, chat message 33% ', 'Tickets 6 (Dec 2023) ', 'Chat messages 6 in 3 channels (Jan 2024) ', 'Commits 3 (Mar 2021 to Jul 2022) '):
            self.assertIn(line, words)

    def test_dates_of_exports(self):
        code = "import measures, sys; print([measures.day_of(text) for text in sys.argv[1:]])"
        texts = ['2023-03-01T10:00:00Z', '1.3.2023 10:00', '01/Mar/23 9:12 AM', '01/M\u00e4r/2023', 'Wed Mar 01 2023 09:12:11 GMT+0000 (GMT)', '03/01/2023', '2023-02-30', '0023-03-01', '']
        out = subprocess.run([sys.executable, '-c', code, *texts], cwd=SCAN / 'scripts', stdout=subprocess.PIPE, encoding='utf-8', check=True).stdout
        self.assertEqual(out.strip(), str(['2023-03-01'] * 5 + [None] * 4))

    def test_lists_inside_other_json(self):
        # Bitbucket numbers its pull requests anew in every repository, so its address tells them apart. GraphQL wraps a list twice.
        code = "import measures, json, sys; print([len(measures._records('pulls', value)['names']) // 8 for value in json.loads(sys.argv[1])])"
        there = lambda repository, number: dict(id=number, links=dict(html=dict(href=f'https://bitbucket.org/w/{repository}/pull-requests/{number}')))
        values = [dict(values=[there('a', 1), there('a', 2)]), dict(data=dict(repository=dict(pullRequests=dict(nodes=[dict(url='x')]))))]
        out = subprocess.run([sys.executable, '-c', code, json.dumps(values)], cwd=SCAN / 'scripts', stdout=subprocess.PIPE, encoding='utf-8', check=True).stdout
        self.assertEqual(out.strip(), '[2, 1]')

    def test_parts_drawings_and_projects(self):
        data = self.results['cad']
        page = data['File inventory']
        figures = page['Key figures']
        self.assertEqual([figures[key] for key in ('3D parts', '3D parts with a drawing of the same name', '3D parts in several revisions', 'Lines in bills of materials')], [3, 1, 1, 5])
        self.assertEqual(page['CAD programs']['rows'], [['SolidWorks', 8]])
        words = ' '.join(text_of(result_of(self.place / 'cad'))[1].split())
        for line in ('3D parts with a drawing 1 of 3 (33%) ', 'Lines in bills of materials 5 '):
            self.assertIn(line, words)
        first, second = rows_of(data['Projects'])
        self.assertEqual((first['Unique files'], second['Unique files'], second['Neutral and other 3D models']), (19, 1, 1))
        self.assertEqual({key: value for key, value in first.items() if value and key not in ('Project ID', 'Unique files', 'Unique size (GB)')},
                         {'3D parts': 3, 'Part drawings': 2, 'Bills of materials': 2, **dict.fromkeys(('3D assemblies', 'Standard and purchased parts', 'Neutral and other 3D models', 'Assembly drawings', 'Electrical and pneumatic drawings', 'Other drawings',
                          'Customer requests and quotes', 'Delivery records', 'Change records', 'Specifications, calculations, tests', 'Reviews and correspondence', 'Production files'), 1)})
        self.assertEqual([row['Projects'] for row in rows_of(page['Contents']) if row['Content'] == 'Neutral and other 3D models'], [2])

    def test_game_engine_and_no_names(self):
        self.assertEqual(self.results['gaming']['File inventory']['Game engines']['rows'], [['Unity', 1]])
        for edition in EDITIONS:
            folder = result_of(self.place / edition)
            shared = (folder / 'spec.json').read_text(encoding='utf-8').lower() + text_of(folder)[1].lower()
            for word in ('welle', 'jira', 'hubspot', 'github.com', 'a-2-fix', 'whatsapp', 'example.invalid', 'mikroskopie', 'channel_join', '4711'):
                self.assertNotIn(word, shared, edition)


class Interruptions(unittest.TestCase):
    """A scan that was stopped or killed gives the same result as one that ran through."""
    def setUp(self):
        self.place = Path(tempfile.mkdtemp(prefix='atlas-test-')).resolve()
        self.addCleanup(shutil.rmtree, self.place, True)
        self.drives = samples.make(self.place / 'data')

    def compare(self, one, two):
        one, two = result_of(one), result_of(two)
        for name in ('spec.json', 'profile.json'):
            self.assertEqual(*(without_time(json.loads((folder / name).read_text(encoding='utf-8'))) for folder in (one, two)), name)
        self.assertEqual(tables(one / 'Inventory.xlsx'), tables(two / 'Inventory.xlsx'))
        for name in ('File names.csv', 'Folder names.csv'):
            self.assertEqual(*((folder / 'Private - do not send' / name).read_bytes() for folder in (one, two)), name)

    def test_stop_and_continue(self):
        work = self.place / 'work'
        scan('general', self.drives, self.place / 'whole', self.place / 'other work')
        self.assertIn('The finished part is saved', scan('general', self.drives, self.place / 'out', work, '--stop-after', 30, expect=3))
        self.assertEqual(list((self.place / 'out').iterdir()), [], 'an interrupted scan leaves nothing where the result goes')
        logs = [scan('general', self.drives, self.place / 'out', work, '--stop-after', 30, expect=3), scan('general', self.drives, self.place / 'out', work)]
        first, second = (int(re.search(r'Continuing: (\d+) of 100 files', log)[1]) for log in logs)
        self.assertTrue(20 <= first < second < 100, (first, second))
        self.compare(self.place / 'whole', self.place / 'out')

    @unittest.skipUnless(samples.POSIX, 'signals')
    def test_killed_and_continued(self):
        """First kill -9 once a part is saved, then the signal of a shutdown in the continued scan, then finish it."""
        many = self.drives[1] / 'many'
        many.mkdir()
        for i in range(400):
            (many / f'{i:03d}.txt').write_text(f'file number {i}')
        for i in range(12):                              # takes a moment to read and no space on the disk
            with open(many / f'zz{i}.dat', 'wb') as stream:
                stream.truncate((200 << 20) + i)
        work, total = self.place / 'work', 100 + 412
        words = [word for drive in self.drives for word in ('--source', drive)]
        for how, code in ((signal.SIGKILL, -9), (signal.SIGTERM, 3)):
            before = self.saved_files(work)
            job = subprocess.Popen(command('--edition', 'cad', *words, '--output', self.place / 'out', '--work', work, '--yes', '--workers', 1), stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, encoding='utf-8', start_new_session=True)
            deadline = time.monotonic() + 60
            if how == signal.SIGKILL:
                while time.monotonic() < deadline and job.poll() is None and not self.saved_files(work):
                    time.sleep(.01)
            else:
                while job.poll() is None and 'Continuing' not in job.stderr.readline():
                    pass
                time.sleep(.2)
            self.assertIsNone(job.poll(), 'the scan ended before it could be stopped')
            job.send_signal(how)
            job.communicate(timeout=60)
            self.assertEqual(job.returncode, code)
            self.assertGreaterEqual(self.saved_files(work), max(before, 100))
            self.assertEqual(self.alive(job.pid), [], 'a reader kept running')
        done = re.search(r'Continuing: (\d+) of (\d+) files are already read', scan('cad', self.drives, self.place / 'out', work))
        self.assertEqual(int(done[2]), total)
        self.assertGreaterEqual(int(done[1]), 100)
        scan('cad', self.drives, self.place / 'whole', self.place / 'other work')
        self.compare(self.place / 'whole', self.place / 'out')

    @staticmethod
    def saved_files(work):
        import sqlite3
        for path in Path(work).glob('Atlas scan/*/spec-cache.private.sqlite'):
            try:
                with sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=1) as db:
                    return db.execute('SELECT COUNT(*) FROM files').fetchone()[0]
            except sqlite3.Error:
                pass
        return 0

    @staticmethod
    def alive(group):
        deadline = time.monotonic() + 10
        while True:
            rows = subprocess.run(['ps', '-A', '-o', 'pgid=,pid=,command='], stdout=subprocess.PIPE, encoding='utf-8').stdout.splitlines()
            left = [row for row in rows if row.split(None, 1)[0] == str(group) and '<defunct>' not in row]
            if not left or time.monotonic() > deadline:
                return left
            time.sleep(.1)

    def test_damaged_saved_part_starts_again(self):
        work = self.place / 'work'
        scan('gaming', self.drives, self.place / 'out', work, '--stop-after', 30, expect=3)
        cache = next(work.glob('Atlas scan/*/spec-cache.private.sqlite'))
        data = bytearray(cache.read_bytes())
        data[200:] = b'\x00damaged' * (len(data) // 8)
        cache.write_bytes(data)
        for side in ('-wal', '-shm'):
            Path(str(cache) + side).unlink(missing_ok=True)
        self.assertIn('The scan starts from the beginning', scan('gaming', self.drives, self.place / 'out', work))
        self.assertEqual(json.loads((result_of(self.place / 'out') / 'spec.json').read_text())['totals']['held_files'], 100)


class StartFile(unittest.TestCase):
    """The start file with a small package of its own, so that nothing is downloaded."""
    def setUp(self):
        self.place = Path(tempfile.mkdtemp(prefix='atlas-scan-start-'))
        self.addCleanup(shutil.rmtree, self.place, True)
        copy, packages = self.place / 'scanner', self.place / 'packages'
        packages.mkdir()
        shutil.copytree(SCAN, copy / 'scan', ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copy2(SKILL / 'start.py', copy)
        wheel = packages / 'sample_package-1.0-py3-none-any.whl'
        info = 'sample_package-1.0.dist-info/'
        with zipfile.ZipFile(wheel, 'w') as archive:
            archive.writestr('sample_package.py', '')
            archive.writestr(info + 'METADATA', 'Metadata-Version: 2.1\nName: sample-package\nVersion: 1.0\n')
            archive.writestr(info + 'WHEEL', 'Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n')
            archive.writestr(info + 'RECORD', f'sample_package.py,,\n{info}METADATA,,\n{info}WHEEL,,\n{info}RECORD,,\n')
        self.lock = copy / 'scan' / 'requirements.lock'
        self.lock.write_text('sample-package==1.0 --hash=sha256:' + hashlib.sha256(wheel.read_bytes()).hexdigest() + '\n')
        start = (copy / 'start.py').read_text(encoding='utf-8')
        self.assertIn("CHECK = 'import numpy,", start)
        (copy / 'start.py').write_text(re.sub(r"(?m)^CHECK = .*$", "CHECK = 'import sample_package'", start), encoding='utf-8')
        # In place of the scan: a program that shows what it was given and waits when it is told to.
        (copy / 'scan' / 'scanner.py').write_text('import sys, time, sample_package\nprint("scan", sys.argv[1:], flush=True)\ntime.sleep(60 if "--wait" in sys.argv else 0)\n'
                                                  'sys.exit(3 if "--interrupted" in sys.argv else 0)\n')
        self.copy, self.packages, self.kept = copy, packages, self.place / 'work' / 'Atlas scan'

    def start(self, *more, wait=True):
        process = subprocess.Popen([sys.executable, '-I', '-B', str(self.copy / 'start.py'), '--packages', str(self.packages), '--source', 'here', '--work',
                                    str(self.place / 'work'), *more], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding='utf-8')
        return (process.communicate(timeout=120)[0], process.returncode) if wait else process

    def environments(self):
        return [path.name for path in self.kept.glob('python-*')]

    def test_environment_is_made_once_kept_while_needed_and_removed(self):
        text, code = self.start('--interrupted')
        self.assertEqual(code, 3, text)
        self.assertIn('Preparing the scanner', text)
        self.assertIn("scan ['--source', 'here', '--work'", text)
        self.assertEqual(len(self.environments()), 1)
        text, code = self.start()                               # the second start uses it, and a finished scan removes it
        self.assertEqual((code, 'Preparing' in text, self.environments()), (0, False, []), text)

    def test_wrong_package_is_refused_and_nothing_stays(self):
        self.lock.write_text(re.sub('sha256:..', 'sha256:00', self.lock.read_text()))
        text, code = self.start()
        self.assertEqual((code, self.environments()), (1, []), text)
        self.assertIn('could not be installed', text)

    @unittest.skipIf(os.name == 'nt', 'Windows has no stop request for one process')
    def test_stop_request_reaches_the_scan(self):
        process = self.start('--wait', wait=False)
        with process.stdout:
            for line in process.stdout:
                if line.startswith('scan'):
                    break
            started = time.monotonic()
            process.terminate()
            self.assertEqual(process.wait(20), 3)
            self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(len(self.environments()), 1)


class Package(unittest.TestCase):
    def test_every_text_names_the_same_version_and_industries(self):
        editions = json.loads((SCAN / 'editions.json').read_text(encoding='utf-8'))
        version, skill = editions['version'], (SKILL / 'SKILL.md').read_text(encoding='utf-8')
        readme, notice = ((path).read_text(encoding='utf-8') for path in (HERE.parent / 'README.md', SKILL / 'NOTICE.txt'))
        self.assertIn(f'  version: "{version}"\n', skill)
        self.assertEqual(set(re.findall(r'atlas-data-card-v([\d.]+\d)', readme)), {version})
        self.assertTrue(notice.startswith(f'Atlas Data Card {version}\n'))
        for text in (skill, readme):
            self.assertIn('`general`, `cad`, `bio` or `gaming`', text)
        # Every option the texts name exists.
        text = subprocess.run([sys.executable, '-I', '-B', str(SKILL / 'start.py'), '--help'], stdout=subprocess.PIPE, encoding='utf-8', timeout=60, check=True).stdout
        for option in set(re.findall(r'(?<![\w-])--[a-z]+', skill + readme.split('## Without an agent')[1])) - {'--require', '--only', '--ignore'}:
            self.assertIn(option, text)


class ProjectCodes(unittest.TestCase):
    def test_names_with_and_without_a_code(self):
        code = """
import json, os, sys
os.environ['SCAN_EDITION'] = 'cad'
sys.path[:0] = [sys.argv[1], sys.argv[1] + '/scripts']
from projects import code_in, codes_of
from categories import shown
print(json.dumps([[code_in(name) for name in json.loads(sys.argv[2])],
                  codes_of('Archive', ['10023 Miller', '10023 Miller/Auftrag 2021-045', '10023 Miller/Auftrag 2021-045/Part 7781', '10023 Miller/Other']),
                  [shown(name, ('xlsx', 'Spreadsheet / document', '')) for name in ('BOM_gear.xlsx', 'St\u00fcckliste 12.xlsx', 'bombay.xlsx')]]))
"""
        names = {'J1042': 'J1042', 'J-1042 gear': 'J1042', 'PRJ_00123': '00123', 'Private-name 4711': '4711', '2021-045 Gear': '2021-045', '4711': '4711', '100234 Miller': '100234',
                 'Projekt 17': '17', 'Auftrag 23-7': '23-7', 'Job_1042b': None, '2021': None, 'Offers 2019': None, '20210415': None, '2021-04-15': None, '15.04.2021': None,
                 '2021-04': None, '01 Offers': None, 'DIN 7984': None, 'ISO4762': None, 'Rev 0012': None, 'IMG_1234': None, 'Drawings': None, 'M12': None}
        done = subprocess.run([sys.executable, '-B', '-c', code, str(SCAN), json.dumps(list(names))], stdout=subprocess.PIPE, encoding='utf-8', timeout=60, check=True)
        found, tree, lists = json.loads(done.stdout)
        self.assertEqual({name: row and row[0] for name, row in zip(names, found)}, names)
        self.assertEqual(tree, {'10023 Miller': '10023', '10023 Miller/Auftrag 2021-045': '2021-045', '10023 Miller/Auftrag 2021-045/Part 7781': '2021-045', '10023 Miller/Other': '10023'})
        self.assertEqual(lists, ['BOM / PDM record', 'BOM / PDM record', 'Spreadsheet / document'])


class Places(unittest.TestCase):
    def setUp(self):
        self.place = Path(tempfile.mkdtemp(prefix='atlas-test-')).resolve()
        self.addCleanup(shutil.rmtree, self.place, True)

    def test_what_cannot_be_scanned_is_said_first(self):
        (self.place / 'file.txt').write_text('x')
        (self.place / 'empty').mkdir()
        for source, text in ((self.place / 'missing', 'cannot be reached'), (self.place / 'file.txt', 'is a file'), (self.place / 'empty', 'No files were found')):
            self.assertIn(text, scan('general', [source], self.place / 'out', self.place / 'work', expect=2))
        done = subprocess.run(command('--edition', 'general', '--source', self.place, '--output', self.place / 'out'), stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding='utf-8', timeout=60)
        self.assertEqual((done.returncode, 'Not started' in done.stdout), (2, True))

    def test_names_in_any_script(self):
        data, out = self.place / 'M\u00fc\u015fteri \u5ba2\u6237', self.place / '\u0141\u00f3d\u017a'
        data.mkdir()
        (data / '\u56fe\u7eb8 \u0130\u015f.step').write_text('part')
        self.assertIn(f'Saved in {out}', scan('cad', [data], out, self.place / 'work'))
        self.assertIn(f'  {data}\n', scan('cad', [data], out, self.place / 'work', expect=2, confirm=False))
        with open(result_of(out) / 'Private - do not send' / 'File names.csv', encoding='utf-8-sig', newline='') as stream:
            self.assertIn('\u56fe\u7eb8 \u0130\u015f.step', stream.read())

    def test_folder_inside_another_counts_once_and_results_are_left_out(self):
        data = self.place / 'data'
        (data / 'inner').mkdir(parents=True)
        (data / 'one.txt').write_text('one')
        (data / 'inner' / 'two.txt').write_text('two')
        for _ in range(2):                               # the second scan does not count the result of the first one
            scan('general', [data / 'inner', data], data / 'results', self.place / 'work')
        for folder in (data / 'results').iterdir():
            self.assertEqual(json.loads((folder / 'spec.json').read_text())['totals']['held_files'], 2)
        self.assertEqual(len(list((data / 'results').iterdir())), 2)

    def test_start_disk_leaves_out_the_system(self):
        code = '''
import os, sys
from pathlib import Path
os.environ['SCAN_EDITION'] = 'general'
sys.path[:0] = [sys.argv[1], sys.argv[1] + '/scripts']
import engine
from walk import Sources
root = Path(sys.argv[2])
for name in ('Windows', 'usr', 'Library', 'Users/A', 'Firm', 'Firm/Windows'):
    (root / name).mkdir(parents=True, exist_ok=True)
    (root / name / 'file.txt').write_text(name)
engine.is_system_disk = lambda path: True
listing = Sources(lambda *a, **k: None, lambda *a: None, tops={0: engine.left_out_at_top(root)})
entries, _ = listing.scan([root])
print(sorted(entry.rel for entry in entries))
'''
        done = subprocess.run([sys.executable, '-B', '-c', code, str(SCAN), str(self.place)], stdout=subprocess.PIPE, encoding='utf-8', timeout=60, check=True)
        out = {'nt': ['Firm/Windows/file.txt', 'Firm/file.txt', 'Library/file.txt', 'Users/A/file.txt', 'usr/file.txt'],
               'darwin': ['Firm/Windows/file.txt', 'Firm/file.txt', 'Users/A/file.txt', 'Windows/file.txt'],
               'linux': ['Firm/Windows/file.txt', 'Firm/file.txt', 'Library/file.txt', 'Users/A/file.txt', 'Windows/file.txt']}
        self.assertEqual(done.stdout.strip(), str(out['nt' if os.name == 'nt' else sys.platform]))

    def test_left_out_folder_is_named_privately_and_can_be_included(self):
        drives = samples.make(self.place / 'data')
        work, kept = self.place / 'work', self.place / 'work' / 'Atlas scan'
        text = scan('general', drives, self.place / 'one', work)
        self.assertIn('Folders left out because of their name: 1\n', text)
        self.assertIn('--include', text)
        self.assertNotIn('Keychain', text)
        private = result_of(self.place / 'one') / 'Private - do not send'
        with open(private / 'Left out.csv', encoding='utf-8-sig', newline='') as stream:
            rows = [row for row in csv.DictReader(stream) if row['Reason'] == 'Left out because of its name']
        self.assertEqual([(row['Files'], Path(row['Folder or file']).name) for row in rows], [('2', 'Keychain')])
        self.assertEqual(len(list(kept.glob('scan-*'))), 1)                     # kept, so that the next scan reads only what is new
        text = scan('general', drives, self.place / 'two', work, '--include', rows[0]['Folder or file'])
        self.assertIn('Continuing: ', text)
        self.assertIn('Files: 102\n', text)
        self.assertEqual(list(kept.iterdir()), [])
        text = scan('general', drives, self.place / 'three', work, '--include', self.place, expect=2)
        self.assertIn('is not a folder inside', text)

    def test_drives_and_interrupted_scans_are_shown_and_forgotten(self):
        work, drives = self.place / 'work', samples.make(self.place / 'data')
        scan('cad', drives, self.place / 'out', work, '--stop-after', '20', expect=3)

        def show(option):
            return subprocess.run([sys.executable, '-I', '-B', str(SKILL / 'start.py'), option, '--work', str(work)], stdout=subprocess.PIPE, encoding='utf-8', timeout=60, check=True).stdout
        text = show('--drives')
        self.assertRegex(text.splitlines()[1], r'^  (/|[A-Z]:\\) +This (Mac|computer) +whole computer +[\d,]+ GB used$')
        self.assertIn('20 of 100 files read', text)
        again = shlex.split(text.splitlines()[-1]) if os.name != 'nt' else None
        if again:
            done = subprocess.run([sys.executable, '-I', '-B', str(SCAN / 'scanner.py'), *again], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding='utf-8', timeout=300)
            self.assertRegex(done.stdout, r'Continuing: \d+ of 100 files')
            self.assertEqual(done.returncode, 0)
        show('--forget')
        self.assertFalse((work / 'Atlas scan').exists())
        self.assertNotIn('Interrupted', show('--drives'))

    @unittest.skipUnless(samples.POSIX and os.getuid(), 'needs a folder this account may not open')
    def test_denied_folder_is_reported(self):
        a, _ = samples.make(self.place / 'data')
        locked = a / 'Locked'
        locked.mkdir()
        (locked / 'x.txt').write_text('x')
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o700)
        self.assertIn('Folders that could not be opened: 1\n', scan('general', [a], self.place / 'out', self.place / 'work'))
        folder = result_of(self.place / 'out')
        spec = spec_of(folder)
        self.assertIn(['Folders without access', 'No', 1, None, None], spec['inventory']['File inventory']['Not read or not counted']['rows'])
        self.assertEqual([(row['Depth'], row['Size (GB)']) for row in rows_of(spec['inventory']['Folders']) if row['Files'] is None], [(1, None)])
        self.assertIn('Complete No, see section', ' '.join(text_of(folder)[1].split()))
        self.assertEqual(spec['atlas']['details']['gaps']['folders'], 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
