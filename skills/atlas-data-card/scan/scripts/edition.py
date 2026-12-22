# Modified: this file is an addition to TGDC's data card skill. See NOTICE.txt.
"""The industry of a scan and the summary by known file type, produced from the listing without opening source files.

One package holds all four industries. SCAN_EDITION names the one in use; it is set before any other module is loaded, and
the worker processes inherit it."""
from collections import defaultdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re

HOME = Path(__file__).resolve().parents[1]
_EDITIONS = json.loads((HOME / 'editions.json').read_text(encoding='utf-8'))
VERSION = _EDITIONS['version']
EDITIONS = _EDITIONS['editions']
EDITION = os.environ.get('SCAN_EDITION', 'general')
if EDITION not in EDITIONS:
    raise ValueError('Choose general, cad, bio or gaming.')
POLICY = dict(EDITIONS[EDITION], edition=EDITION)
POLICY['protected_extensions'] = POLICY['protected_extensions'].split()
POLICY['hash_only'] = POLICY['hash_only'].split()
TITLE, MAIN = POLICY['title'], POLICY['main']
BRAND = json.loads((HOME / 'brand.json').read_text(encoding='utf-8'))
KEY = 'atlas'                       # the block of spec.json that Atlas reads
SCHEMA = 'atlas.scan/1'
FORMATS = json.loads((HOME / 'references' / f'formats-{EDITION}.json').read_text(encoding='utf-8'))


def suffix_of(entry):
    if entry.credential:
        return 'Other'
    name = re.sub(r'\.(prt|asm|drw|lay|mfg)\.[0-9]+$', r'.\1', entry.name.lower())
    if name == 'dockerfile' and name in FORMATS:
        return name
    parts = name.rsplit('.', 2)
    if len(parts) == 3 and '.'.join(parts[1:]) in FORMATS:
        return '.'.join(parts[1:])
    if len(parts) == 1 or not parts[-1]:
        return 'No suffix'
    return parts[-1] if parts[-1] in FORMATS else 'Other'


def year_of(nanoseconds, scan_year):
    """The UTC year of a file date, or 'Unknown': a missing date, 1970 (a zero date) or a year later than the scan."""
    if nanoseconds > 0:
        try:
            year = datetime.fromtimestamp(nanoseconds // 1_000_000_000, timezone.utc).year
            if 1970 < year <= scan_year:
                return year
        except (OSError, OverflowError, ValueError):
            pass
    return 'Unknown'


def summarize(entries, timestamp):
    date = datetime.fromisoformat(timestamp).astimezone(timezone.utc).date()
    formats, years = defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0])
    for entry in entries:           # a protected file keeps its date; only its contents are left unread
        for target in (formats[suffix_of(entry)], years[year_of(entry.mtime_ns, date.year)]):
            target[0] += 1
            target[1] += entry.size

    def rows(group, key):
        return [{key: value, 'files': pair[0], 'bytes': pair[1]}
                for value, pair in sorted(group.items(), key=lambda item: str(item[0]))]
    return {'schema': SCHEMA, 'edition': EDITION, 'version': VERSION, 'asOf': date.isoformat(),
            'formats': rows(formats, 'suffix'), 'years': rows(years, 'year')}


def check_summary(spec):
    """The summary by known file type names only formats of this industry and adds up to the counted files."""
    summary, totals = spec[KEY], spec['totals']
    if not isinstance(summary, dict) or summary.get('schema') != SCHEMA or summary.get('edition') != EDITION:
        raise ValueError('Choose a specification of the same industry.')
    for group, key, bound in [('formats', 'suffix', len(FORMATS)), ('years', 'year', 300)]:
        rows, seen = summary.get(group), set()
        if not isinstance(rows, list) or len(rows) > bound:
            raise ValueError('Check the summary.')
        count = size = 0
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError('Invalid summary row.')
            value, n, b = row.get(key), row.get('files'), row.get('bytes')
            valid = (isinstance(value, str) and value in FORMATS) if key == 'suffix' else (
                value == 'Unknown' or (type(value) is int and 1800 <= value <= datetime.now(timezone.utc).year))
            if not valid or value in seen or type(n) is not int or type(b) is not int or n <= 0 or b < 0:
                raise ValueError('Invalid summary figures.')
            seen.add(value)
            count += n
            size += b
        if (count, size) != (totals['held_files'], totals['held_bytes']):
            raise ValueError('Summary disagrees with the on-disk file count or size.')
