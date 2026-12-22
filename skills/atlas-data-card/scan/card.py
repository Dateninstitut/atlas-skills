"""Data Card.pdf: the numbers of one scan as a plain report.

One typeface in three sizes on white pages, tables only. Every fact is there once, and the numbers are those of the inventory in
spec.json. Counts and fixed words only: no name of a file, a folder or a person."""
import json
from pathlib import Path
import time

from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase.pdfmetrics import registerFont, stringWidth
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import BaseDocTemplate, CondPageBreak, Flowable, Frame, KeepTogether, PageTemplate, Paragraph, Table, TableStyle
from xml.sax.saxutils import escape

import contents
from edition import BRAND, EDITION, TITLE
from records import require
from tables import UNKNOWN, Unit, gaps

ASSETS = Path(__file__).resolve().parent / 'assets'
REGULAR, MEDIUM = 'Inter-Regular', 'Inter-Medium'               # Inter with digits of equal width
for _name in (REGULAR, MEDIUM):
    registerFont(TTFont(_name, str(ASSETS / f'{_name}.ttf')))
LOGO = json.loads((ASSETS / 'logo.json').read_text(encoding='utf-8'))
INK, BLUE, GREY, LINE, PALE = (HexColor(BRAND['colors'][name]) for name in ('ink', 'blue', 'grey', 'line', 'pale'))

BIG, HEADING, TEXT = 28, 15, 9      # the only three sizes of text
LEADING, SPACE = 12, 3              # a row of a table is one line of text with this space above and below
PAGE_WIDTH, PAGE_HEIGHT = A4
MARGIN, TOP, BOTTOM, COVER = 48, 56, 64, 168
WIDTH = PAGE_WIDTH - 2 * MARGIN
LABEL, NUMBER = 168, 66             # widths of the columns in every table; what is left goes to the words
YEARS = 10                          # years with a row of their own; the ones before share a row


# --------------------------------------------------------------------------- numbers as text
def number(value):
    return value if isinstance(value, str) else UNKNOWN if value is None else f'{value:,}'


def month(seconds):
    return time.strftime('%b %Y', time.gmtime(seconds))


def span(first, last):
    return str(first) if first == last else f'{first} to {last}'


def share(amount, whole):
    return '<1%' if 0 < 200 * amount < whole else f'{round(100 * amount / whole)}%'


def shares(parts, whole, most=4):
    """The largest parts with their share of the whole: "German 71%, English 24%"."""
    rows = sorted(((name, amount) for name, amount in parts if amount), key=lambda row: (-row[1], row[0]))
    return ', '.join(f'{name} {share(amount, whole)}' for name, amount in rows[:most])


# --------------------------------------------------------------------------- the parts of a page
def write(canvas, x, y, words, size=TEXT, color=INK, right=False):
    """One line of text at a place. words: a text, or [(text, color)]. The larger sizes stand a little closer."""
    parts = [(words, color)] if isinstance(words, str) else words
    close = -.02 * size if size > TEXT else 0
    if right:
        x -= sum(stringWidth(part, REGULAR, size) + close * len(part) for part, _ in parts)
    canvas.saveState()
    line = canvas.beginText(x, y)
    line.setFont(REGULAR, size)
    line.setCharSpace(close)
    for part, tone in parts:
        line.setFillColor(tone)
        line.textOut(part)
    canvas.drawText(line)
    canvas.restoreState()


def rule(canvas, x, y, width, color=INK):
    canvas.setStrokeColor(color)
    canvas.setLineWidth(.8)
    canvas.line(x, y, x + width, y)


def logo(canvas, x, y, height, color):
    path, scale = canvas.beginPath(), height / LOGO['height']
    draw = {'M': path.moveTo, 'L': path.lineTo, 'C': path.curveTo}
    for step in LOGO['path'].replace('Z', ' Z').replace('M', '|M').replace('L', '|L').replace('C', '|C').split('|')[1:]:
        points = step.rstrip(' Z')
        draw[points[0]](*map(float, points[1:].split()))
        if 'Z' in step:
            path.close()
    canvas.saveState()
    canvas.translate(x, y)
    canvas.scale(scale, scale)
    canvas.setFillColor(color)
    canvas.drawPath(path, stroke=0, fill=1, fillMode=0)
    canvas.restoreState()
    return LOGO['width'] * scale


class Drawn(Flowable):
    """A part of a page that is drawn, not set: draw(canvas, height)."""
    def __init__(self, height, draw, before=0):
        super().__init__()
        self.width, self.height, self.paint, self.spaceBefore = WIDTH, height, draw, before

    def draw(self):
        self.paint(self.canv, self.height)


def cover(date):
    """The head of the first page: logo, date and title on the colour of the brand, over the full width of the page."""
    def draw(canvas, height):
        edge = height + TOP
        canvas.setFillColor(INK)
        canvas.rect(-MARGIN, edge - COVER, PAGE_WIDTH, COVER, stroke=0, fill=1)
        logo(canvas, 0, edge - 56, 17, white)
        write(canvas, WIDTH, edge - 51, date, color=PALE, right=True)
        write(canvas, 0, edge - 116, 'Data Card', BIG, white)
        write(canvas, 0, edge - 140, TITLE, HEADING, PALE)
    return Drawn(COVER - TOP + 20, draw)


def heading(position, title):
    return Drawn(26, lambda canvas, height: write(canvas, 0, height - 14, [(f'{position}  ', BLUE), (title, INK)], HEADING), before=32)


def text(value, font=REGULAR, color=INK, right=False):
    style = ParagraphStyle('card', fontName=font, fontSize=TEXT, leading=LEADING, textColor=color, alignment=2 if right else 0)
    return Paragraph(escape(str(value).encode('cp1252', 'replace').decode('cp1252')), style)


def table(columns, rows, total=None):
    """columns: (heading, width); a column as wide as NUMBER is set to the right. A table without headings holds a label and a value."""
    rest = WIDTH - sum(width or 0 for _, width in columns)
    right = [width == NUMBER for _, width in columns]

    def line(cells, font=REGULAR, plain=False):
        return [text(number(value), font, INK if plain or k == 0 or right[k] else GREY, right[k]) for k, value in enumerate(cells)]
    named = any(name for name, _ in columns)
    lines = [*([line([name for name, _ in columns], MEDIUM, True)] if named else []), *(line(row, plain=not named) for row in rows), *([line(total, MEDIUM, True)] if total else [])]
    out = Table(lines, colWidths=[width or rest for _, width in columns], repeatRows=int(named), hAlign='LEFT')
    out.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        *(('RIGHTPADDING', (k, 0), (k, -1), 8) for k, number in enumerate(right) if not number), ('TOPPADDING', (0, 0), (-1, -1), SPACE), ('BOTTOMPADDING', (0, 0), (-1, -1), SPACE),
        ('LINEBELOW', (0, 0), (-1, -1), .5, LINE), *([('LINEBELOW', (0, 0), (-1, 0), .8, INK)] if named else [('LINEABOVE', (0, 0), (-1, 0), .8, INK)]),
        *([('LINEABOVE', (0, -1), (-1, -1), .8, INK)] if total else [])]))
    out.rows = len(lines)
    return out


class Pages(Canvas):
    """The foot of every page, drawn once the number of pages is known."""
    def __init__(self, *arguments, **options):
        super().__init__(*arguments, **options)
        self.pages = []

    def showPage(self):
        self.pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        for index, state in enumerate(self.pages, 1):
            self.__dict__.update(state)
            logo(self, MARGIN, 30, 9, INK)
            write(self, PAGE_WIDTH - MARGIN, 31.5, f'{index} / {len(self.pages)}', color=GREY, right=True)
            super().showPage()
        super().save()


# --------------------------------------------------------------------------- the sections
DRAWN = '3D parts with a drawing of the same name'
LINKS = 'review', 'ticket', 'chat message'        # what a pull request can have


def key_figures(page, inventory, found, history, spec, storage, complete):
    """[label, value] of what the scan measured, in the order of a data card. A line without a value is left out."""
    have = page['Key figures']
    spans = [part for part in inventory.period if part[0] is not None]
    commits, spoken, code = history.period(inventory.scan_year), spec.get('languages') or {}, sum(row[1] for row in found.languages.values())

    def of(label, words=''):
        return number(have[label]) + words if have.get(label) else None

    def dates(name):
        found = [have[f'{word} {name}'] for word in ('First', 'Last')]
        return f' ({span(*(time.strftime("%b %Y", time.strptime(day, "%Y-%m-%d")) for day in found))})' if found[0] else ''
    lines = [
        ('Period', span(month(min(part[0] for part in spans) // 10 ** 9), month(max(part[1] for part in spans) // 10 ** 9)) if spans else UNKNOWN),
        ('Complete', 'Yes' if complete else f'No, see section {5 + inventory.several}'), ('Storage', None if inventory.several else storage[0]),
        ('Folders', number(inventory.folders)), ('Languages', shares([(row['name'], row['files']) for row in spoken.get('rows', [])], (spoken.get('total') or {}).get('files', 1))),
        ('CAD programs', shares(found.programs.items(), sum(found.programs.values()))), ('Projects', number(len(found.projects)) if found.projects else None),
        ('3D parts with a drawing', of(DRAWN, f' of {number(have["3D parts"])} ({share(have[DRAWN], have["3D parts"])})') if have.get(DRAWN) else None), ('3D parts in several revisions', of('3D parts in several revisions')),
        ('Drawing sheets', of('Drawing sheets')), ('Drawings in several revisions', of('Drawings in several revisions')), ('Lines in bills of materials', of('Lines in bills of materials')), ('Instrument runs', of('Instrument runs')),
        ('Game projects', of('Game projects') and ', '.join(f'{name} {amount:,}' for name, amount in found.engines.most_common())),
        ('Git repositories', of('Git repositories')), ('Commits', of('Commits', f' ({span(*map(month, commits))})' if commits else '')), ('People with commits', of('People with commits')),
        ('Lines of source code', of('Lines of source code')), ('Programming languages', shares(((name, row[1]) for name, row in found.languages.items()), code)), ('Test files', of('Test files')),
        ('Copyleft licence files', have['Copyleft licence files'] if code or have['Copyleft licence files'] != 'None' else None),
        ('Pull requests', of('Pull requests', dates('pull request'))), ('Pull requests with', ', '.join(f'{word} {share(some, have["Pull requests"])}' for word in LINKS if (some := have[f'Pull requests with a {word}']) is not None)),
        ('Tickets', of('Tickets', dates('ticket'))), ('Chat messages', of('Chat messages', f' in {number(have["Chat channels"])} channels' + dates('chat message'))),
        ('Customer records', of('Customer records')), ('Email messages', of('Email messages')),
        ('Files inside archives', of('Files inside archives', f' ({number(have["Files inside archives with new content"])} with new content)'))]
    return [[label, value] for label, value in lines if value]


def year_rows(inventory, history):
    """[years, unique files, bytes, commits, people]: the last years one by one, the ones before them together."""
    commits = {year: (some, people) for year, some, people in history.years(inventory.scan_year)}
    years = {year: row for year, row in inventory.unique_years.items() if row[0]}
    known = sorted({*years, *commits} - {UNKNOWN, None})
    rows = [[str(year), *years.get(year, (0, 0)), *commits.get(year, (0, 0))] for year in known[-YEARS:]]
    before = known[:-YEARS]
    if before:
        people = {person for when, person, _ in history.commits.values() if person and time.gmtime(max(when, 0)).tm_year in before}
        rows.insert(0, [span(before[0], before[-1]), *(sum(years.get(year, (0, 0))[k] for year in before) for k in (0, 1)), sum(commits.get(year, (0,))[0] for year in before), len(people)])
    if UNKNOWN in years or None in commits:
        rows.append([UNKNOWN, *years.get(UNKNOWN, (0, 0)), *commits.get(None, (0, 0))])
    return rows


def definitions(have, bought, size):
    return [[term, meaning] for term, meaning, needed in (
        ('Unique files', 'First file of each content, by SHA-256.', True),
        ('Content', f'By file type. Documents{" and standard parts" if bought else ""} by file and folder names.', True),
        ('Period, year', 'Date of the last change, UTC.', True),
        ('Drawing of a part', 'Drawing or PDF with the file name of the part.', have.get(DRAWN)),
        ('Drawing sheets', 'PDF pages and images recognised as drawings. Estimate.', have.get('Drawing sheets')),
        ('Lines in bills of materials', 'Rows with three or more filled cells in Excel and CSV files.', have.get('Lines in bills of materials')),
        ('Lines of source code', 'Lines with text, without libraries and generated files.', have['Lines of source code']),
        ('Commits', 'On branches and tags. Clones of a repository count once.', have['Commits']),
        ('Pull requests with', 'A ticket that it names. A chat message that names it or the ticket.', have['Pull requests with a ticket'] or have['Pull requests with a chat message']),
        ('Tickets, chat, records', 'From exports in the scanned folders.', any(have[key] for key in ('Pull requests', 'Tickets', 'Chat messages', 'Customer records'))),
        ('Size', f'1 {size.name} is {int(size.divisor):,} bytes.', size.divisor > 1)) if needed]


def write_card(stream, page, inventory, found, history, spec, storage, created, system_disk, complete):
    size = Unit(inventory.bytes)
    unit = 'Bytes' if size.name == 'bytes' else f'Size ({size.name})'
    sections = [
        ('Files', table([('Part', None), ('Files', NUMBER), (unit, NUMBER)],
                        [[label, files, size(amount)] for label, (files, amount) in (('Unique files', inventory.distinct), ('Duplicates', inventory.copies), ('Empty files', inventory.empty),
                                                                                     ('Files not read', inventory.unchecked))], ['All files', inventory.files, size(inventory.bytes)])),
        ('Key figures', table([('', LABEL), ('', None)], key_figures(page, inventory, found, history, spec, storage, complete)))]
    held = found.held_by_projects() if found.projects else None

    def formats(k):
        """As many formats as fit on one line, and the number of the others."""
        names = [name if name in ('no extension', 'other') else name.upper() for name in found.formats_of(k, None)]
        for most in range(4, 0, -1):
            line = ', '.join([*names[:most], *([f'{len(names) - most:,} more'] if len(names) > most else [])])
            if stringWidth(line, REGULAR, TEXT) <= WIDTH - LABEL - (3 if held else 2) * NUMBER - 8:
                break
        return line
    require(sum(row[2] for row in found.rows) == inventory.distinct[0])
    sections.append(('Unique files by content', table([('Content', LABEL), ('Formats', None), *([('Projects', NUMBER)] if held else []), ('Files', NUMBER), (unit, NUMBER)],
                                       [[label, formats(k), *([held[k]] if held else []), row[2], size(row[3])] for k, (label, row) in enumerate(zip(contents.LABELS, found.rows))])))
    years, coded = year_rows(inventory, history), bool(history.commits)
    require(sum(row[1] for row in years) == inventory.distinct[0])
    sections.append(('Unique files by year', table([('Year', None), ('Files', NUMBER), (unit, NUMBER), *([('Commits', NUMBER), ('People', NUMBER)] if coded else [])],
                                    [[year, files, size(amount), *(rest if coded else [])] for year, files, amount, *rest in years])))
    if inventory.several:
        sections.append(('All files by source', table([('Source', 52), ('Kind', None), ('Period', 150), ('Files', NUMBER), (unit, NUMBER)],
                                          [[f'Source {k}', kind, UNKNOWN if period[0] is None else span(*(month(value // 10 ** 9) for value in period)), tree.total[''][0], size(tree.total[''][1])]
                                           for k, (tree, kind, period) in enumerate(zip(inventory.trees, storage, inventory.period), 1)])))
    missing = gaps(inventory, spec['methodology']['archives'], system_disk)
    if missing:
        named = any(row[2] != 0 for row in missing)
        sections.append(('Not read or not counted', table([('Item', None), ('Counted', NUMBER), *([('Folders', NUMBER)] if named else []), ('Files', NUMBER), (unit, NUMBER)],
                                                          [[label, 'Yes' if counted else 'No', *(['' if folders == 0 else folders] if named else []), files,
                                                            UNKNOWN if amount is None else size(amount)] for label, counted, folders, files, amount in missing])))
    sections.append(('Definitions', table([('Term', LABEL), ('Meaning', None)],
                                          definitions(page['Key figures'], 'bought' in contents.ROW and found.rows[contents.ROW['bought']][2], size))))

    story, room = [cover(f'{created.day} {created.strftime("%B %Y")}')], PAGE_HEIGHT - TOP - BOTTOM
    for index, (title, part) in enumerate(sections, 1):
        parts = [heading(index, title), part]
        story += [CondPageBreak(200), *parts] if index == 2 or part.rows * (LEADING + 2 * SPACE) > room - 60 else [KeepTogether(parts)]
    document = BaseDocTemplate(stream, pagesize=A4, lang='en', title=f'Data Card, {TITLE}', author=BRAND['company'], subject='Counts of the selected files',
                               creator=f'{BRAND["product"]} scanner', producer=BRAND['company'],
                               pageTemplates=[PageTemplate(frames=[Frame(MARGIN, BOTTOM, WIDTH, room, 0, 0, 0, 0)])])
    document.build(story, canvasmaker=Pages)
