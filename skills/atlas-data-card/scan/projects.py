"""Project and job codes in the names of folders. What leaves the computer is a number for each code, never the code."""
import re
import unicodedata

# "Project 17", "Auftrag 2021-045", "Job_1042": a word for a project, then a code with at least one digit.
_WORD = re.compile(r'(?<![^\W\d_])(?:project|projekt|projet|progetto|proyecto|proj|prj|auftrags?|order|job|kommission|commission|affaire|commessa)'
                   r'(?:s?(?:nr|no|nummer|number|num))?[\s._#:-]*((?:[a-z]{1,4}[-_. ]?)?\d+(?:[-_.]\d+){0,2})(?![^\W_])')
# "J1042", "PRJ-00123", "2021-045", "4711": up to four letters, then four to ten digits in at most three parts.
_CODE = re.compile(r'(?<![^\W_])(?<![\d][-_.])([a-z]{1,4}[-_.]?)?(\d{2,8}(?:[-_.]\d{1,6}){0,2})(?![^\W_])(?![-_.]\d)')
_NOT = frozenset('din iso en ansi asme jis gb bs astm vdi vde ral rev ver vers v r no nr img dsc dcim scan pic foto kw q sw win m a b x plz tel fax page seite'.split())


def _is_date(text):
    parts = re.split(r'[-_.]', text)
    if len(parts) == 1:
        digits = parts[0]
        if len(digits) == 4:
            return 1950 <= int(digits) <= 2049
        if len(digits) == 8:
            return any(_day(*cut) for cut in ((digits[:4], digits[4:6], digits[6:]), (digits[4:], digits[2:4], digits[:2])))
        return len(digits) == 6 and _day('20' + digits[:2], digits[2:4], digits[4:])
    if len(parts) == 2:
        first, second = parts
        return (len(first) == 4 and len(second) == 2 and 1950 <= int(first) <= 2049 and 1 <= int(second) <= 12 or
                len(second) == 4 and len(first) == 2 and 1950 <= int(second) <= 2049 and 1 <= int(first) <= 12)
    first, second, third = parts
    if len(third) == 2 and len(first) == 2:
        third = '20' + third
    return _day(first, second, third) or _day(third, second, first)


def _day(year, month, day):
    return len(year) == 4 and 1950 <= int(year) <= 2049 and 1 <= int(month) <= 12 and 1 <= int(day) <= 31


def code_in(name):
    """(code, True if a word for a project stands before it) of a folder name, or None."""
    text = unicodedata.normalize('NFC', name).lower()
    found = _WORD.search(text)
    if found and not _is_date(found[1]):
        return _plain(found[1]), True
    for found in _CODE.finditer(text):
        letters, digits = (found[1] or '').strip('-_.'), found[2]
        before = re.search(r'([a-z]+)[\s.:#]*$', text[:found.start()])
        if letters in _NOT or not letters and before and before[1] in _NOT or sum(c.isdigit() for c in digits) < 4 or sum(c.isdigit() for c in digits) > 10 or _is_date(digits):
            continue
        return _plain(letters + digits), False
    return None


def _plain(code):
    """One spelling for J1042, J-1042 and j_1042; the parts of 2021-045 stay apart."""
    letters = re.match(r'[a-z]*', code)[0]
    return (letters + re.sub(r'[-_. ]+', '-', code[len(letters):].strip('-_. '))).upper()


def codes_of(root_name, folders):
    """{folder path: code} for every folder below a name with a code. The highest code counts for all below it; a name with a
    word for a project counts more than a bare number above it, which may be a customer."""
    start = code_in(root_name)
    found = {'': start}
    for path in sorted(folders, key=lambda p: (p.count('/'), p)):
        if not path:
            continue
        parent, _, name = path.rpartition('/')
        above = found.get(parent)
        found[path] = above
        if above is None or not above[1]:
            own = code_in(name)
            if own and (above is None or own[1]):
                found[path] = own
    return {path: row[0] for path, row in found.items() if row}
