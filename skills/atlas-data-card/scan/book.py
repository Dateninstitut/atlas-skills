"""Inventory.xlsx: the inventory of spec.json as a workbook, one tab for each part.

A small streaming writer: typed cells and inline strings only, no formulas, links or macros. File and folder names never appear in the
workbook; it holds IDs, and the list of names stays in the private folder beside it."""
import math
import re
import zipfile

from edition import BRAND
from records import require
import tables

ROW_LIMIT = 1_048_575               # data rows per sheet: Excel's 1,048,576 rows less the header
XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
SPREADSHEET = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
RELATION = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.'
STYLE = {name: i for i, name in enumerate(('text', 'head', 'headRight', 'integer', 'decimal', 'date', 'year', 'block', 'right', 'tiny'))}
NUMBERS = ('integer', 'decimal', 'date', 'year')
INK = BRAND['colors']['ink'].lstrip('#')
# (font, number format, horizontal, vertical, wrap, border). Header rows: bold dark text on white with a thin rule below.
_FORMATS = [(0, 49, 'left', 'top', 0, 0), (2, 0, 'left', 'bottom', 1, 1), (2, 0, 'right', 'bottom', 1, 1), (0, 3, 'right', 'top', 0, 0), (0, 165, 'right', 'top', 0, 0),
            (0, 164, 'right', 'top', 0, 0), (0, 1, 'right', 'top', 0, 0), (1, 0, 'left', 'bottom', 0, 0), (0, 0, 'right', 'top', 0, 0), (0, 166, 'right', 'top', 0, 0)]
QUOTED = len(_FORMATS)              # every style has a twin for text that starts like a formula: it stays text when edited
_CONTROL = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff\ud800-\udfff]')
_ESCAPE = re.compile(r'_x([0-9a-fA-F]{4})_')
_FORMULA = re.compile(r'[\s\u200b-\u200f\u2060\ufeff]*[=+\-@\t\r\n]')
_NUMBER = re.compile(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)')


def mask(value):
    text = _ESCAPE.sub(r'_x005F_x\1_', _CONTROL.sub('', str(value)))
    return text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')


def letters(n):
    return (letters(n // 26 - 1) if n >= 26 else '') + chr(65 + n % 26)


def _styles():
    def font(size, color, bold=False):
        return (f'<font>{"<b/>" if bold else ""}<sz val="{size}"/><color rgb="FF{color}"/><name val="Arial"/><family val="2"/></font>')

    def xf(row, quote):
        face, number, horizontal, vertical, wrap, border = row
        return (f'<xf numFmtId="{number}" fontId="{face}" fillId="0" borderId="{border}" xfId="0" applyFont="1" applyBorder="1" '
                f'applyNumberFormat="1" applyAlignment="1"{" quotePrefix=" + chr(34) + "1" + chr(34) if quote else ""}>'
                f'<alignment horizontal="{horizontal}" vertical="{vertical}"{" indent=" + chr(34) + "1" + chr(34) if horizontal == "right" else ""}'
                f'{" wrapText=" + chr(34) + "1" + chr(34) if wrap else ""}/></xf>')
    formats = ''.join(xf(row, quote) for quote in (False, True) for row in _FORMATS)
    return (f'{XML}<styleSheet xmlns="{SPREADSHEET}"><numFmts count="3"><numFmt numFmtId="164" formatCode="yyyy-mm-dd hh:mm:ss"/>'
            '<numFmt numFmtId="165" formatCode="#,##0.000"/><numFmt numFmtId="166" formatCode="&quot;&lt;0.001&quot;"/></numFmts>'
            f'<fonts count="3">{font(10, INK)}{font(14, INK)}{font(10, INK, True)}</fonts>'
            '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
            '<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border><border><left/><right/><top/>'
            f'<bottom style="thin"><color rgb="FF{INK}"/></bottom><diagonal/></border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            f'<cellXfs count="{2 * len(_FORMATS)}">{formats}</cellXfs>'
            '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')


def text_cell(at, value, style):
    text = _CONTROL.sub('', str(value))
    require(len(text) <= 32767)
    if not _NUMBER.fullmatch(text) and _FORMULA.match(text):
        style += QUOTED
    return f'<c r="{at}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{mask(text)}</t></is></c>'


def cell(at, value, kind):
    if value is None or value == '':
        return text_cell(at, tables.UNKNOWN, STYLE['right']) if kind == 'year' else ''
    if isinstance(value, (int, float)):
        style = 'decimal' if isinstance(value, float) and kind not in ('date', 'year') else kind if kind in NUMBERS else 'integer'
        if abs(value) >= 10 ** 15:                              # beyond the digits a spreadsheet keeps
            return text_cell(at, format(value, ','), STYLE['right'])
        if style == 'decimal' and 0 < value < .001:             # the cell keeps the exact value
            style = 'tiny'
        return f'<c r="{at}" s="{STYLE[style]}"><v>{value!r}</v></c>'
    return text_cell(at, value, STYLE['right' if kind in NUMBERS else 'text'])


def lines(value, width):
    """The wrapped lines of a heading, for the height of its row."""
    return max(1, math.ceil(len(str(value)) / max(6, (width - 1.5) * 1.05)))


class Sheet:
    """One tab. A list has one frozen header row with a filter; a page of blocks has a title and a header row for each block."""
    def __init__(self, book, name, widths, kinds, listed=True, first=False):
        self.book, self.name, self.listed, self.widths, self.kinds = book, name, listed, widths, kinds
        self.at = [letters(i) for i in range(len(widths))]
        self.count = 0
        self.stream = book.open(name, listed)
        pane = ('<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/><selection pane="bottomLeft" activeCell="A2" sqref="A2"/>'
                if listed else '')
        self.parts = [f'{XML}<worksheet xmlns="{SPREADSHEET}" xmlns:r="{RELATION}"><sheetPr><pageSetUpPr fitToPage="1"/></sheetPr><sheetViews>'
                      f'<sheetView workbookViewId="0"{" tabSelected=" + chr(34) + "1" + chr(34) if first else ""}'
                      f'{"" if listed else " showGridLines=" + chr(34) + "0" + chr(34)}>{pane}</sheetView></sheetViews><sheetFormatPr defaultRowHeight="15"/><cols>'
                      + ''.join(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>' for i, w in enumerate(widths, 1)) + '</cols><sheetData>']

    def _put(self, cells, height=None):
        self.parts.append(f'<row r="{self.count}"{f" ht={chr(34)}{height}{chr(34)} customHeight={chr(34)}1{chr(34)}" if height else ""}>{cells}</row>')
        if len(self.parts) >= 2000:
            self._send()

    def _send(self):
        self.stream.write(''.join(self.parts).encode('utf-8'))
        self.parts = []

    def head(self, values, kinds=None):
        self.count += 1
        kinds = kinds or self.kinds
        self._put(''.join(text_cell(f'{at}{self.count}', value, STYLE['headRight' if kind in NUMBERS else 'head']) for at, value, kind in zip(self.at, values, kinds)),
                  max(20, max(lines(value, width) for value, width in zip(values, self.widths)) * 13 + 7))

    def title(self, text):
        self.count += 1 + (self.count > 0)
        self._put(text_cell(f'A{self.count}', text, STYLE['block']), 26)

    def row(self, values, kinds=None):
        self.count += 1
        number = self.count
        self._put(''.join([cell(f'{at}{number}', value, kind) for at, value, kind in zip(self.at, values, kinds or self.kinds)]))

    def finish(self):
        marked = [at for at, kind in zip(self.at, self.kinds) if kind not in NUMBERS] if self.listed else self.at
        self.parts.append('</sheetData>')
        if self.listed and self.count > 1:
            self.parts.append(f'<autoFilter ref="A1:{self.at[-1]}{self.count}"/>')
        self.parts.append('<pageMargins left="0.4" right="0.4" top="0.6" bottom="0.6" header="0.3" footer="0.3"/>'
                          '<pageSetup orientation="landscape" paperSize="9" fitToWidth="1" fitToHeight="0"/>'
                          f'<headerFooter><oddHeader>&amp;L{mask(BRAND["company"])}&amp;R{mask(self.name)}, {mask(self.book.date)}</oddHeader>'
                          '<oddFooter>&amp;LFile inventory&amp;RPage &amp;P of &amp;N</oddFooter></headerFooter>')
        if marked and self.count:
            self.parts.append('<ignoredErrors><ignoredError sqref="' + ' '.join(f'{at}1:{at}{self.count}' for at in marked) +
                              '" numberStoredAsText="1"/></ignoredErrors>')
        self.parts.append('</worksheet>')
        self._send()
        self.stream.close()


class Book:
    def __init__(self, stream, names, date):
        self.zip, self.names, self.date, self.opened, self.lists = zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED), names, date, [], []
        kinds = [('workbook.xml', 'sheet.main'), ('styles.xml', 'styles')] + [(f'worksheets/sheet{i}.xml', 'worksheet') for i in range(1, len(names) + 1)]
        self._add('[Content_Types].xml', f'{XML}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                  '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                  + ''.join(f'<Override PartName="/xl/{part}" ContentType="{TYPE}{kind}+xml"/>' for part, kind in kinds) + '</Types>')

    def _info(self, name):
        info = zipfile.ZipInfo(name, (2000, 1, 1, 0, 0, 0))     # one member time for all, so equal scans give equal workbooks
        info.compress_type = zipfile.ZIP_DEFLATED
        return info

    def _add(self, name, text):
        self.zip.writestr(self._info(name), text.encode('utf-8'))

    def open(self, name, listed):
        require(len(self.opened) < len(self.names) and self.names[len(self.opened)] == name and len(name) <= 31)
        self.opened.append(name)
        self.lists.append(listed)
        return self.zip.open(self._info(f'xl/worksheets/sheet{len(self.opened)}.xml'), 'w', force_zip64=True)

    def close(self):
        require(self.opened == self.names)

        def links(items):
            return (f'{XML}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
                    ''.join(f'<Relationship Id="rId{i}" Type="{RELATION}/{kind}" Target="{target}"/>' for i, (kind, target) in enumerate(items, 1)) + '</Relationships>')
        self._add('_rels/.rels', links([('officeDocument', 'xl/workbook.xml')]))
        self._add('xl/_rels/workbook.xml.rels', links([('worksheet', f'worksheets/sheet{i}.xml') for i in range(1, len(self.names) + 1)] + [('styles', 'styles.xml')]))
        sheets = ''.join(f'<sheet name="{mask(name)}" sheetId="{i}" r:id="rId{i}"/>' for i, name in enumerate(self.names, 1))
        titles = ''.join(f'<definedName name="_xlnm.Print_Titles" localSheetId="{i}">&apos;{mask(name)}&apos;!$1:$1</definedName>'
                         for i, (name, listed) in enumerate(zip(self.names, self.lists)) if listed)
        self._add('xl/workbook.xml', f'{XML}<workbook xmlns="{SPREADSHEET}" xmlns:r="{RELATION}"><bookViews><workbookView activeTab="0"/></bookViews>'
                  f'<sheets>{sheets}</sheets><definedNames>{titles}</definedNames></workbook>')
        self._add('xl/styles.xml', _styles())
        self.zip.close()


# --------------------------------------------------------------------------- the tabs
TEXTS = frozenset(['Source', 'Source and unit', 'Period', 'Content', 'Formats', 'Category', 'Extension', 'Folder', 'Item', 'Counted', 'Language', 'Main language', 'Program', 'Engine', 'File ID',
                   'Top-level folder', 'Folder ID', 'Folder ID (incl. subfolders)', 'Ext', 'Status', 'Duplicate of', 'Project ID'])
WIDTHS = {'Top-level folder': 24, 'Folder ID': 30, 'Folder ID (incl. subfolders)': 34, 'Category': 30, 'Content': 38, 'Modified (UTC)': 21, 'Size (bytes)': 17, 'Ext': 12, 'Depth': 10}


def kind_of(heading):
    return ('text' if heading in TEXTS else 'decimal' if heading.endswith('(GB)') else 'date' if heading.startswith('Modified') else 'year' if heading in ('Last-modified year', 'Year')
            else 'integer')


def excel_time(nanoseconds):
    return nanoseconds // 10 ** 9 / 86400 + 25569


def write_book(stream, page, inventory, found, created, on_rows=None, limit=ROW_LIMIT):
    parts = tables.lists(inventory, found, excel_time)
    names = {name: [name if k == 0 else f'{name} {k + 1}' for k in range(max(1, math.ceil(rows / limit)))] for name, _, _, rows in parts}
    book = Book(stream, ['File inventory', *(name for some in names.values() for name in some)], created.strftime('%Y-%m-%d'))
    first = Sheet(book, 'File inventory', [46, *[18] * max(len(value.get('columns', '12')) for value in page.values())], None, listed=False, first=True)
    for title, value in page.items():
        first.title(title)
        if 'columns' in value:
            kinds = [kind_of(name) for name in value['columns']]
            first.head(value['columns'], kinds)
            for row in value['rows']:
                first.row(row, kinds)
        else:
            for label, item in value.items():
                if item is not None:
                    first.row([label, item], ['text', 'text' if title == 'Crawl' else 'integer'])
    first.finish()
    for name, columns, rows, expected in parts:
        written = 0
        for tab in names[name]:                                 # a list goes on in a second tab at the row limit of Excel
            sheet = Sheet(book, tab, [WIDTHS.get(column, 16) for column in columns], [kind_of(column) for column in columns])
            sheet.head(columns)
            for row in rows:
                sheet.row(row)
                written += 1
                if written % 5000 == 0 and on_rows:
                    on_rows(5000)
                if written % limit == 0:
                    break
            sheet.finish()
        require(written == expected and next(rows, None) is None)
    book.close()
