"""Two made-up drives and a small company with everything the scanner counts. The expected numbers were counted by hand from this file."""
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

POSIX = os.name == 'posix'


def message(number):
    return f'Message-ID: <sample-{number}@example.invalid>\nSubject: Example {number}\n\nText of the message {number}\n\n'


def make(place):
    """Write 'Drive A' and 'Drive B' below place and return both paths."""
    a, b = Path(place) / 'Drive A', Path(place) / 'Drive B'

    def put(base, path, data=b'sample record'):
        (base / path).parent.mkdir(parents=True, exist_ok=True)
        (base / path).write_bytes(data.encode() if isinstance(data, str) else data)
    # Projects: 9 files. Stage words, numbered Creo saves, an NX part.
    put(a, 'Projects/Private-name 4711/Anfrage/request.pdf', 'request')
    put(a, 'Projects/Private-name 4711/Angebot.docx', 'offer')
    put(a, 'Projects/Private-name 4711/Rechnung 9.pdf', 'invoice')
    put(a, 'Projects/Private-name 4711/Sample sheet.csv', 'id,value\n1,2\n')
    put(a, 'Projects/Private-name 4712/ECO 118.pdf', 'change')
    put(a, 'Projects/Private-name 4712/bracket.prt.1', '#UGC:2 PART 1590 first')
    put(a, 'Projects/Private-name 4712/bracket.prt.2', '#UGC:2 PART 1590 second')
    put(a, 'Projects/Private-name 4712/housing.prt', b'SPLMSSTR' + bytes(40))
    put(a, 'Projects/Private-name 4712/playtest notes.txt', 'notes')
    # Instruments: 5 files. Two runs saved as folders with 3 files and 22 bytes.
    put(a, 'Runs/a.fastq.gz', gzip.compress(b'@r1\nACGT\n+\nIIII\n' * 2000, mtime=0))
    put(a, 'Runs/one.d/AcqData/MSScan.bin', 'scan one')
    put(a, 'Runs/one.d/AcqData/MSPeak.bin', 'peak one')
    put(a, 'Runs/two.raw/_FUNC001.DAT', 'waters')
    put(a, 'Runs/thermo.raw', 'thermo raw')
    # A Unity project: 5 files, one of them (13 bytes) in the cache.
    put(a, 'Game/Assets/car.fbx', 'model')
    put(a, 'Game/Assets/car.fbx.meta', 'guid: 1')
    put(a, 'Game/Assets/main.cs', 'class Main {}')
    put(a, 'Game/ProjectSettings/ProjectVersion.txt', '2022.3')
    put(a, 'Game/Library/artifact.dll', 'cache content')
    # Mail: 50 + 25 + 3 = 78 messages, one of them repeated below; three stores that stay closed. 59 files.
    for i in range(50):
        put(a, f'Mail/{i}.eml', message(i))
    put(a, 'Mail/INBOX', ''.join('From service@example.invalid Sat May  4 12:00:00 2024\n' + message(i) for i in range(50, 75)))
    put(a, 'Mail/Notes', 'From the operations desk\nOrdinary note\n')
    for box, i in (('cur', 0), ('cur', 1), ('new', 2), ('tmp', 3)):
        put(a, f'Mail/Maildir/{box}/170000000{i}.M{i}P1.example,S=60', f'Message-ID: <maildir-{i}@example.invalid>\nSubject: Example\n\nText\n')
    for ext in ('pst', 'ost', 'olm'):
        put(a, 'Mail/store.' + ext, 'sample store ' + ext)
    # Names and first bytes: 7 files. Two are protected by name, one by its first bytes, one more by both.
    put(a, 'Mixed/token-001.png', b'\x89PNG\r\n\x1a\nsample image')
    put(a, 'Mixed/secret_notes.txt', 'sample note')
    put(a, 'Mixed/password', 'sample password file')
    put(a, 'Mixed/scan.asc', '# x y z\n0.10 1.20 2.30\n0.20 1.30 2.40\n0.30 1.40 2.50\n')
    put(a, 'Mixed/signing.asc', '-----BEGIN PGP PUBLIC KEY BLOCK-----\n\nsample\n-----END PGP PUBLIC KEY BLOCK-----\n')
    put(a, 'Mixed/theme.spc', b'SNES-SPC700 Sound File Data v0.30' + bytes(300))
    put(a, 'Mixed/publisher.spc', b'\x30\x82\x01\x0a' + bytes(120))
    # Tables: 4 files. People in two of them, a compressed data file that stays closed.
    put(a, 'Tables/people.csv', 'patient_full_name,email,subject_id\nTest Person A,a@example.invalid,S-001\n')
    put(a, 'Tables/codes.csv', 'subject_id,sample_id,value\nS-001,X-01,4\n')
    put(a, 'Tables/figures.pbix', b'PK\x03\x04' + bytes(60))
    from openpyxl import Workbook
    book = Workbook()
    book.active.append(['Date of Birth', 'Phone', 'batch'])
    book.active.append(['2000-01-01', '000 000', 'B-1'])
    book.save(a / 'Tables' / 'people.xlsx')
    # Copies and the rest: 7 files. "same" three times here and once on Drive B, two empty files, an unknown type.
    for name in ('same.step', 'again/same.step', 'again/more/same-too.stp'):
        put(a, 'Copies/' + name, 'the same part')
    put(a, 'Copies/nothing.txt', '')
    put(a, 'Copies/also nothing.step', '')
    put(a, 'Copies/odd.unlistedtype', 'other')
    with ZipFile(a / 'Copies' / 'old.zip', 'w') as archive:
        archive.writestr('entry.txt', 'inside only')
        archive.writestr('same.step', 'the same part')
    (a / 'Copies' / 'empty folder').mkdir()
    # Never counted: a folder named like a key store, a recycle bin, hidden entries and a link.
    put(a, 'Keychain/first.txt', 'ordinary record one')
    put(a, 'Keychain/second.txt', 'ordinary record two')
    put(a, '$RECYCLE.BIN/S-1-5/deleted.step', 'deleted')
    if POSIX:
        put(a, '.hidden/inside.txt', 'hidden')
        put(a, 'Mixed/.dotfile', 'hidden')
        os.symlink('people.csv', a / 'Tables' / 'link.csv')
    # Drive B: 4 files. One copy of Drive A, one repeated message, two of its own.
    put(b, 'Backup/part.step', 'the same part')
    put(b, 'Backup/forwarded.eml', message(7).replace('Text of', 'Again: text of'))
    put(b, 'loose drawing.dwg', b'AC1032' + bytes(200))
    put(b, 'Backup/loose.txt', 'a text that is only here')
    old = 946728000                                     # 2000-01-01
    os.utime(a / 'Mixed' / 'secret_notes.txt', (old, old))
    os.utime(a / 'Tables' / 'codes.csv', (0, 0))         # a date no file really has
    return a, b


A_FILES = 9 + 5 + 5 + 59 + 7 + 4 + 7
B_FILES = 4
EXPECTED = dict(
    files=A_FILES + B_FILES,                             # 100
    copies=3,                                            # "the same part" four times: 2 copies on Drive A, 1 on Drive B
    empty=2, members=2,
    messages=50 + 25 + 3, repeated=1,                    # different messages; number 7 occurs again on Drive B
    protected=4)                                         # secret_notes.txt, password, signing.asc and publisher.spc
# In how many of the eight folders directly below the two drives a stage was found. Design: Projects (.prt), Copies and Backup (.step), Game (.fbx).
STAGES = dict(
    general=dict(Request=1, Offer=1, Order=0, Delivery=0, Invoice=1, Complaint=0),
    cad={'Requirement': 0, 'Concept': 0, 'Design': 4, 'Drawing': 0, 'Change order': 1, 'Production': 0, 'Test': 0},
    lab={'Protocol': 0, 'Sample list': 1, 'Raw run': 1, 'Processed result': 0, 'Quality check': 0, 'Report': 0},
    gaming={'Design document': 0, 'Source': 1, 'Build': 0, 'Playtest': 1, 'Session': 0, 'Bug and fix': 0, 'Release': 0})

# What the 100 files are, for each industry: (files, those of them that are unique).
CONTENTS = dict(
    general={'Source code': (1, 1), 'Email': (58, 58), 'Requests and offers': (2, 2), 'Invoices': (1, 1), 'Design files': (10, 6), 'Other documents': (9, 8),
             'Databases and data files': (4, 4), 'Images, audio and video': (2, 2), 'Archives': (1, 1), 'Programs and system files': (3, 3), 'Other': (9, 5)},
    cad={'3D parts': (3, 3), 'Neutral and other 3D models': (6, 2), 'Other drawings': (1, 1), 'Customer requests and quotes': (2, 2), 'Change records': (1, 1),
         'Reviews and correspondence': (58, 58), 'Other documents': (9, 8), 'Images, audio and video': (2, 2), 'Archives': (1, 1), 'Software, data and system files': (8, 8), 'Other': (9, 5)},
    lab={'Instrument data': (5, 5), 'Sequence data': (1, 1), 'Sample lists': (1, 1), 'Analysis code': (1, 1), 'Email': (58, 58), 'Other documents': (11, 10), 'Databases and data files': (2, 2),
         'Images, audio and video': (1, 1), 'Archives': (1, 1), 'Programs and system files': (1, 1), 'Other': (18, 10)},
    gaming={'Game projects and levels': (1, 1), '3D models and animation': (9, 5), 'Source code': (1, 1), 'Playtest records': (1, 1), 'Engine cache': (1, 1), 'Email': (58, 58),
            'Other documents': (11, 10), 'Databases and data files': (4, 4), 'Images and video': (2, 2), 'Archives': (1, 1), 'Programs and system files': (2, 2), 'Other': (9, 5)})


def make_company(place):
    """Write 'Firm' below place: code with its history, exports, one engineering project, a game and a microscope image. Needs git."""
    firm = Path(place) / 'Firm'

    def put(path, data):
        (firm / path).parent.mkdir(parents=True, exist_ok=True)
        (firm / path).write_bytes((data if isinstance(data, str) else json.dumps(data)).encode())
    # Code: 13 files. Counted are 6 lines of Python in 3 files and 4 of TypeScript, 2 of these files are tests.
    put('Code/app/main.py', 'import os\n\nprint(os.name)\nprint(1)\n')
    put('Code/app/site.ts', 'const a = 1\nconst b = 2\nconst c = 3\nexport { a }\n')
    put('Code/app/tests/check.py', 'assert True\n')
    put('Code/app/test_more.py', '# one\n# two\n')
    put('Code/app/settings.json', {'a': 1})
    put('Code/app/junit.xml', '<testsuite/>\n')                                                # a test report
    put('Code/app/node_modules/a/index.js', 'a library\n')                                   # of somebody else
    put('Code/app/made.py', '# Code generated by a tool. DO NOT EDIT.\nx = 1\n')            # by a program
    put('Code/app/schema_pb2.py', 'x = 1\ny = 2\n')                                         # by a program, says the name
    put('Code/app/LICENSE', 'MIT License\n')
    put('Code/app/node_modules/a/LICENSE', 'GNU LESSER GENERAL PUBLIC LICENSE\nIt adds to version 3 of the GNU General Public License.\n')
    put('Module/.git', 'gitdir: ../Code/app/.git/modules/m\n')                                # a submodule: what lies in it is code
    put('Module/slack-manifest.json', {'b': 2})
    put('Old/main.py', 'import os\n\nprint(os.name)\nprint(1)\n')                         # a duplicate
    # Its history: 3 commits of 2 people, two of them packed, and a clone that adds nothing.
    def git(*words, who='a', when=''):
        settings = dict(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME=who, GIT_AUTHOR_EMAIL=who + '@example.invalid', GIT_AUTHOR_DATE=when,
                        GIT_COMMITTER_NAME='c', GIT_COMMITTER_EMAIL='c@example.invalid', GIT_COMMITTER_DATE=when)
        subprocess.run(['git', *words], cwd=firm / 'Code' / 'app', env={**os.environ, **settings}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, check=True)
    git('init', '-q')
    git('add', 'main.py')
    git('commit', '-qm', 'one', when='2021-03-04T12:00:00Z')
    git('add', 'site.ts')
    git('commit', '-qm', 'two', when='2022-05-06T12:00:00Z')
    git('gc', '-q')
    git('add', 'tests')
    git('commit', '-qm', 'three', who='b', when='2022-07-08T12:00:00Z')
    git('clone', '-q', '--no-checkout', '.', '../a clone')
    # Exports: 10 files. 6 messages in 3 channels, 6 tickets, 3 pull requests, 2 customers; what a second export repeats counts once.
    # Two pull requests have a review. Two name a ticket: 13 the ticket A-2 in its branch, 14 the issue 11. One of them is named in a message.
    said = lambda *words: [dict(type='message', text=word) for word in words]
    web = 'https://github.com/x/y/'
    put('Exports/slack/general/2024-01-02.json', said('see <' + web + 'pull/13|this>', 'two') + [dict(type='message', subtype='channel_join', text='joined')])
    put('Exports/slack/general/2024-01-03.json', said('three'))
    put('Exports/WhatsApp Chat with A.txt', '02/01/2024, 10:11 - A: hello\n02/01/2024, 10:12 - B: hi\n')
    with ZipFile(firm / 'Exports' / 'newer.zip', 'w') as archive:
        archive.writestr('general/2024-01-03.json', json.dumps(said('three')))
        archive.writestr('random/2024-01-02.json', json.dumps(said('four')))
    put('Exports/jira.csv', 'Issue key,Issue id,Summary\nA-1,1,x\nA-2,2,y\nA-3,3,z\n')
    put('Exports/jira newer.csv', 'Issue key,Issue id,Summary\nA-2,2,y\nA-3,3,z\nA-4,4,w\n')
    put('Exports/issues.json', [dict(id=1, html_url=web + 'issues/11', created_at='2023-12-01T10:00:00Z'), dict(id=2, html_url=web + 'issues/12', created_at='2023-12-24T10:00:00Z'),
                                dict(id=3, html_url=web + 'pull/13', created_at='2024-05-01T10:00:00Z', pull_request=dict(url='x'))])
    put('Exports/pulls.json', [dict(id=3, html_url=web + 'pull/13', title='Fix', head=dict(ref='a/a-2-fix'), reviews=[dict(state='APPROVED')], created_at='2024-01-05T10:00:00Z'),
                               dict(id=4, html_url=web + 'pull/14', title='Other', body='closes #11, not UTF-8', reviews=[], created_at='2024-02-06T10:00:00Z'),
                               dict(id=5, html_url=web + 'pull/15', title='Third', reviews=[], created_at='2024-02-05T10:00:00Z')])
    put('Exports/pull_request_reviews_000001.json', [dict(pull_request_url='https://api.github.com/repos/x/y/pulls/' + number, state='COMMENTED') for number in ('13', '15', '15')])
    put('Exports/hubspot.csv', 'Record ID,First Name,Last Name\n1,A,B\n2,C,D\n')
    # Two engineering projects: 20 files. One of 3 own parts has a drawing, one exists in two revisions. The second project holds only a copy.
    for path in ('CAD/Geh\u00e4use 100-200.sldprt', 'CAD/Welle 100-201-a.sldprt', 'CAD/Welle 100-201-b.sldprt', 'CAD/100-000.sldasm', 'CAD/DIN 912 M8x20.sldprt', 'CAD/Normteil M8.step',
                 'Zeichnungen/Geh\u00e4use 100-200.slddrw', 'Zeichnungen/Geh\u00e4use 100-200.pdf', 'Zeichnungen/100-000.slddrw', 'Zeichnungen/Rahmen 9.slddrw',
                 'Elektro/Schaltplan 7.pdf', 'St\u00fcckliste 100-000.xlsx', 'Anfrage.pdf', '\u00c4nderung 3.pdf', 'Berechnung Welle.xlsx', 'Besprechung 2.docx',
                 'Fertigung/100-200.nc', 'Abnahme.pdf'):
        put('Projekt 4711/' + path, 'the content of ' + path)
    put('Projekt 4712/CAD/Normteil M8.step', 'the content of CAD/Normteil M8.step')
    # Two bills of materials with 5 lines. A title, an empty row, a remark and the headings of each sheet are no lines.
    from openpyxl import Workbook
    book = Workbook()
    for row in (['Anlage 100-000'], ['Pos', 'Nummer', 'Menge'], [1, '100-200', 1], [2, '100-201', 2], [], [None, 'Stand', 'Mai']):
        book.active.append(row)
    for row in (['Pos', 'Nummer', 'Menge'], [3, 'DIN 912', 8]):
        book.create_sheet('Kaufteile').append(row) if len(book.sheetnames) == 1 else book['Kaufteile'].append(row)
    book.save(firm / 'Projekt 4711' / 'St\u00fcckliste 100-000.xlsx')
    put('Projekt 4711/parts_list.csv', 'Pos;Number;Quantity\n1;100-200;1\n;;\n2;100-201;2\n')
    # A Unity game and an image from a microscope: 4 files.
    put('Game/ProjectSettings/ProjectSettings.asset', 'settings')
    put('Game/Assets/wall.png', 'wall')
    put('Game/Builds/game.apk', 'build')
    put('Mikroskopie/Zelle 1.tif', 'cell')
    return firm


COMPANY = dict(files=47, duplicates=2)
# The rows that matter in each industry, as in CONTENTS.
COMPANY_CONTENTS = dict(
    general={'Source code': (12, 11), 'Build and test records': (1, 1), 'Pull requests and reviews': (2, 2), 'Tickets': (3, 3), 'Chat': (3, 3), 'Customer records': (1, 1), 'Requests and offers': (1, 1), 'Archives': (1, 1)},
    cad={'3D assemblies': (1, 1), '3D parts': (3, 3), 'Standard and purchased parts': (1, 1), 'Neutral and other 3D models': (2, 1), 'Part drawings': (2, 2), 'Assembly drawings': (1, 1), 'Electrical and pneumatic drawings': (1, 1),
         'Other drawings': (1, 1), 'Customer requests and quotes': (1, 1), 'Delivery records': (1, 1), 'Bills of materials': (2, 2), 'Change records': (1, 1),
         'Specifications, calculations, tests': (1, 1), 'Reviews and correspondence': (7, 7), 'Production files': (1, 1)},
    lab={'Microscopy and imaging': (1, 1), 'Analysis code': (13, 12)},
    gaming={'Game projects and levels': (1, 1), 'Textures and artwork': (1, 1), 'Builds': (1, 1), 'Source code': (13, 12), 'Bug records': (3, 3)})


if __name__ == '__main__':
    print(*make(sys.argv[1]), sep='\n')
