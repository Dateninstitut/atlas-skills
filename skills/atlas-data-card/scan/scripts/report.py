# Changed for Atlas from TGDC's data card skill 1.6.0. See NOTICE.txt.
"""The checks of profile.json and spec.json before a result is saved.

Both files are read back as they were written. Only known labels and plausible numbers pass, and both must count the same
files. No source file is opened. The report itself is drawn in card.py."""
from datetime import datetime
import json
import math
from pathlib import Path
import re

import edition
import spec_taxonomy as T

SCHEMA = 'atlas.format-spec/1.0'


class SelectionMismatch(ValueError):
    """profile.json and spec.json do not count the same files, so they are not from one run."""


def _count(value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError('Invalid count.')
    return value


def _nonnegative(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if not math.isfinite(value) or value < 0:
            raise ValueError('Invalid evidence number.')
    elif isinstance(value, dict):
        for item in value.values():
            _nonnegative(item)
    elif isinstance(value, list):
        for item in value:
            _nonnegative(item)


def _load(path):
    def invalid_constant(_):
        raise ValueError('Invalid JSON number.')
    value = json.loads(Path(path).read_text(encoding='utf-8'), parse_constant=invalid_constant)
    if not isinstance(value, dict):
        raise ValueError('Expected a JSON object.')
    return value


def _same_selection(profile, spec):
    """Both parts of a card must count the same files on disk. One run writes both files; a profile of another selection or
    of an older, limited inventory is refused, so the first page can never show a part of what the specification counts."""
    try:
        totals = spec['totals']
        same = (profile['inventory']['files'], profile['inventory']['bytes']) == (totals['held_files'], totals['held_bytes'])
    except (KeyError, TypeError) as error:
        raise ValueError('Invalid specification totals.') from error
    if not same:
        raise SelectionMismatch('The profile and the specification count different files.')


def _validate(profile):
    try:
        if profile['schema_version'] != '1.0' or profile['scope']['kind'] != 'selected_files':
            raise ValueError('Unsupported aggregate schema.')
        if not isinstance(profile['scope']['enumeration_complete'], bool):
            raise ValueError('Invalid scope.')
        generated = datetime.fromisoformat(profile['generated_at'].replace('Z', '+00:00'))
        if generated.utcoffset() is None or generated.utcoffset().total_seconds() != 0:
            raise ValueError('Expected UTC audit time.')
        inventory, extraction, languages = profile['inventory'], profile['extraction'], profile['languages']
        for key in ('files', 'bytes'):
            _count(inventory[key])
        for key in ('attempted', 'succeeded', 'errors', 'skipped'):
            _count(extraction[key])
        if extraction['attempted'] > inventory['files'] or extraction['succeeded'] > extraction['attempted']:
            raise ValueError('Inconsistent sample counts.')
        from profiler import PUBLIC_EXTENSIONS
        for ext, counts in inventory['by_extension'].items():
            if ext not in PUBLIC_EXTENSIONS | {'other'}:
                raise ValueError('Invalid public format.')
            _count(counts['files']); _count(counts['bytes'])
        for key in ('files', 'bytes'):
            if sum(item[key] for item in inventory['by_extension'].values()) != inventory[key]:
                raise ValueError('Inconsistent inventory.')
        for value in extraction['status_counts'].values():
            _count(value)
        for metric in profile['metrics'].values():
            if set(metric) != {'value', 'unit', 'basis', 'denominator', 'method', 'coverage'}:
                raise ValueError('Invalid evidence object.')
            if metric['basis'] not in ('measured', 'inferred', 'provider-declared'):
                raise ValueError('Invalid evidence basis.')
            if not isinstance(metric['unit'], str) or not isinstance(metric['method'], str) or not isinstance(metric['coverage'], dict):
                raise ValueError('Invalid evidence labels.')
            if metric['denominator'] is not None:
                _count(metric['denominator'])
            _nonnegative(metric['value']); _nonnegative(metric['coverage'])
        for metric_id, expected in [('selected_files', inventory['files']), ('selected_bytes', inventory['bytes']), ('documents_processed', extraction['succeeded'])]:
            if metric_id in profile['metrics'] and profile['metrics'][metric_id]['value'] != expected:
                raise ValueError('Inconsistent metric.')
        if 'files_with_extracted_text' in profile['metrics']:
            metric = profile['metrics']['files_with_extracted_text']
            if metric['denominator'] != extraction['attempted']:
                raise ValueError('Inconsistent extracted-text count.')
            if metric['value'] is None:
                if extraction['attempted']:
                    raise ValueError('Missing extracted-text count for an examined sample.')
            elif _count(metric['value']) > extraction['succeeded']:
                raise ValueError('Inconsistent extracted-text count.')
        _count(languages['denominator']); _count(languages['unknown_documents'])
        if languages['denominator'] != extraction['attempted']:
            raise ValueError('Inconsistent language denominator.')
        for key, value in languages['document_counts'].items():
            if key != 'unknown' and (not key.isalpha() or not 2 <= len(key) <= 3):
                raise ValueError('Invalid language code.')
            _count(value)
        if sum(languages['document_counts'].values()) != languages['denominator'] or languages['document_counts'].get('unknown', 0) != languages['unknown_documents']:
            raise ValueError('Inconsistent language counts.')
        if sum(_count(v) for v in languages['unknown_reasons'].values()) != languages['unknown_documents']:
            raise ValueError('Inconsistent unknown-language reasons.')
        english = profile['metrics'].get('english_document_share')
        if english:
            expected = languages['document_counts'].get('en', 0) / languages['denominator'] if languages['denominator'] > languages['unknown_documents'] else None
            if english['denominator'] != languages['denominator'] or english['value'] != expected:
                raise ValueError('Inconsistent language share.')
        if not all(isinstance(x, str) for x in profile['limitations']):
            raise ValueError('Invalid limitations.')
    except (KeyError, TypeError, AttributeError, OverflowError) as error:
        raise ValueError('Invalid aggregate profile.') from error


def validate(spec):
    """Reject a file that is not a specification written by this skill."""
    if not isinstance(spec, dict) or spec.get('schema') != SCHEMA:
        raise ValueError('Unsupported specification schema.')
    for key in ('totals', 'parts', 'categories', 'formats', 'methodology', 'current_year'):
        if key not in spec:
            raise ValueError('Incomplete specification.')

    def walk(value):
        if isinstance(value, bool):
            return
        if isinstance(value, (int, float)):
            if not math.isfinite(value) or value < 0:
                raise ValueError('Invalid specification number.')
        elif isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
        elif value is not None and not isinstance(value, str):
            raise ValueError('Invalid specification value.')
    walk(spec)
    check_vocabulary(spec)


ARCHIVE_KINDS = frozenset('zip tar tar.gz tar.bz2 tar.xz gz bz2 xz 7z rar arj cab other'.split())
REFUSAL = re.compile(r'([a-z0-9.]+):([a-z][a-z ]{0,39})')


def _items(value):
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError('Invalid specification value.')
    return value


def _fields(value):
    if not isinstance(value, dict):
        raise ValueError('Invalid specification value.')
    return value


def _extensions(labels):
    """Every extension in the file is a known format or one of the sentinel labels: file-name fragments never pass."""
    for label in _items(labels):
        if not T.is_extension_label(label):
            raise ValueError('Unknown file format label.')


def _short_label(value):
    if not T.is_short_label(value):
        raise ValueError('Invalid label.')


def check_vocabulary(spec):
    """Reject text that did not come from this skill's fixed vocabulary or from a short declared label."""
    for category in _items(spec['categories']):
        if _fields(category).get('name') not in T.CATEGORIES:
            raise ValueError('Unknown content category.')
        _extensions(category.get('formats'))
    for row in _items(spec['formats']) + _items(spec.get('all_formats')):
        _extensions([_fields(row).get('ext')])
        if row.get('category') not in T.CATEGORIES:
            raise ValueError('Unknown content category.')
    for category in _items(_fields(spec.get('archives') or {}).get('categories')):
        if _fields(category).get('name') not in T.CATEGORIES:
            raise ValueError('Unknown content category.')
        _extensions(category.get('formats'))
    parts = _fields(spec['parts'])
    mailbox_part = _fields(parts.get('mailboxes') or {})
    _extensions(mailbox_part.get('metadata_extensions'))
    for item in _items(mailbox_part.get('incomplete')):
        _short_label(_fields(item).get('label'))
    for item in _items(_fields(parts.get('alternative_exports') or {}).get('items')):
        _extensions(_fields(item).get('extensions'))
    for box in _items(spec.get('mailboxes')):
        _short_label(_fields(box).get('label'))
        for item in _items(box.get('alternatives')):
            _extensions(_fields(item).get('extensions'))
        metadata = _fields(box.get('metadata') or {})
        _extensions(metadata.get('extensions'))
        _extensions(list(_fields(metadata.get('counts') or {})))
    stages = _fields(_fields(_fields(spec.get('drawings') or {}).get('projects') or {}).get('stages') or {})
    if stages:
        for label in [stages.get('title')] + _items(stages.get('names')) + [_fields(item).get('name') for item in _items(stages.get('by_stage'))]:
            _short_label(label)
    for key in _fields(_fields(spec['methodology']).get('archives') or {}).get('not_opened', {}):
        match = REFUSAL.fullmatch(key)
        if not match or match.group(1) not in ARCHIVE_KINDS:
            raise ValueError('Invalid archive refusal reason.')


def read(profile_path, spec_path):
    """Both files of a result, checked."""
    profile, spec = _load(profile_path), _load(spec_path)
    _validate(profile)
    validate(spec)
    edition.check_summary(spec)
    _same_selection(profile, spec)
    return profile, spec
