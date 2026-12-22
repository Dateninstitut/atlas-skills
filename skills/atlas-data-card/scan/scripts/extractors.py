# Changed for Atlas from TGDC's data card skill 1.6.0. See NOTICE.txt.
"""Bounded local parsers. Returned _text is transient and must never be serialized.

A processed row is a data record: CSV/XLSX exclude the first non-empty header
row; JSON objects count as one record, arrays as one per element, JSONL as one
per nonblank line. Worksheet dimensions are metadata, never observed totals.
"""
import csv
from contextlib import contextmanager
import hashlib
import io
import json
import re
import unicodedata
import zipfile
from datetime import timezone
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from xml.etree import ElementTree

DEFAULT_LIMITS = {
    'max_sample_files': 1000,
    'max_file_bytes': 50 * 1024 * 1024, 'max_pages': 50,
    'max_rows': 10000, 'max_characters': 200000,
    'parser_seconds': 15.0, 'max_expanded_bytes': 200 * 1024 * 1024,
    'max_cells': 200000, 'max_json_nodes': 200000,
}
SUPPORTED = frozenset({'pdf', 'docx', 'xlsx', 'csv', 'tsv', 'json', 'jsonl', 'eml', 'txt', 'md'})

# Column names that point to personal data, matched in the header row of a table. Only these fixed labels and counts leave
# the parser; header strings and cell values never do. A coded identifier (subject_id, sample_id, patient_id) is not
# personal data in this sense and matches nothing. Each label has terms that count on their own, which may follow up to two
# qualifying words (customer email, home phone), and ambiguous words that count only beside such a term in the same header
# row: 'name' in a parts list is a part name, 'national insurance' in a payroll export is an amount, 'device id' in sensor
# data is a sensor.
PERSONAL_LABELS = ('Person name', 'Date of birth', 'Email address', 'Phone number', 'Postal address', 'National or health ID',
                   'Account or card number', 'IP or device ID')
_NO = r'(?:number|no|nr|num|id)'
_PERSONAL_TERMS = (     # label, terms that count alone, terms that count only beside another
    ('Email address',
     r'e ?mail(?: address(?:es)?| addr| id)?|e ?mails|mail (?:address|id)|e ?mail ?adresse|mailadresse'
     r'|correo electronico|courriel|e ?post ?adresse',
     r'correo'),
    ('IP or device ID',
     r'ip (?:address|addr)|ipv ?[46](?: address)?|(?:client|remote|source|src|destination|dest|dst|public|user) ip'
     r'(?: address)?|remote addr(?:ess)?|mac address|imei|imsi|udid|idfa|idfv|gaid|aaid|advertising id|android id',
     r'ip|device (?:id|identifier|serial(?: number)?|uuid)|hardware id|hwid|machine id'),
    ('National or health ID',
     r'nhs %(no)s|chi (?:number|no)|ihi(?: number)?|national (?:id|identity|identification)(?: (?:number|no|nr|card))?'
     r'|national (?:insurance|health) %(no)s|ni (?:number|no)|ssn|social (?:security|insurance) (?:number|no|nr)'
     r'|sin (?:number|no)|passport %(no)s|health (?:card|id)(?: (?:number|no|nr))?|health (?:insurance|plan|service) %(no)s'
     r'|insured (?:number|id)|insured s id(?: number)?|medicare %(no)s|medicaid %(no)s|medical record (?:number|no)'
     r'|hospital (?:number|no)|versicherten ?nummer|krankenversicherungs ?nummer|sozialversicherungs ?nummer'
     r'|steuer ?id|steuer ?identifikationsnummer|aadhaar(?: (?:number|no))?|personnummer|codice fiscale|curp|cpf|pesel'
     r'|(?:driving|drivers?|driver s) licen[cs]e (?:number|no|nr)|(?:id|identity) card (?:number|no|nr)'
     r'|identity (?:number|no)|personal id(?:entification)? (?:number|no)' % {'no': _NO},
     r'nhs|nino|mrn|bsn|nif|medicare|medicaid|passport|medical record|insurance %(no)s|versicherungs ?nummer'
     r'|tax (?:id|identification|file|reference)(?: (?:number|no))?|tin (?:number|no)|steuer ?nummer'
     r'|(?:driving|drivers?|driver s) licen[cs]e|(?:id|identity) card' % {'no': _NO}),
    ('Account or card number',
     r'iban|bank account(?: (?:number|no|nr))?|sort code|routing (?:number|no)|aba (?:number|routing)'
     r'|(?:credit|debit|payment) card(?: (?:number|no|nr))?|cvv ?2?|cvc ?2?|kontonummer|rekeningnummer|numero de cuenta',
     r'(?:card|account|acct|cc|pan) (?:number|no|nr)'),
    ('Date of birth',
     r'date of birth|birth ?date|birthday|d ?o ?b|year of birth|birth year|born on|geburtsdatum|geburtstag'
     r'|fecha (?:de )?nacimiento|date de naissance|data di nascita|geboortedatum',
     None),
    ('Phone number',
     r'(?:tele)?phone(?: (?:number|no|nr|num))?|tel(?: (?:no|nr|number))?|telefon(?:o|e)?(?: ?nummer| number| no)?'
     r'|mobile (?:phone|number|no|nr|tel)|mobil ?nummer|cell ?phone(?: number)?|cell (?:number|no)|fax (?:number|no|nr)'
     r'|handy ?nummer|rufnummer|gsm (?:number|no)',
     r'mobile|fax'),
    ('Postal address',
     r'(?:postal|street|home|mailing|billing|shipping|delivery|residential|correspondence|permanent|current|private|business'
     r'|work) address(?:es)?(?: line)?|address line|street (?:address|name|no|number|nr)|post ?code|postal ?code|zip ?code'
     r'|adresse|anschrift|strasse|direccion|indirizzo|plz|code postal|codigo postal',
     r'address(?:es)?|addr|street|zip'),
    ('Person name',
     r'(?:first|last|given|family|middle|maiden|full|sur|fore|christian|birth) ?names?|(?:patient|employee|staff|person'
     r'|contact|member|applicant|candidate|guardian|parent|mother|father|spouse|kin|beneficiary|cardholder|card holder'
     r'|student|pupil|passenger|guest|visitor|donor|resident|caller|signatory|subscriber|participant|respondent|insured'
     r'|policyholder|policy holder|claimant|worker|teacher|doctor|nurse) names?|firstname|lastname|fullname|givenname'
     r'|familyname|vorname|nachname|apellidos?|nombre completo|prenom|nom de famille|cognome|achternaam|voornaam',
     r'names?|nombre|nom|(?:customer|client|sender|recipient|subject|tenant|account holder) names?'),
)
_PERSONAL = [(label, re.compile(r'(?:[a-z0-9]+ ){0,2}(?:%s)(?: \d{1,2})?' % sure),
              re.compile(r'(?:%s)(?: \d{1,2})?' % bare) if bare else None)
             for label, sure, bare in _PERSONAL_TERMS]


def _header_words(value):
    """A header cell as lower-case ASCII words: accents removed, camelCase, digits and separators split."""
    text = ''.join(c for c in unicodedata.normalize('NFKD', str(value)) if not unicodedata.combining(c))
    text = re.sub(r'(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])', ' ', text)
    return ' '.join(re.findall(r'[a-z0-9]+', text.casefold()))


def personal_columns(cells):
    """{label: columns} for one header row; empty when nothing in the row is a personal-data column."""
    cells = [cell for cell in cells if cell is not None]
    if len(cells) == 1 and isinstance(cells[0], str):
        cells = re.split(r'[;|\t]', cells[0])            # a header written with another delimiter is one cell
    sure, bare = {}, {}
    for cell in cells[:4096]:
        words = _header_words(cell)
        if not words or len(words) > 64:
            continue
        for label, strong, weak in _PERSONAL:
            if strong.fullmatch(words):
                sure[label] = sure.get(label, 0) + 1
                break
            if weak is not None and weak.fullmatch(words):
                bare[label] = bare.get(label, 0) + 1
                break
    if not sure:
        return {}
    return {label: sure.get(label, 0) + bare.get(label, 0) for label in PERSONAL_LABELS if sure.get(label) or bare.get(label)}


class ParseLimit(Exception):
    pass


class TextSample:
    def __init__(self, limit):
        self.limit = limit
        self.parts = []
        self.length = 0
        self.capped = False
        self.json_nodes = 0

    def add(self, text):
        if text is None or text == '':
            return
        text = str(text)
        available = self.limit - self.length
        if self.parts and available > 0:
            self.parts.append('\n'); self.length += 1; available -= 1
        self.parts.append(text[:max(0, available)])
        self.length += min(len(text), max(0, available))
        self.capped |= len(text) > available

    def finish(self, result):
        text = ''.join(self.parts)
        result.update(_text=text, characters=len(text), words=len(re.findall(r'\b\w+\b', text)),
                      has_extracted_text=bool(text.strip()))
        if self.capped and result['status'] == 'ok':
            result['status'] = 'capped'
        result['text_complete'] = result['status'] == 'ok'
        return result


def empty_result(status='ok'):
    return {'status': status, 'characters': 0, 'words': 0, 'rows_processed': 0,
            'rows_total': None, 'pages_processed': 0, 'pages_total': None,
            'no_text_pages': 0, 'content_date': None, 'text_complete': False}


def decode_text(data, table=False):
    """Text of a file. A table may also be in the encoding of Windows: Excel saves a CSV that way unless it is told otherwise."""
    if data.startswith((b'\xff\xfe', b'\xfe\xff')):
        text = data.decode('utf-16')
    else:
        try:
            text = data.decode('utf-8-sig')
        except UnicodeDecodeError:
            if not table:
                raise
            text = data.decode('cp1252', errors='replace')
    controls = sum(ord(character) < 32 and character not in '\n\r\t\f' for character in text)
    if '\x00' in text or controls > max(1, len(text) // 100):
        raise ValueError('binary content')
    return text


def table_delimiter(text, extension):
    """A tab, a comma, or the semicolon that Excel writes in countries with a decimal comma."""
    if extension == 'tsv':
        return '\t'
    heading = re.search(r'\S[^\r\n]*', text)
    return ';' if heading and ';' in heading.group() and ',' not in heading.group() else ','


def checked_zip(data, limits):
    archive = zipfile.ZipFile(io.BytesIO(data))
    entries = archive.infolist()
    if any(entry.flag_bits & 1 for entry in entries):
        archive.close(); raise PermissionError('encrypted archive')
    if sum(entry.file_size for entry in entries) > limits['max_expanded_bytes']:
        archive.close(); raise ParseLimit('expanded archive cap')
    return archive


def json_text(value, sample, limits):
    # Iterative traversal bounds recursion and number of visited values.
    stack = [value]
    while stack and not sample.capped:
        item = stack.pop(); sample.json_nodes += 1
        if sample.json_nodes > limits['max_json_nodes']:
            sample.capped = True; break
        if isinstance(item, dict):
            stack.extend(reversed(list(item.values())))
        elif isinstance(item, list):
            stack.extend(reversed(item))
        elif item is not None:
            sample.add(item)


class HTMLText(HTMLParser):
    def __init__(self, sample):
        super().__init__(convert_charrefs=True)
        self.sample = sample
        self.ignore = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.ignore += 1

    def handle_endtag(self, tag):
        if tag in ('script', 'style') and self.ignore:
            self.ignore -= 1

    def handle_data(self, data):
        if not self.ignore:
            self.sample.add(data.strip())


@contextmanager
def pdf_expansion_bounds(maximum):
    """Use pinned pypdf decoder limits and a cumulative compressed-stream budget."""
    from pypdf import apply_configuration, get_configuration
    from pypdf.errors import LimitReachedError
    from pypdf.generic import EncodedStreamObject
    names = ('zlib_maximum_output_length', 'lzw_maximum_output_length',
             'run_length_maximum_output_length', 'jbig2_maximum_output_length',
             'array_based_stream_maximum_output_length', 'maximum_declared_stream_length',
             'brotli_maximum_output_length')
    config = get_configuration()
    bounds = {name: min(getattr(config, name), maximum) if getattr(config, name) else maximum
              for name in names}
    original = EncodedStreamObject.get_data
    decoded_ids = set(); expanded = 0

    def bounded_data(stream):
        nonlocal expanded
        data = original(stream)
        if id(stream) not in decoded_ids:
            expanded += len(data); decoded_ids.add(id(stream))
        if expanded > maximum:
            raise ParseLimit('PDF expansion cap')
        return data

    try:
        EncodedStreamObject.get_data = bounded_data
        with apply_configuration(disable_legacy_handling=True, **bounds):
            yield
    except LimitReachedError as error:
        raise ParseLimit('PDF expansion cap') from error
    finally:
        EncodedStreamObject.get_data = original


def extract(extension, data, limits=None):
    """Parse bytes only. Errors are fixed status codes, never source diagnostics."""
    limits = {**DEFAULT_LIMITS, **(limits or {})}
    extension = extension.lower().lstrip('.')
    result = empty_result()
    sample = TextSample(limits['max_characters'])
    if extension not in SUPPORTED:
        return empty_result('unsupported')
    if not data:
        return empty_result('empty')
    if len(data) > limits['max_file_bytes']:
        return empty_result('size_cap')
    try:
        if extension in ('txt', 'md', 'csv', 'tsv', 'json', 'jsonl'):
            try:
                text = decode_text(data, table=extension in ('csv', 'tsv'))
            except (UnicodeError, ValueError):
                return empty_result('binary')
            if extension in ('txt', 'md'):
                sample.add(text)
            elif extension in ('csv', 'tsv'):
                csv.field_size_limit(limits['max_file_bytes'])
                reader = csv.reader(io.StringIO(text, newline=''), delimiter=table_delimiter(text, extension), strict=True)
                header = next((row for row in reader if row), None)
                if header is not None:
                    result['personal_columns'] = personal_columns(header)
                cells = 0
                for row in reader:
                    if not row:
                        continue
                    if result['rows_processed'] >= limits['max_rows'] or cells + len(row) > limits['max_cells']:
                        result['status'] = 'capped'; break
                    result['rows_processed'] += 1; cells += len(row)
                    for cell in row:
                        sample.add(cell)
                if result['status'] == 'ok':
                    result['rows_total'] = result['rows_processed']
                result['header_present'] = header is not None
            elif extension == 'json':
                value = json.loads(text)
                rows = value if isinstance(value, list) else [value]
                result['rows_total'] = len(rows)
                result['rows_processed'] = min(len(rows), limits['max_rows'])
                if len(rows) > limits['max_rows']:
                    result['status'] = 'capped'
                for row in rows[:limits['max_rows']]:
                    json_text(row, sample, limits)
            else:
                for line in io.StringIO(text):
                    if not line.strip():
                        continue
                    if result['rows_processed'] >= limits['max_rows']:
                        result['status'] = 'capped'; break
                    value = json.loads(line)
                    result['rows_processed'] += 1
                    json_text(value, sample, limits)
                if result['status'] == 'ok':
                    result['rows_total'] = result['rows_processed']
        elif extension == 'pdf':
            from pypdf import PdfReader
            with pdf_expansion_bounds(limits['max_expanded_bytes']):
                reader = PdfReader(io.BytesIO(data), strict=False)     # real files repeat dictionary keys; bounds and deadlines still apply
                if reader.is_encrypted:
                    return empty_result('encrypted')
                result['pages_total'] = len(reader.pages)
                result['pages_processed'] = min(result['pages_total'], limits['max_pages'])
                if result['pages_total'] > limits['max_pages']:
                    result['status'] = 'capped'
                for index in range(result['pages_processed']):
                    text = reader.pages[index].extract_text() or ''
                    result['no_text_pages'] += not bool(text.strip())
                    sample.add(text)
        elif extension == 'docx':
            with checked_zip(data, limits) as archive:
                raw = archive.read('word/document.xml')
                if b'<!DOCTYPE' in raw or b'<!ENTITY' in raw:
                    raise ValueError('unsafe XML')
                root = ElementTree.fromstring(raw)
                for node in root.iter('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t'):
                    sample.add(node.text or '')
                    if sample.capped:
                        break
            result['parts_processed'] = ['main_document']
        elif extension == 'xlsx':
            with checked_zip(data, limits):
                pass
            from openpyxl import load_workbook
            workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
            result['sheet_dimensions'] = []
            result['sheet_count'] = len(workbook.worksheets)
            scanned = cells = 0
            found = {}
            from openpyxl.worksheet._reader import WorkSheetParser
            row_tag = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}row'
            cell_tag = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}c'
            try:
                for sheet in workbook.worksheets:
                    result['sheet_dimensions'].append({'declared_max_row': sheet.max_row, 'declared_max_column': sheet.max_column})
                    header = False
                    header_cells = []
                    row_nonempty = False
                    # Reuse pinned openpyxl value decoding but stream actual XML cells,
                    # never a grid generated or truncated from worksheet dimensions.
                    with sheet._get_source() as source:
                        decoder = WorkSheetParser(source, sheet._shared_strings, data_only=True,
                            epoch=workbook.epoch, date_formats=workbook._date_formats,
                            timedelta_formats=workbook._timedelta_formats)
                        for event, node in ElementTree.iterparse(source, events=('start', 'end')):
                            if event == 'start' and node.tag == row_tag:
                                if scanned >= limits['max_rows'] + len(workbook.worksheets) or (header and result['rows_processed'] >= limits['max_rows']):
                                    result['status'] = 'capped'; break
                                scanned += 1
                                decoder.row_counter = int(node.get('r', decoder.row_counter + 1))
                                decoder.col_counter = 0
                                row_nonempty = False
                            elif event == 'end' and node.tag == cell_tag:
                                if cells >= limits['max_cells']:
                                    result['status'] = 'capped'; break
                                cells += 1
                                value = decoder.parse_cell(node)['value']
                                row_nonempty |= value is not None
                                if header and value is not None:
                                    sample.add(value)
                                elif value is not None:
                                    header_cells.append(value)
                                node.clear()
                            elif event == 'end' and node.tag == row_tag:
                                if row_nonempty:
                                    if not header:
                                        header = True
                                        for label, columns in personal_columns(header_cells).items():
                                            found[label] = found.get(label, 0) + columns
                                        header_cells = []
                                    else:
                                        result['rows_processed'] += 1
                                node.clear()
                    if result['status'] == 'capped':
                        break
                if result['status'] == 'ok':
                    result['rows_total'] = result['rows_processed']
                result['personal_columns'] = {label: found[label] for label in PERSONAL_LABELS if label in found}
            finally:
                workbook.close()
            result['physical_rows_examined'] = scanned
            result['cells_examined'] = cells
        elif extension == 'eml':
            message = BytesParser(policy=policy.default).parsebytes(data)
            if message.defects:
                raise ValueError('malformed email')
            if message.get('Date'):
                try:
                    date = parsedate_to_datetime(message['Date'])
                    if date.tzinfo is not None:
                        result['content_date'] = date.astimezone(timezone.utc).isoformat()
                except (TypeError, ValueError, OverflowError):
                    pass
            result['email_reference_hashes'] = sorted({hashlib.sha256(identifier.encode('utf-8')).hexdigest()
                for field in ('Message-ID', 'In-Reply-To', 'References')
                for identifier in re.findall(r'<[^<>]+>', str(message.get(field, '')))})
            # Select one body representation, avoid alternative/attachment duplication.
            body = message.get_body(preferencelist=('plain', 'html'))
            if body is not None:
                if body.defects:
                    raise ValueError('malformed email body')
                text = body.get_content()
                if body.defects:
                    raise ValueError('malformed decoded email body')
                if body.get_content_type() == 'text/html':
                    parser = HTMLText(sample); parser.feed(text); parser.close()
                else:
                    sample.add(text.strip())
            result['body_parts_processed'] = int(body is not None)
        return sample.finish(result)
    except ImportError:
        return empty_result('dependency_missing')
    except ParseLimit:
        return empty_result('decompression_cap')
    except PermissionError:
        return empty_result('encrypted')
    except Exception:
        return empty_result('malformed')
