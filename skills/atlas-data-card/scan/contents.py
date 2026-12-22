"""What each file is, in the rows of a data card, and the numbers that follow from it. Every file is in exactly one row.

The type of a file decides first. A document is told by the words in its own name, else by the nearest folder whose name says it.
Names are compared in this process and never leave it."""
from collections import Counter, defaultdict
import re

from edition import EDITION
from measures import LANGUAGES
from spec_taxonomy import raw_extension
from structure import STAGES, Words, _stem

_LAST = (('email', 'Email'), ('documents', 'Other documents'), ('data', 'Databases and data files'), ('media', 'Images, audio and video'), ('archives', 'Archives'),
         ('system', 'Programs and system files'), ('other', 'Other'))
ROWS = {
    'general': (
        ('code', 'Source code'), ('pulls', 'Pull requests and reviews'), ('builds', 'Build and test records'), ('tickets', 'Tickets'), ('chat', 'Chat'), _LAST[0],
        ('customers', 'Customer records'), ('runtime', 'Logs and run-time records'), ('offers', 'Requests and offers'), ('orders', 'Orders and contracts'), ('delivery', 'Delivery records'), ('invoices', 'Invoices'),
        ('complaints', 'Complaints'), ('design', 'Design files'), *_LAST[1:]),
    'cad': (
        ('assemblies', '3D assemblies'), ('parts', '3D parts'), ('bought', 'Standard and purchased parts'), ('models', 'Neutral and other 3D models'), ('part drawings', 'Part drawings'), ('assembly drawings', 'Assembly drawings'),
        ('electrical', 'Electrical and pneumatic drawings'), ('drawings', 'Other drawings'), ('customer', 'Customer requests and quotes'), ('delivery', 'Delivery records'),
        ('bom', 'Bills of materials'), ('change', 'Change records'), ('spec', 'Specifications, calculations, tests'), ('review', 'Reviews and correspondence'),
        ('production', 'Production files'), ('cadfiles', 'Other CAD files'), ('documents', 'Other documents'), ('media', 'Images, audio and video'), ('archives', 'Archives'),
        ('system', 'Software, data and system files'), ('other', 'Other')),
    'lab': (
        ('instrument', 'Instrument data'), ('imaging', 'Microscopy and imaging'), ('sequence', 'Sequence data'), ('molecules', 'Molecules and structures'),
        ('processed', 'Processed data'), ('protocol', 'Protocols'), ('samples', 'Sample lists'), ('quality', 'Quality records'), ('report', 'Reports and papers'),
        ('code', 'Analysis code'), *_LAST),
    'gaming': (
        ('projects', 'Game projects and levels'), ('models', '3D models and animation'), ('textures', 'Textures and artwork'), ('sound', 'Sound'), ('code', 'Source code'),
        ('document', 'Design documents'), ('session', 'Play sessions'), ('playtest', 'Playtest records'), ('bug', 'Bug records'), ('build', 'Builds'),
        ('release', 'Release records'), ('cache', 'Engine cache'), *_LAST[:3], ('media', 'Images and video'), *_LAST[4:])}[EDITION]
ORDER, LABELS = [key for key, _ in ROWS], [label for _, label in ROWS]
ROW = {key: number for number, key in enumerate(ORDER)}

# ── by type: the group a type has in the register ──
DOCUMENTS = ('PDF', 'Spreadsheet / document', 'Documents', 'Spreadsheets', 'Presentations', 'Signed documents')
_DATA = ('Database and warehouse files', 'Structured data', 'Database and structured exports', 'CRM, ERP and accounting', 'Office and enterprise exports', 'Web and helpdesk',
         'Research tables and arrays', 'Instrument and signal files', 'Imaging', 'Sequence and alignment', 'Molecules and structures')
_MODELS = ('CAD part', 'CAD assembly', 'Native parts and assemblies', 'Neutral / mesh 3D', '3D model / scene (DCC)')
_CAD = ('CAD drawing', '2D CAD (DWG/DXF)', 'CAD template / library', 'CAM / CNC program', 'Other engineering formats', 'Electronics design', 'Simulation and analysis')
_GROUPS = {
    **dict.fromkeys(DOCUMENTS, 'documents'), **dict.fromkeys(_DATA, 'data'), **dict.fromkeys(_MODELS + _CAD, 'design'),
    **dict.fromkeys(('Email', 'Email and calendar'), 'email'), 'Archive': 'archives', **dict.fromkeys(('Source and notebooks', 'Build and configuration'), 'code'),
    **dict.fromkeys(('Programs and packages', 'System and application files', 'Lock / temp files (~$)'), 'system'),
    **dict.fromkeys(('Image', 'Images and artwork', 'HDR / EXR / film frames', 'Textures and materials', 'Video', 'Audio and video', 'Game audio banks'), 'media'),
    **{'general': {},
       'cad': {'CAD assembly': 'assemblies', 'Native parts and assemblies': 'assemblies', 'CAD part': 'parts', 'Neutral / mesh 3D': 'models', '3D model / scene (DCC)': 'models',
               'CAD drawing': 'drawings', '2D CAD (DWG/DXF)': 'drawings', 'Electronics design': 'electrical', 'CAM / CNC program': 'production', 'Simulation and analysis': 'spec'},
       'lab': {'Instrument and signal files': 'instrument', 'Restricted formats': 'instrument', 'Imaging': 'imaging', 'Sequence and alignment': 'sequence',
               'Molecules and structures': 'molecules', 'Research tables and arrays': 'processed'},
       'gaming': {**dict.fromkeys(_MODELS, 'models'), 'Game projects and replays': 'projects', 'Textures and materials': 'textures', 'Game audio banks': 'sound',
                  'Audio and video': 'sound'}}[EDITION]}
_FOLD = {'general': {}, 'cad': {'data': 'system', 'code': 'system', 'email': 'review', 'design': 'cadfiles', 'chat': 'review', 'tickets': 'review', 'customers': 'documents', 'pulls': 'system'},
         'lab': {'design': 'other', 'chat': 'documents', 'tickets': 'documents', 'customers': 'documents', 'pulls': 'documents'},
         'gaming': {'design': 'other', 'chat': 'documents', 'tickets': 'bug', 'customers': 'documents', 'pulls': 'documents'}}[EDITION]
# Types that the register does not hold, or holds in a wider group.
_PLANS = frozenset('mpp vsd vsdx vdx drawio odg puml one onepkg xmind mmap'.split())
_ARTWORK = frozenset('fig sketch xd psd psb ai indd idml cdr xcf kra procreate afphoto afdesign afpub aseprite eps svg'.split())
_PROJECTS = frozenset('sln csproj vcxproj vbproj xcodeproj pbxproj cmake bundle'.split())
_ELECTRICAL = frozenset('elk elp elr els elt zw1 zw2 zw3 zw5 zw9 edz ema e3s e3p sep wscx'.split())     # EPLAN, E3.series, SEE Electrical, WSCAD
_REPLAYS = frozenset('replay dem rofl osr sc2replay w3g wotreplay'.split())
_BUILDS = frozenset('exe apk aab ipa xapk app dmg pkg msi msix appx deb rpm'.split())
_FILMS = frozenset('3gp vob wmv'.split())
_WEB = frozenset('htm html xhtml md rst'.split())
_SLIDES = frozenset('ppt pptx pptm pps ppsx potx potm odp key'.split())
_SCANS = frozenset('pdf tif tiff'.split())

# ── by words: "=" the whole word only, "*" also at the end of a longer word, see structure.STAGES ──
_GENERAL, _ENGINEERING = dict(STAGES['general']), dict(STAGES['cad'])


def _less(text, *words):
    return ' '.join(item for item in text.split() if item not in words)


_ACCEPTED = 'abnahme inbetriebnahme commissioning'.split()
_WORDS = Words({
    'general': (
        ('pulls', 'pull+request pull+requests merge+request merge+requests code+review'),
        ('builds', 'junit jenkins= buildlog build+log build+logs test+report test+reports test+results testresults coverage= lcov='),
        ('tickets', '*ticket tickets jira= issue= issues= zendesk freshdesk helpdesk servicedesk backlog='),
        ('chat', 'slack= whatsapp chat= chats= discord= telegram='),
        ('runtime', 'logs= log= logfiles events= metrics= telemetry traces= monitoring sentry= datadog grafana prometheus= accesslog errorlog'),
        ('customers', 'crm= hubspot salesforce pipedrive kundenliste kundenstamm customer+list customer+data leads= deals='),
        ('offers', _GENERAL['request'] + ' ' + _GENERAL['offer'] + ' *anfrage *angebot'),
        ('orders', _GENERAL['order'] + ' *auftrag *bestellung *vertrag agreement nda= lease='),
        ('delivery', _GENERAL['delivery'] + ' *lieferschein'), ('documents', '*berechnung'), ('invoices', _GENERAL['invoice'] + ' *rechnung'), ('complaints', _GENERAL['complaint'])),
    'cad': (
        ('electrical', 'electrical electric= elektrik elektro= elektrisch elektroplan *schaltplan *stromlaufplan *klemmenplan kabelplan verdrahtung wiring circuit schematic '
                       'pneumatic pneumatik pneumatique pneumatica pneumatico hydraulic hydraulik hydraulique idraulico hidraulico eplan electrique elettrico elettrica electrico electrica'),
        ('customer', _GENERAL['request'] + ' ' + _GENERAL['offer'] + ' lastenheft *anfrage *angebot'),
        ('delivery', _GENERAL['delivery'] + ' inbetriebnahme commissioning *lieferschein'),
        ('change', _ENGINEERING['change'] + ' revision+history revision+list aenderungsliste anderungsliste'),
        ('spec', _less(_ENGINEERING['requirement'] + ' ' + _ENGINEERING['test'], 'lastenheft', *_ACCEPTED) +
         ' calculation *berechnung auslegung calcul= calculs= calcolo calculo simulation festigkeit fem= fea= tolerance toleranz'),
        ('review', 'review minutes= meeting besprechung sitzung protokoll= aktennotiz memo= correspondence korrespondenz correspondance corrispondenza correspondencia '
                   'schriftverkehr brief= briefe= letter= letters= compte+rendu reunion riunione'),
        ('production', _ENGINEERING['production']), ('documents', '*kennzeichnung *bezeichnung *aufzeichnung *auszeichnung *unterzeichnung'),
        ('drawings', _ENGINEERING['drawing'] + ' *zeichnung')),
    'lab': STAGES['lab'], 'gaming': [(key, terms) for key, terms in STAGES['gaming'] if key not in ('source', 'build')]}[EDITION])
_OVERALL = Words([('overall', 'zusammenstellung zusammenbau gesamtansicht gesamtzeichnung ubersicht uebersicht aufstellung general+arrangement layout assembly overall= overview '
                              'ensemble assieme complessivo conjunto')])
_IMAGING = Words([('imaging', '*microscopy *mikroskopie microscope= mikroskop confocal konfokal fluorescence fluoreszenz brightfield hellfeld histology histologie imaging= micrograph '
                               'slides= wells= stained staining gel= blot= blots=')])
_BOUGHT = Words([('bought', 'din= iso# ansi= jis= toolbox= normteil kaufteil zukaufteil katalogteil standardteil normalien= purchased= boughtout= bought+out bought+in standard+part standard+parts '
                            'purchase+part purchase+parts vendor+part vendor+parts supplier+part supplier+parts catalog+part catalog+parts fastener= fasteners= content+center '
                            'visserie= commerciali= normalizzati= viteria= comerciales= normalizados= tornilleria= normdelen= inkoopdelen= normalia= znormalizowane=')])
_WORD_ROW = {'raw': 'instrument'}           # for measured values in tables
_FORMAT = {'No suffix': 'no extension', 'Other': 'other', 'mbox (no suffix)': 'mbox', 'eml (no suffix)': 'eml'}

# Names that a program gives by itself. They tell a drawing of a part only within one folder.
_UNNAMED = re.compile(r'(?:part|teil|bauteil|piece|pi\u00e8ce|parte|pezzo|assem|assembly|baugruppe|assemblage|asm|prt|draw|drawing|zeichnung|sketch|skizze|shape|product|component|'
                      r'komponente|default|neu|new|test|untitled|unbenannt)[ _-]?\d{0,4}')
_REVISION = re.compile(r'(.*\d)[-_ .]?([a-k])|(.+?)[-_ .](?:rev|r|ver|version|v|index|idx|ind)[-_ .]?([a-z]|\d{1,3})')
_PROGRAMS = {extension: program for program, extensions in {
    'SolidWorks': 'sldprt sldasm slddrw', 'Inventor': 'ipt iam idw ipn', 'CATIA': 'catpart catproduct catdrawing', 'Solid Edge': 'par psm dft pwd', 'Creo': 'drw',
    'AutoCAD (DWG, DXF)': 'dwg dxf', 'MicroStation': 'dgn', 'Rhino': '3dm', 'SketchUp': 'skp', 'Fusion': 'f3d f3z', 'FreeCAD': 'fcstd', 'Revit': 'rvt rfa'}.items()
    for extension in extensions.split()}
_MARKED = {'creo': 'Creo', 'nx': 'NX', 'compound': 'Solid Edge', 'other': 'Other', 'unread': 'Other'}

_ENGINES = {'uproject': 'Unreal Engine', 'godot': 'Godot', 'yyp': 'GameMaker', 'rmmzproject': 'RPG Maker', 'rpgproject': 'RPG Maker'}

# ── code that somebody else or a program wrote ──
_FOREIGN = frozenset('node_modules bower_components jspm_packages packagecache vendor vendors vendored third_party third-party thirdparty 3rdparty extern external externals site-packages '
                     'dist-packages venv virtualenv pods carthage dist build out target obj __pycache__ coverage htmlcov generated autogenerated intermediate'.split())
_WRITTEN = re.compile(r'.*(?:[.-]min\.(?:js|css)|\.(?:bundle|chunk)\.js|\.designer\.(?:cs|vb)|\.g\.(?:cs|dart)|\.generated\.\w+|_pb2(?:_grpc)?\.py|\.pb\.(?:go|cc|h)|\.d\.ts)|jquery.*\.js')
_TEST = re.compile(r'(?:test_.+|.+_tests?|.+[.-](?:test|spec)|.+Tests?)\.\w+|conftest\.py')
_TESTS = frozenset(['test', 'tests', '__tests__', 'spec', 'specs'])


def own_code(entry):
    """Whether a file of code lies outside the folders of libraries and build results, and has no name that a program gives."""
    return _FOREIGN.isdisjoint(entry.rel.lower().split('/')[:-1]) and not _WRITTEN.fullmatch(entry.name.lower())


def _type_row(entry, kind, extension):
    """The row of a file by its type alone. Documents and data are looked at again by their names."""
    key, category, _ = kind
    if category == 'Protected file':
        return 'other'
    if entry.belongs == 'cache' and 'cache' in ROW:
        return 'cache'
    if entry.belongs == 'run' and 'instrument' in ROW:
        return 'instrument'
    if extension in _PLANS:
        return 'documents'
    if key == 'Other' or category in ('Other', 'Other registered formats'):
        if extension in LANGUAGES or extension in _PROJECTS:
            return 'code'
    if EDITION == 'general':
        if extension in _ARTWORK:
            return 'design'
        if extension == 'log':
            return 'runtime'
    elif EDITION == 'cad' and extension in _ELECTRICAL:
        return 'electrical'
    elif EDITION == 'gaming':
        if extension == 'meta':                                     # beside every file of a Unity project
            return 'projects'
        if key in _REPLAYS:
            return 'session'
        if extension in _ARTWORK:
            return 'textures'
        if key in _BUILDS:
            return 'build'
        if key in _FILMS:
            return 'media'
    return _GROUPS.get(category, 'other')


class Contents:
    """The row of every file, and what the files of each row add up to."""
    def __init__(self, inventory, repositories, history):
        """repositories: for each source, the folders that are a Git repository or hold one. history: their commits."""
        self.inventory, self.checks = inventory, inventory.checks
        self.of = bytearray(inventory.files)                        # of each file, in the order of the list: its row
        self.rows = [[0, 0, 0, 0] for _ in ROWS]                    # files, bytes, unique files, bytes of the unique files
        self.formats = [Counter() for _ in ROWS]                    # unique files of each format
        self._folders = [{} for _ in inventory.trees]
        self._git = [{path: path for path in paths} for paths in repositories]
        self._games = [{} for _ in inventory.trees]                 # the folders of game projects
        self.drawn = self.revised = 0
        self.programs, self.engines = Counter(), Counter()
        self.languages, self.tests = defaultdict(lambda: [0, 0]), 0
        self.repositories = []                                      # see _code
        self.projects = {}                                          # of each project ID: unique files, their bytes, the files of each row
        kinds, entries = inventory.kinds, inventory.entries
        extensions = ['' if entry.credential else raw_extension(entry.name) for entry in entries]
        if EDITION == 'gaming':
            for entry, extension in zip(entries, extensions):
                engine = self._engine(entry, extension)
                if engine:                                          # Unity keeps the settings of a project in a folder of their own
                    folder = entry.rel.rpartition('/')[0]
                    folder = folder.rpartition('/')[0] if engine == 'Unity' else folder
                    self._games[entry.root][folder] = folder
        found = [self._row(position, entry, kind, extension) for position, (entry, kind, extension) in enumerate(zip(entries, kinds, extensions), 1)]
        if EDITION == 'cad':
            self._match_drawings(found, extensions)
        for position, (entry, kind, row) in enumerate(zip(entries, kinds, found), 1):
            number = self.of[position - 1] = ROW[_FOLD.get(row, row)]
            unique = inventory.is_unique(position)
            into = self.rows[number]
            into[0] += 1
            into[1] += entry.size
            if unique:
                into[2] += 1
                into[3] += entry.size
                self.formats[number][_FORMAT.get(kind[0], kind[0])] += 1
                if EDITION == 'cad' and (kind[1] in ('CAD part', 'CAD assembly', 'CAD drawing', 'Native parts and assemblies') or extensions[position - 1] in _PROGRAMS):
                    self.programs[_MARKED.get(entry.program) or _PROGRAMS.get(extensions[position - 1], 'Other')] += 1
                elif EDITION == 'gaming' and self._engine(entry, extensions[position - 1]):
                    self.engines[self._engine(entry, extensions[position - 1])] += 1
        self._code(history)
        if inventory.projects:
            self._projects()

    def formats_of(self, number, most=10):
        """The formats of the unique files of a row, the most frequent first."""
        return [key for key, _ in sorted(self.formats[number].items(), key=lambda item: (item[0] in ('no extension', 'other'), -item[1], item[0]))[:most]]

    @staticmethod
    def _engine(entry, extension):
        """The engine of the project that a file is the head of."""
        if entry.name.lower() == 'projectsettings.asset' and entry.rel.lower().rpartition('/')[0].endswith('projectsettings'):
            return 'Unity'
        return _ENGINES.get(extension)

    # ── one file ──
    def _row(self, position, entry, kind, extension):
        first = self.checks.first[position - 1]
        if first in self.checks.exports.kinds:
            return self.checks.exports.kinds[first]                       # an export that was recognised by what it holds
        row = _type_row(entry, kind, extension)
        if self.inventory.shown[position - 1] == 'BOM / PDM record':
            return 'bom'
        if row == 'parts' and any(map(_BOUGHT.marks, [_stem(entry.name), *entry.rel.split('/')[:-1]])):
            return 'bought'
        if (row == 'data' or extension in _WEB or not extension) and self._inside(self._git[entry.root], entry) is not None:
            marks = _WORDS.marks(_stem(entry.name)) if EDITION == 'general' else ()
            return 'builds' if marks and self._key(marks[0]) == 'builds' else 'code'
        image = row == 'media' and kind[1] in ('Image', 'Images and artwork')
        if EDITION == 'lab' and image:
            return 'imaging' if any(map(_IMAGING.marks, [_stem(entry.name), *entry.rel.split('/')[:-1]])) else row
        if EDITION == 'gaming' and image:
            return row if self._inside(self._games[entry.root], entry) is None else 'textures'
        image &= EDITION == 'cad'
        if row in ('documents', 'data') or image or row == 'drawings':
            word = self._word(entry)
            if row == 'drawings' or image:                          # photos of a delivery, a wiring diagram drawn in CAD
                return word if word == ('electrical' if row == 'drawings' else 'delivery') else row
            if word:
                return _WORD_ROW.get(word, word) if word != 'raw' or row == 'data' or extension in ('csv', 'txt', 'xls', 'xlsx') else row
            if EDITION == 'cad' and extension in _SLIDES:
                return 'review'
        return row

    def _word(self, entry):
        """What the name of a file says, else the nearest folder that says one thing. None if nothing does."""
        marks = _WORDS.marks(_stem(entry.name))
        if marks:
            return self._key(marks[0])
        return self._folder(entry.root, entry.rel.rpartition('/')[0])

    @staticmethod
    def _key(bits):
        return _WORDS.keys[(bits & -bits).bit_length() - 1]

    def _folder(self, source, path):
        known, codes, way = self._folders[source], self.inventory.codes[source], []
        while path not in known:
            parent, _, name = path.rpartition('/')
            if not path or codes.get(path) and codes.get(parent) != codes[path]:
                known[path] = None                                  # the name of a project is no word for what it holds
                break
            keys = {self._key(bits) for bits in _WORDS.marks(name)}
            if keys:
                known[path] = keys.pop() if len(keys) == 1 else None
                break
            way.append(path)
            path = parent
        for below in way:
            known[below] = known[path]
        return known[path]

    @staticmethod
    def _inside(known, entry):
        """The nearest of the known folders that a file lies in, or None. known also keeps the answer for every folder on the way."""
        if not known:
            return None
        path, way = entry.rel.rpartition('/')[0], []
        while path not in known:
            way.append(path)
            if not path:
                break
            path = path.rpartition('/')[0]
        found = known.get(path)
        known.update(dict.fromkeys(way, found))
        return found

    # ── CAD ──
    def _match_drawings(self, found, extensions):
        """A drawing with the file name of a part or an assembly is its drawing. Also counts the parts that have one, and the revisions."""
        entries, unique = self.inventory.entries, self.inventory.is_unique
        names = {'parts': defaultdict(set), 'assemblies': defaultdict(set)}

        def mark(entry):
            parent = entry.rel.rpartition('/')[0]
            stem = _stem(entry.name).casefold().strip()
            return parent + '/' + stem if _UNNAMED.fullmatch(stem) else stem
        for entry, row in zip(entries, found):
            if row in names:
                names[row][entry.root].add(mark(entry))
        drawn = defaultdict(set)
        for number, (entry, row, extension) in enumerate(zip(entries, found, extensions)):
            scan = extension in _SCANS and row in ('documents', 'media', 'drawings', 'cadfiles')
            if row != 'drawings' and not scan:
                continue
            name = mark(entry)
            if scan and sum(c.isdigit() for c in name.rpartition('/')[2]) < 3:          # Motor.pdf is more likely a data sheet than a drawing
                continue
            if name in names['assemblies'][entry.root]:
                found[number] = 'assembly drawings'
            elif name in names['parts'][entry.root]:
                found[number] = 'part drawings'
                drawn[entry.root].add(name)
            elif row == 'drawings' and _OVERALL.marks(_stem(entry.name)):
                found[number] = 'assembly drawings'
        revisions = defaultdict(set)
        for position, (entry, row) in enumerate(zip(entries, found), 1):
            if row == 'parts' and unique(position):
                name = mark(entry)
                self.drawn += name in drawn[entry.root]
                match = _REVISION.fullmatch(name)
                if match:
                    revisions[entry.root, match[1] or match[3]].add(match[2] or match[4])
        self.revised = sum(len(letters) > 1 for letters in revisions.values())

    def _projects(self):
        """A file that a project holds twice counts once in it."""
        seen = set()
        inventory, first = self.inventory, self.checks.first
        numbers = {code: number for number, code in enumerate(inventory.projects)}
        for position, entry in enumerate(inventory.entries, 1):
            code = inventory.codes[entry.root].get(entry.rel.rpartition('/')[0])
            if not code or not entry.size or not first[position - 1]:
                continue
            same = numbers[code] << 40 | first[position - 1]
            if same in seen:
                continue
            seen.add(same)
            row = self.projects.setdefault(inventory.projects[code][0], [0, 0] + [0] * len(ROWS))
            row[0] += 1
            row[1] += entry.size
            row[2 + self.of[position - 1]] += 1

    # ── code ──
    def _code(self, history):
        """Lines of source code by language, the same content once, without libraries, generated files and what an engine rebuilds.
        Also of every repository on its own: [source, folder, commits, first and last commit, people, files, lines, main language]."""
        entries, seen, homes = self.inventory.entries, set(), defaultdict(lambda: defaultdict(lambda: [0, 0]))
        for position, (first, language, lines) in self.checks.code.items():
            entry = entries[position - 1]
            if entry.belongs == 'cache':
                continue
            home = self._inside(self._git[entry.root], entry)
            for place, into in ((None, self.languages), ((entry.root, home), homes[entry.root, home])):
                if (place, first) not in seen and (place is None or home is not None):
                    seen.add((place, first))
                    into[language][0] += 1
                    into[language][1] += lines
                    if place is None:
                        self.tests += bool(_TEST.fullmatch(entry.name)) or not _TESTS.isdisjoint(entry.rel.lower().split('/')[:-1])
        for (_, commits, start, end, people), copies in history.single():
            place = max(copies, key=lambda copy: sum(row[1] for row in homes[copy].values()))       # a mirror holds no files
            languages = homes[place]
            self.repositories.append([*place, commits, start, end, people, sum(row[0] for row in languages.values()), sum(row[1] for row in languages.values()),
                                      max(languages, key=lambda name: (languages[name][1], name), default=None)])
        self.repositories.sort(key=lambda row: (-row[2], row[0], row[1]))

    def held_by_projects(self):
        """In how many projects each row occurs."""
        return [sum(1 for row in self.projects.values() if row[2 + number]) for number in range(len(ROWS))]
