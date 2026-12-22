"""The one category each file is shown in. Every industry has a fixed list in a fixed order, its main kinds of file first.
A type that fits none of them keeps the name it has in the register and gets a row of its own before Other."""
from edition import EDITION
from measures import is_parts_list

GENERAL = ('Text document', 'Spreadsheet', 'Presentation', 'PDF', 'Email file', 'Image', 'Video', 'Audio', 'CAD and design', 'Database or data export',
           'Code', 'Archive', 'Lock / temp file', 'Other')
ORDER = {
    'general': GENERAL,
    'cad': ('CAD part', 'CAD assembly', 'Neutral / mesh 3D', '3D model / scene (DCC)', 'CAD drawing', '2D CAD (DWG/DXF)', 'CAD template / library',
            'CAM / CNC program', 'BOM / PDM record', 'PDF', 'Spreadsheet / document', 'Image', 'HDR / EXR / film frames', 'Video', 'Archive', 'Email',
            'Lock / temp files (~$)', 'Other'),
    'lab': ('Instrument and signal files', 'Imaging', 'Sequence and alignment', 'Research tables and arrays', 'Molecules and structures', *GENERAL),
    'gaming': ('Game projects and replays', '3D model / scene (DCC)', 'Textures and materials', 'Game audio banks', *GENERAL)}[EDITION]
# The table of formats lists the extensions of these categories.
FORMAT_TITLE = {'general': 'Document formats', 'cad': 'CAD / 3D formats', 'lab': 'Data formats', 'gaming': 'Game formats'}[EDITION]
FORMAT_CATEGORIES = frozenset(ORDER[:{'general': 4, 'cad': 7, 'lab': 5, 'gaming': 4}[EDITION]])

# Which column of the main kinds a category belongs to: CAD counts 3D models and drawings apart.
MAIN_OF = {name: column for name, column in zip(ORDER, {'general': (0,) * 4, 'cad': (0,) * 4 + (1,) * 2, 'lab': (0,) * 5, 'gaming': (0,) * 4}[EDITION])}

DATA = ('Database and warehouse files', 'Structured data', 'Database and structured exports', 'CRM, ERP and accounting', 'Office and enterprise exports',
        'Web and helpdesk', 'Research tables and arrays', 'Restricted formats')
DESIGN = ('CAD part', 'CAD assembly', 'Neutral / mesh 3D', '3D model / scene (DCC)', 'CAD drawing', '2D CAD (DWG/DXF)', 'CAD template / library',
          'CAM / CNC program', 'Native parts and assemblies', 'Other engineering formats', 'Electronics design', 'Simulation and analysis')
REST = ('Other', 'Other registered formats', 'Protected file')
_SAME = {name: name for name in ORDER}
if EDITION == 'cad':
    _FROM = {**dict.fromkeys(DATA, 'Database or data export'), **dict.fromkeys(('Source and notebooks', 'Build and configuration'), 'Code'),
             **dict.fromkeys(('Documents', 'Spreadsheets', 'Presentations', 'Signed documents'), 'Spreadsheet / document'),
             **dict.fromkeys(('Images and artwork', 'Textures and materials'), 'Image'), 'Email and calendar': 'Email', 'Audio and video': 'Audio',
             **dict.fromkeys(REST, 'Other'), **_SAME}
    _SUFFIX = {}
else:
    _FROM = {**dict.fromkeys(DATA, 'Database or data export'), **dict.fromkeys(DESIGN, 'CAD and design'),
             **dict.fromkeys(('Source and notebooks', 'Build and configuration'), 'Code'),
             **dict.fromkeys(('Spreadsheet / document', 'Documents', 'Signed documents'), 'Text document'),
             'Spreadsheets': 'Spreadsheet', 'Presentations': 'Presentation', 'Email': 'Email file', 'Email and calendar': 'Email file',
             **dict.fromkeys(('Images and artwork', 'HDR / EXR / film frames', 'Textures and materials'), 'Image'), 'Audio and video': 'Audio',
             'Lock / temp files (~$)': 'Lock / temp file', **dict.fromkeys(REST, 'Other'), **_SAME}
    if EDITION == 'lab':
        _FROM['Restricted formats'] = 'Instrument and signal files'         # only .spc measurements are counted there, never keys
    _SUFFIX = {**dict.fromkeys('csv tsv xls xlsx xlsm xlsb ods numbers'.split(), 'Spreadsheet'), **dict.fromkeys('ppt pptx pptm odp key'.split(), 'Presentation')}
_VIDEO = frozenset('3gp vob wmv'.split())

# A parts list is a table, a text or a PDF: only its name says what it is.
_LISTS = frozenset(['Spreadsheet / document', 'Spreadsheets', 'Documents', 'PDF', 'Structured data', 'Database and structured exports'])
_shown = {}


def shown(name, kind):
    """The category of one file; kind is what records.describe found for it."""
    form, category, _ = kind
    if EDITION == 'cad' and category in _LISTS and is_parts_list(name):
        return 'BOM / PDM record'
    found = _shown.get((form, category))
    if found is None:
        if category == 'Spreadsheet / document' and form in _SUFFIX:
            found = _SUFFIX[form]
        elif category == 'Audio and video' and form in _VIDEO:
            found = 'Video'
        else:
            found = _FROM.get(category, category)
        _shown[form, category] = found
    return found


def in_order(categories):
    """Every category of the fixed list, also without a file, then the added ones by number of files, and Other last."""
    added = sorted((name for name in categories if name not in _SAME), key=lambda name: (-categories[name][0], name))
    return [*ORDER[:-1], *added, ORDER[-1]]
