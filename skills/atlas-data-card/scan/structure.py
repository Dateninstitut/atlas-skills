"""What the files of one scan belong to: instrument runs, engine caches, saved versions and project stages.

Counts only. Folder and file names are compared here, in the reader process, and never leave it: the return holds how many
folders matched, not which. Nothing is taken out of the totals; every count here is a part of them.
"""
from collections import Counter, defaultdict
import re
import unicodedata

LEVELS = 4          # the folder levels the questionnaire offers for "one project is one folder"

# ── Stages of a piece of work ──
# Words in the names below a project folder, in the languages sellers write them in, and for some stages the file types that
# belong to no other. A word matches a whole word of a name; from five letters on also its longer forms (Rechnung,
# Rechnungen), unless it ends in "=": a building is not a build, a contractor is not a contract. "word#" is an abbreviation
# with a second meaning; it counts only when it is the whole name or a number follows (ECO 118, PO-4711). "one+two" are two
# words side by side. The names of the project folder itself and of the folders above it are not read: "Test rig 5" is a
# project, not a test.
STAGES = {
    'general': (
        ('request', 'request inquiry inquiries enquiry enquiries rfq rfp anfrage ausschreibung tender= tenders= demande richiesta solicitud talep '
                    'aanvraag zapytanie'),
        ('offer', 'offer quote quotation proposal estimate bid bids angebot kostenvoranschlag offre devis offerta preventivo oferta '
                  'presupuesto teklif offerte kosztorys'),
        ('order', 'order purchaseorder salesorder po# auftrag bestellung commande ordine pedido siparis bestelling zamowienie '
                  'contract= contracts= vertrag vertrage contrat= contrats= contratto contrato sozlesme'),
        ('delivery', 'delivery deliveries deliverynote shipping shipment dispatch handover acceptance lieferschein lieferung abnahme '
                     'livraison consegna entrega albaran teslimat irsaliye levering dostawa'),
        ('invoice', 'invoice billing rechnung schlussrechnung abschlagsrechnung teilrechnung ausgangsrechnung eingangsrechnung '
                    'gutschrift facture fattura factura fatura factuur faktura'),
        ('complaint', 'complaint claim= claims= warranty reklamation gewahrleistung reclamation reclamo reclamacion sikayet klacht '
                      'reklamacja')),
    'cad': (
        ('requirement', 'requirement specification spec specs lastenheft pflichtenheft anforderung specifiche requisiti '
                        'requisitos sartname wymagania'),
        ('concept', 'concept sketch sketches proposal konzept entwurf entwurfe skizze esquisse concetto concepto boceto konsept '
                    'taslak koncepcja'),
        ('design', ''),
        ('drawing', 'drawing zeichnung dessin disegno plano= planos= rysunek tekening teknik+resim'),
        ('change', 'eco# ecos# ecn# ecr# change+order change+request change+notice change+note aenderung anderung modification '
                   'modifica degisiklik wijziging zmiana'),
        ('production', 'production manufacturing machining fabrication nesting cnc fertigung produktion usinage produzione '
                       'produccion uretim imalat productie produkcja'),
        ('test', 'test tests testing inspection commissioning qualification validation fai# prufung pruefung prufbericht '
                 'pruefbericht inbetriebnahme abnahme essai= essais= collaudo prueba muayene deney')),
    'lab': (
        ('protocol', 'protocol sop sops method= methods= protokoll arbeitsanweisung protocole protocollo protocolo protokol'),
        ('samples', 'sample= samples= samplesheet samplelist specimen platemap platelayout metadata proben probenliste echantillon '
                    'campione campioni muestra numune'),
        ('raw', 'raw rawdata rohdaten brutes grezzi crudos'),
        ('processed', 'processed analysis analyses result= results= normalized normalised ergebnis auswertung resultat '
                      'risultati resultados sonuc'),
        ('quality', 'qc qa quality multiqc fastqc calibration kalibrierung qualitat qualite qualita calidad kalite'),
        ('report', 'report bericht rapport rapporto informe rapor manuscript publication paper= poster= thesis')),
    'gaming': (
        ('document', 'gdd design+document design+documents design+doc design+docs game+design concept= concepts= storyboard wireframe'),
        ('source', ''),
        ('build', 'build= builds= nightly'),
        ('playtest', 'playtest usertest user+test focus+group survey feedback'),
        ('session', 'session= sessions= telemetry replay= replays= eventlog gameplay match= matches='),
        ('bug', 'bug bugs bugreport bugfix issue= issues= crash= crashes= crashdump hotfix defect'),
        ('release', 'release= released= releases= patchnotes patch+notes changelog certification submission')),
}
_REPLAYS = frozenset('replay dem rofl osr sc2replay w3g wotreplay'.split())
# Installable games, one by one: the group they are registered in also holds .bin and .dll, which can be anything.
_BUILDS = frozenset('exe apk aab ipa xapk app dmg pkg msi msix appx deb rpm'.split())
_RAW_READS = frozenset('fastq fq fastq.gz fq.gz fast5 pod5 bcl ab1 scf sff'.split())


def _by_type(edition, key, category, role):
    """Stages that a file type shows by itself."""
    if edition == 'cad':
        if role == 'model':
            return ('design',)
        if role == 'drawing':
            return ('drawing',)
        if category == 'CAM / CNC program':
            return ('production',)
    elif edition == 'lab':
        if category in ('Instrument and signal files', 'Imaging') or key in _RAW_READS:
            return ('raw',)
        if category == 'Research tables and arrays':
            return ('processed',)
    elif edition == 'gaming':
        if key in _REPLAYS:
            return ('session',)
        if category in ('Game projects and replays', 'Source and notebooks'):
            return ('source',)
        if key in _BUILDS:
            return ('build',)
    return ()


# Letters that do not decompose into a base letter and a mark.
_LETTERS = str.maketrans({'\u0131': 'i', '\u0130': 'i', '\u0142': 'l', '\u0141': 'l', '\u00f8': 'o', '\u00d8': 'o', '\u00e6': 'ae', '\u00c6': 'ae', '\u0153': 'oe',
                          '\u0111': 'd', '\u0110': 'd'})
_CAMEL = re.compile(r'(?<=[a-z\u00df-\u00ff])(?=[A-Z])')


def words(name):
    """The words of a name: split at anything but letters and digits, between small and capital letters, and between letters
    and digits, so that PurchaseOrder_4711 and RFQ2031 read as their words."""
    text = _CAMEL.sub(' ', unicodedata.normalize('NFC', name)).translate(_LETTERS)
    text = ''.join(c for c in unicodedata.normalize('NFKD', text) if not unicodedata.combining(c)).casefold()
    return re.findall(r'[a-z]+|[0-9]+', text)


class Words:
    """Which of the listed terms a name holds. "*word" also counts at the end of a longer word: Kundenanfrage."""
    def __init__(self, listed):
        self.keys = tuple(key for key, _ in listed)
        self.bit = {key: 1 << i for i, key in enumerate(self.keys)}
        self.exact, self.prefix, self.numbered, self.suffix = defaultdict(int), defaultdict(int), defaultdict(int), {}
        for key, terms in listed:
            for item in terms.split():
                bit = self.bit[key]
                if item.startswith('*'):
                    item = item[1:]
                    self.suffix[item] = bit
                if item.endswith('#'):
                    self.numbered[item[:-1]] |= bit
                elif '+' in item:
                    # Two words are looked up joined, so "change order", ChangeOrder and changeorder all match.
                    self.exact[item.replace('+', '')] |= bit
                else:
                    self.exact[item.rstrip('=')] |= bit
                    if len(item) >= 5 and not item.endswith('='):
                        self.prefix[item] |= bit
        self.seen = {}

    def marks(self, name):
        """The terms in a name as bits, one entry for each word that is one, in the order of the words."""
        found = self.seen.get(name)
        if found is None:
            found, row = [], words(name)
            for i, word in enumerate(row):
                here = self.exact.get(word, 0)
                for n in range(5, len(word)):
                    here |= self.prefix.get(word[:n], 0)
                after = row[i + 1] if i + 1 < len(row) else ''
                if after and len(word) >= 3 and len(after) >= 3:
                    here |= self.exact.get(word + after, 0)
                if word in self.numbered and (len(row) == 1 or after.isdigit()):
                    here |= self.numbered[word]
                if self.suffix:
                    here = next((self.suffix[word[k:]] for k in range(1, len(word) - 4) if word[k:] in self.suffix), here)
                if here:
                    found.append(here)
            found = tuple(found)
            if len(self.seen) < 200000:
                self.seen[name] = found
        return found

    def of_name(self, name):
        found = 0
        for bits in self.marks(name):
            found |= bits
        return found


class Stages(Words):
    def __init__(self, edition):
        self.edition = edition
        super().__init__(STAGES[edition])

    def of_type(self, key, category, role):
        return sum(self.bit[k] for k in _by_type(self.edition, key, category, role))


# ── Instrument runs ──
# Several instruments save one run as a folder: Agilent and Bruker as name.d, Waters as name.raw, Illumina as a run folder,
# Bruker and Varian NMR as an experiment folder. The folder is told by what lies in it, not by its suffix alone: conf.d and
# init.d are ordinary folders of a server.
_AGILENT = re.compile(r'(?:data\.ms|msd\w*\.ms|\w+\.(?:ch|uv))$')
_BRUKER = frozenset(['analysis.baf', 'analysis.tdf', 'analysis.tsf', 'analysis.yep'])
_WATERS = re.compile(r'_(?:func\d+\.dat|header\.txt|extern\.inf|functns\.inf)$')


def is_run(name, files, folders):
    name = name.lower()
    if name.endswith('.d') and ('acqdata' in folders or files & _BRUKER or any(_AGILENT.match(f) for f in files)):
        return True
    if name.endswith('.raw') and any(_WATERS.match(f) for f in files):
        return True
    if 'runinfo.xml' in files and ('data' in folders or 'interop' in folders or 'rtacomplete.txt' in files):
        return True
    return ('acqus' in files and bool(files & {'fid', 'ser'})) or {'fid', 'procpar'} <= files


# ── Engine caches ──
# Folders an engine writes again from the project: never the work of the studio. They are known by the project beside them.
def cache_folders(files, folders):
    """The cache folders directly inside a folder with these contents, and whether it is an engine project."""
    unity = 'assets' in folders and 'projectsettings' in folders
    unreal = any(f.endswith('.uproject') for f in files)
    plugin = any(f.endswith('.uplugin') for f in files)
    caches = set()
    if unity:
        caches |= {'library', 'temp', 'obj', 'logs'}
    if unreal:
        caches |= {'deriveddatacache', 'intermediate'}
    if plugin:
        caches |= {'intermediate'}
    return caches & set(folders), unity or unreal


# ── Versions ──
# Creo writes every save as a new file: bracket.prt.1, bracket.prt.2.
_CREO = re.compile(r'(.+\.(?:prt|asm|drw|lay|mfg|frm|sec))\.(\d{1,6})')


def cad_program(head):
    """Which program wrote a .prt or .asm file. NX, Creo and others share both suffixes; the first bytes tell them apart."""
    if head.startswith(b'#UGC:'):
        return 'creo'
    if head.startswith(b'SPLMSSTR'):
        return 'nx'
    if head.startswith(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'):
        return 'compound'          # Solid Edge, SolidWorks and Inventor: one container format for several programs
    return 'other'


def _stem(name):
    """A file name without its suffix, and without the version number of Creo: .po is a translation file, not an order."""
    if _CREO.fullmatch(name.lower()):
        name = name.rpartition('.')[0]
    return name.rpartition('.')[0] or name


PROGRAMS = ('creo', 'nx', 'compound', 'other')


def measure(edition, entries, folders, described, head_of):
    """entries: the counted files; folders: {relative path: listing state}; described: (key, category, role) per entry.
    head_of(entry) returns the first bytes of a readable file, or None."""
    files_in, folders_in = defaultdict(set), defaultdict(dict)          # folders_in: {parent: {lower-case name: path}}
    for entry in entries:
        parent, _, name = entry.rel.rpartition('/')
        if not entry.credential:
            files_in[parent].add(name.lower())
    for path in folders:
        if path:
            parent, _, name = path.rpartition('/')
            folders_in[parent][name.lower()] = path
    runs, caches, projects = set(), set(), 0
    # Parents first, so that a run or a cache inside another is not counted twice.
    inside = {}
    for path in sorted(folders, key=lambda p: (p.count('/') + 1 if p else 0, p)):
        parent, _, name = path.rpartition('/')
        kind = inside.get(parent) if path else None
        if kind is None and path in caches:
            kind = ('cache', path)
        if kind is None and path and is_run(name, files_in[path], folders_in[path]):
            runs.add(path)
            kind = ('run', path)
        if kind is None:
            found, project = cache_folders(files_in[path], folders_in[path])
            projects += project
            caches.update(folders_in[path][child] for child in found)
        inside[path] = kind
    run_total, cache_total = [0, 0], [0, 0]
    versions = {}
    programs = Counter()
    stages = Stages(edition)
    units = [None] + [{} for _ in range(LEVELS)]
    for entry, (key, category, role) in zip(entries, described, strict=True):
        parent, _, name = entry.rel.rpartition('/')
        kind = inside.get(parent)
        entry.belongs, entry.program = kind and kind[0], None
        if kind:
            slot = run_total if kind[0] == 'run' else cache_total
            slot[0] += 1
            slot[1] += entry.size
        lowered = name.lower()
        match = None if entry.credential else _CREO.fullmatch(lowered)
        if match:
            versions.setdefault((parent, match.group(1)), []).append((int(match.group(2)), entry.size))
        if key in ('prt', 'asm') and not entry.credential:
            head = head_of(entry)
            entry.program = 'unread' if head is None else cad_program(head)
            programs[entry.program] += 1
        # What an engine rebuilds says nothing about the stage of the work.
        parts = entry.rel.split('/')
        found = 0
        if not (kind and kind[0] == 'cache') and not entry.credential:
            found = stages.of_type(key, category, role)
            marks = [stages.of_name(part) for part in parts[:-1]]
            marks.append(stages.of_name(_stem(name)))
        else:
            marks = [0] * len(parts)
        depth = len(parts) - 1
        for i in range(depth, 0, -1):
            found |= marks[i]
            if i <= LEVELS:
                path = '/'.join(parts[:i])
                units[i][path] = units[i].get(path, 0) | found
    older = [row for rows in versions.values() for row in sorted(rows)[:-1]]
    levels = []
    size = len(stages.keys)
    for level in range(1, LEVELS + 1):
        rows = units[level]
        if not rows:
            break
        spread = Counter(bits.bit_count() for bits in rows.values())
        levels.append(dict(level=level, folders=len(rows),
                           stages=[sum(1 for bits in rows.values() if bits >> i & 1) for i in range(size)],
                           spread=[spread[k] for k in range(size + 1)]))
    return dict(
        runs=dict(folders=len(runs), files=run_total[0], bytes=run_total[1]),
        caches=dict(projects=projects, folders=len(caches), files=cache_total[0], bytes=cache_total[1]),
        versions=dict(items=len(versions), files=sum(map(len, versions.values())), older_files=len(older),
                      older_bytes=sum(row[1] for row in older)),
        programs={k: programs[k] for k in (*PROGRAMS, 'unread')},
        stages=dict(names=list(stages.keys), levels=levels))

