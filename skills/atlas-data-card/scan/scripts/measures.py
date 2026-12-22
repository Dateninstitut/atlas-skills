# This file is an addition to TGDC's data card skill. See NOTICE.txt.
"""Counts inside one file while the pass reads it: lines of source code, chat messages, the records of known exports, the lines of a
bill of materials, and the name of a copyleft licence.

Only numbers leave this module, and short checksums of the identifiers of records, so that a record in two exports counts once.
Never a line, a message or a field."""
import base64
import csv
from datetime import date
import hashlib
import io
import json
import re
import time
import zipfile
import zlib

LANGUAGES = {extension: language for language, extensions in {
    'ABAP': 'abap', 'Assembly': 'a51', 'C and C++': 'c h cc cpp cxx hh hpp hxx ino', 'C#': 'cs', 'CSS': 'css scss sass less', 'Clojure': 'clj cljs', 'COBOL': 'cob cbl',
    'Dart': 'dart', 'Elixir': 'ex exs', 'Erlang': 'erl', 'Fortran': 'f f77 f90 f95 f03 f08 for', 'GDScript': 'gd', 'Go': 'go', 'Groovy': 'groovy gradle', 'Haskell': 'hs',
    'Java': 'java', 'JavaScript': 'js jsx mjs cjs', 'Julia': 'jl', 'Kotlin': 'kt kts', 'Lua': 'lua', 'MATLAB': 'm', 'Objective-C': 'mm', 'PHP': 'php', 'Pascal': 'pas dpr',
    'Perl': 'pl pm', 'PowerShell': 'ps1 psm1', 'Python': 'py pyw', 'R': 'r', 'Ruby': 'rb', 'Rust': 'rs', 'SQL': 'sql', 'Scala': 'scala',
    'Shader languages': 'hlsl hlsli glsl cg cginc shader compute ush gdshader wgsl metal', 'Shell': 'sh bash zsh', 'Structured Text': 'st scl awl', 'Svelte': 'svelte', 'Swift': 'swift',
    'Terraform': 'tf', 'TypeScript': 'ts tsx mts cts', 'VHDL and Verilog': 'v sv vh vhd vhdl', 'Visual Basic': 'vb vbs bas', 'Vue': 'vue'}.items() for extension in extensions.split()}
MOST_CODE = 2 * 1024 * 1024         # a larger file of code is data, or a program wrote it
MOST_TEXT = 64 * 1024 * 1024
MOST_NAMES = 300_000                # the records of a larger export are only added up
_MADE = re.compile(rb'do not (?:edit|modify)|auto-?generated|automatically generated|@generated|code generated|this file (?:is|was) generated|'
                   rb'-- mysql dump|postgresql database dump', re.I)
_DAY = re.compile(r'\d{4}-\d\d-\d\d\.json')                                  # a Slack export holds one file for each day of a channel
_WHATSAPP = re.compile(r'(?:whatsapp[ _-]?chat.*|_chat)\.txt')
_SENT = re.compile(rb'^[^\w\r\n]*\d{1,4}[./-]\d{1,2}[./-]\d{2,4},? \d{1,2}[:.]\d\d', re.M)
_LISTS = [(kind, re.compile(r'(?:.*[-_. ])?(?:' + names + r')(?:[-_ ]?\d+)?\.json')) for kind, names in (
    ('reviews', 'pull[-_ ]?request[-_ ]?reviews?|reviews'), ('pulls', 'pull[-_ ]?requests?|merge[-_ ]?requests?|pulls|prs'), ('tickets', 'issues|tickets'))]
_HOLDERS = ('issues', 'tickets', 'pull_requests', 'pullRequests', 'nodes', 'values', 'items', 'results', 'data', 'repository')      # what holds the list
_NAMES = ('html_url', 'web_url', 'url', 'node_id', 'id', 'key')
_CREATED = ('created_at', 'createdAt', 'created', 'created_on', 'creationDate')
_KEY = re.compile(r'[A-Za-z][A-Za-z0-9]{0,9}-\d{1,6}')                        # the key of a ticket: ENG-123
_MENTION = re.compile(r'https?://[^\s<>|"\')\]]+?/(?:pull|pulls|pull-requests|merge_requests|issues)/\d+|(?<![A-Za-z0-9])' + _KEY.pattern + r'(?![A-Za-z0-9])|(?<![\w/&])#\d{1,6}\b')
_PULL = re.compile(r'/(?:pull|pull-requests|merge_requests)/\d+$')
_DATES = [re.compile(pattern) for pattern in (
    r'(?P<y>\d{4})-(?P<m>\d\d)-(?P<d>\d\d)', r'(?P<d>\d\d?)\.(?P<m>\d\d?)\.(?P<y>\d{4})', r'(?P<d>\d\d?)/(?P<m>[^\W\d_]{3})/(?P<y>\d{4}|\d\d)',      # 01/Mar/23: Jira
    r'[^\W\d_]{3},? (?P<m>[^\W\d_]{3}) (?P<d>\d\d?),? (?P<y>\d{4})')]                                                                      # Wed Mar 01 2023
_MONTHS = {name: number for number, names in enumerate(('jan', 'feb', 'mar mrz m\u00e4r', 'apr', 'may mai', 'jun', 'jul', 'aug', 'sep', 'oct okt', 'nov', 'dec dez'), 1) for name in names.split()}
PARTS_LIST = re.compile(r'(?<![^\W\d_])(?:boms?|bill of materials?|parts? ?lists?|st(?:\u00fc|ue|u\u0308)cklisten?|teilelisten?|nomenclatures?|distinta(?: base)?)(?![^\W\d_])')
_LICENCE = re.compile(r'(?:un)?licen[cs]es?(?:[-_. ].*)?|copying(?:[-_. ].*)?')
_COPYLEFT = [(name, re.compile(words, re.I)) for name, words in (
    ('AGPL', rb'gnu\s+affero\s+general'), ('LGPL', rb'gnu\s+(?:lesser|library)\s+general'), ('GPL', rb'gnu\s+general'), ('MPL', rb'mozilla\s+public\s+licen'),
    ('EPL', rb'eclipse\s+public\s+licen'), ('EUPL', rb'european\s+union\s+public\s+licen'), ('CC BY-SA', rb'attribution[-\s]+share\s?alike'))]
# The columns that tell an export, its identifier first: Jira, Linear, Zendesk, ClickUp, Asana and Salesforce cases;
# HubSpot, Salesforce reports, the data export of Salesforce, and Pipedrive.
_TABLES = [(kind, columns.split('|')) for kind, exports in (
    ('tickets', ('issue key|issue type', 'issue key|issue id', 'id|team|title|status', 'ticket id|subject', 'ticket id|status', 'task id|task name', 'task id|name|assignee',
                 'id|isdeleted|casenumber')),
    ('customers', ('record id|first name', 'record id|company name', 'record id|deal name', 'account id|account name', 'contact id|first name', 'lead id|company', 'opportunity id|stage',
                   'id|isdeleted|billingcity', 'id|isdeleted|accountid|lastname', 'id|isdeleted|lastname|company', 'id|isdeleted|stagename', 'person - id', 'organization - id', 'deal - id')))
    for columns in exports]


def code_of(extension, data):
    """[language, lines with text, 1 if a person wrote them] of a source file, or None if it holds no text."""
    if data[:2] in (b'\xff\xfe', b'\xfe\xff'):
        data = data.decode('utf-16', 'replace').encode()
    if b'\0' in data[:8192]:
        return None
    lines = sum(1 for line in data.splitlines() if line.strip())
    language = LANGUAGES[extension]
    if extension == 'm' and re.search(rb'@interface|@implementation|#import', data):
        language = 'Objective-C'
    return [language, lines, int(bool(lines) and len(data) / lines <= 300 and not _MADE.search(data[:1500]))]


def day_of(text):
    """The day that a text begins with, as YYYY-MM-DD, or None. 03/04/2023 is two days, so it is none."""
    match = next(filter(None, (pattern.match(text) for pattern in _DATES)), None) if isinstance(text, str) else None
    try:
        day = match and date(int(match['y']) + (2000 if len(match['y']) == 2 else 0), _MONTHS.get(match['m'].lower()) or int(match['m']), int(match['d']))
    except ValueError:
        return None
    return day.isoformat() if day and 1990 <= day.year <= date.today().year else None


def _short(value):
    return base64.b64encode(hashlib.blake2b(str(value).encode('utf-8', 'replace'), digest_size=6).digest()).decode()


def _address(value):
    """The address of a pull request or an issue as a person sees it."""
    return re.sub(r'^https?://api\.github\.com/repos/(.+)/(pull|issue)s/(\d+)$', lambda match: f'https://github.com/{match[1]}/{"pull" if match[2] == "pull" else "issues"}/{match[3]}', str(value))


def _mentions(text, own=''):
    """The checksums of the tickets and pull requests that a text names. own: the address of the pull request it belongs to."""
    found = set()
    for word in _MENTION.findall(text):
        if word[0] == '#':              # number 12 of the same repository
            word = _PULL.sub('/issues/' + word[1:], own) if _PULL.search(own) else ''
        elif word[:4].lower() != 'http':
            word = word.upper()
        if word:
            found.add(_short(_address(word)))
    return ''.join(sorted(found))


def _name(kind, row):
    """What tells one record from another: the key of a ticket, else its address or number."""
    if kind == 'tickets':
        for field in ('identifier', 'key'):
            if isinstance(row.get(field), str) and _KEY.fullmatch(row[field]):
                return row[field].upper()
    links = row.get('links')
    if isinstance(links, dict) and isinstance(links.get('html'), dict) and links['html'].get('href'):       # Bitbucket counts anew in every repository
        return links['html']['href']
    return next((_address(row[field]) for field in _NAMES if row.get(field)), None)


def _span(days):
    days = [day for day in days if day]
    return {'span': [min(days), max(days)]} if days else {}


def _pull(row, own):
    """(the checksums of what a pull request names, whether it has a review or None if the export does not say)."""
    head, reviews = row.get('head'), row.get('reviews')
    words = (row.get('title'), row.get('body'), row.get('description'), head.get('ref') if isinstance(head, dict) else head, row.get('headRefName'), row.get('source_branch'))
    if isinstance(reviews, dict):
        reviews = reviews.get('totalCount') or reviews.get('nodes')
    known = not {'reviews', 'reviewDecision', 'review_comments'}.isdisjoint(row)
    return (_mentions('\n'.join(word for word in words if isinstance(word, str)), own),
            bool(reviews or row.get('review_comments') or row.get('reviewDecision') in ('APPROVED', 'CHANGES_REQUESTED')) if known else None)


def _records(kind, value):
    """The messages, tickets, pull requests or reviews that a JSON file lists."""
    while isinstance(value, dict):
        value = next((value[key] for key in _HOLDERS if isinstance(value.get(key), (list, dict))), None)
    rows = [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []
    if kind == 'chat':              # not the notes that somebody joined, left or renamed a channel
        rows = [row for row in rows if row.get('type') == 'message' and not str(row.get('subtype') or '').startswith(('channel_', 'group_'))]
        words = '\n'.join(row['text'] for row in rows if isinstance(row.get('text'), str) and not row.get('bot_id') and row.get('subtype') != 'bot_message')
        return {'kind': kind, 'number': len(rows), 'said': _mentions(words)}
    if kind == 'reviews':
        pulls = {_short(_address(pull)) for row in rows if isinstance(pull := row.get('pull_request') or row.get('pull_request_url'), str)}
        return {'kind': kind, 'number': len(pulls), 'reviewed': ''.join(sorted(pulls))}
    if kind == 'tickets':           # GitHub lists pull requests among the issues
        rows = [row for row in rows if row.get('pull_request') is None]
    names = [_name(kind, row) for row in rows]
    fields = [row.get('fields') if isinstance(row.get('fields'), dict) else {} for row in rows]                     # Jira
    found = {'kind': kind, 'number': len(rows), **_span(day_of(next((source[key] for source in (row, more) for key in _CREATED if source.get(key)), None)) for row, more in zip(rows, fields))}
    if None in names or len(names) > MOST_NAMES:
        return found
    found['names'] = ''.join(map(_short, names))
    if kind == 'pulls':
        about = [_pull(row, name) for row, name in zip(rows, names)]
        found['links'] = [links for links, _ in about]
        if any(reviewed is not None for _, reviewed in about):
            found['reviewed'] = ''.join(_short(name) for name, (_, reviewed) in zip(names, about) if reviewed)
    return found


def _table(stream, deadline):
    """The records of a table with the columns of a known export."""
    stream.seek(0)
    line = stream.readline(65536).decode('utf-8-sig', 'replace')
    mark = max(',;\t', key=line.count)
    heads = [re.sub(r'^record id\b.*', 'record id', ' '.join(name.lower().split())) for name in next(csv.reader([line], delimiter=mark), [])]
    kind, columns = next(((kind, columns) for kind, columns in _TABLES if set(columns) <= set(heads)), (None, None))
    if kind is None:
        return None
    csv.field_size_limit(max(csv.field_size_limit(), 16 * 1024 * 1024))
    at, number, names, days = heads.index(columns[0]), 0, [], []
    created = next((heads.index(name) for name in ('created', 'created at', 'createdat', 'created date', 'create date', 'date created') if name in heads), None)
    stream.seek(0)
    text = io.TextIOWrapper(stream, 'utf-8-sig', 'replace', newline='')
    try:
        rows = csv.reader(text, delimiter=mark)
        next(rows)
        for row in rows:
            if not any(row):
                continue
            number += 1
            if number <= MOST_NAMES:
                value = row[at].strip() if at < len(row) else ''
                names.append(_short(value.upper() if kind == 'tickets' and _KEY.fullmatch(value) else columns[-1] + value) if value else None)
            if created is not None and created < len(row) and (day := day_of(row[created])):
                days = [min(days[0], day), max(days[1], day)] if days else [day, day]
            if number % 4096 == 0 and time.monotonic() > deadline:
                return None
    finally:
        text.detach()
    return {'kind': kind, 'number': number, **_span(days), **({} if None in names or number > MOST_NAMES else {'names': ''.join(names)})}


def records_in(name, extension, stream, size, deadline):
    """{'records': {kind, number, …}} of an export: chat, tickets, pulls, reviews or customers. {} for any other file.

    names: the checksums of the identifiers, 8 characters each. span: first and last day. For pull requests, links: what each one
    names, and reviewed: those with a review. For chat, said: what the messages name."""
    name, found = name.lower(), None
    try:
        if extension == 'json' and size <= MOST_TEXT:
            kind = 'chat' if _DAY.fullmatch(name) else next((kind for kind, pattern in _LISTS if pattern.fullmatch(name)), None)
            if kind:
                stream.seek(0)
                found = _records(kind, json.loads(stream.read()))
        elif extension in ('csv', 'tsv'):
            found = _table(stream, deadline)
        elif extension == 'txt' and size <= MOST_TEXT and _WHATSAPP.fullmatch(name):
            stream.seek(0)
            found = {'kind': 'chat', 'number': len(_SENT.findall(stream.read()))}
    except (ValueError, csv.Error, RecursionError, StopIteration):
        return {}
    return {'records': found} if found and found['number'] else {}


def is_parts_list(name):
    """Whether the name of a file says that it is a bill of materials."""
    return PARTS_LIST.search(re.sub(r'[\s_.-]+', ' ', name.lower())) is not None


def _lines(extension, stream, deadline):
    """The rows with three or more filled cells in a table, without the headings of each sheet."""
    stream.seek(0)
    sheets = []
    if extension in ('csv', 'tsv'):
        text = io.TextIOWrapper(io.BytesIO(stream.read()), 'utf-8-sig', 'replace', newline='')
        mark = max(',;\t', key=text.readline().count)
        text.seek(0)
        sheets.append(sum(map(bool, map(str.strip, row))) for row in csv.reader(text, delimiter=mark))
    elif extension in ('xlsx', 'xlsm'):
        with zipfile.ZipFile(stream) as book:
            for part in book.infolist():
                if re.fullmatch(r'xl/worksheets/[^/]+\.xml', part.filename) and part.file_size <= MOST_TEXT:
                    if time.monotonic() > deadline:
                        raise ValueError
                    with book.open(part) as sheet:
                        rows = re.sub(rb'<\w+:', b'<', sheet.read(MOST_TEXT)).split(b'<row')[1:]
                    sheets.append(row.count(b'<v>') + row.count(b'<is>') for row in rows)
    return sum(max(sum(cells > 2 for cells in sheet) - 1, 0) for sheet in sheets)


def measure(name, extension, stream, size, deadline):
    """The counts of one file on disk."""
    if extension in LANGUAGES:
        if size > MOST_CODE:
            return {'code': [LANGUAGES[extension], 0, 0]}
        stream.seek(0)
        found = code_of(extension, stream.read())
        return {'code': found} if found else {}
    out = records_in(name, extension, stream, size, deadline)
    if size <= MOST_TEXT and _LICENCE.fullmatch(name.lower()):
        stream.seek(0)
        head = stream.read(1000)
        licence = min(((match.start(), key) for key, pattern in _COPYLEFT if (match := pattern.search(head))), default=None)
        out.update({'copyleft': licence[1]} if licence else {})
    elif size <= MOST_TEXT and is_parts_list(name):
        try:
            out['lines'] = _lines(extension, stream, deadline)
        except (OSError, ValueError, RuntimeError, NotImplementedError, EOFError, csv.Error, zipfile.BadZipFile, zlib.error):
            pass                        # damaged or locked with a password
    return out
