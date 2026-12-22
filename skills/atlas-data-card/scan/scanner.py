"""The scan on the command line. start.py runs it with the packages it needs.

Exit codes: 0 finished, 2 something to put right first, 3 interrupted with the finished part saved."""
import argparse
import multiprocessing
import os
from pathlib import Path
import re
import signal
import socket
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / 'scripts')]


def offline_guard(event, args):
    """The reader and its worker processes never open a network connection. Pipes between them still work."""
    if event == 'socket.__new__' and args[1] in (socket.AF_INET, socket.AF_INET6):
        raise PermissionError('Network sockets are disabled in this reader.')
    if event in ('socket.getaddrinfo', 'socket.gethostbyname', 'socket.gethostbyaddr'):
        raise PermissionError('Network lookups are disabled in this reader.')


if __name__ in ('__main__', '__mp_main__'):
    sys.addaudithook(offline_guard)

EDITIONS = {'general': 'general', 'cad': 'cad', 'bio': 'lab', 'lab': 'lab', 'gaming': 'gaming'}


def arguments(argv):
    parser = argparse.ArgumentParser(prog='start.py', allow_abbrev=False,
                                     description='Count what folders, drives and network shares hold and write the Atlas Data Card. Read-only and offline.')
    parser.add_argument('--edition', choices=sorted(EDITIONS), help='the industry of the project in Atlas')
    parser.add_argument('--source', action='append', default=[], metavar='FOLDER', help='a folder, a whole drive or a network share; repeat for several')
    parser.add_argument('--output', metavar='FOLDER', help='where the result folder is saved (default: Atlas scans in your home folder)')
    parser.add_argument('--yes', action='store_true', help='confirm that you may scan this data')
    parser.add_argument('--include', action='append', default=[], metavar='FOLDER', help='also count a folder that a scan left out because of its name; repeat for several')
    parser.add_argument('--drives', action='store_true', help='show the drives and network shares of this computer and any interrupted scan')
    parser.add_argument('--forget', action='store_true', help='delete everything the scanner keeps on this computer apart from the saved results')
    parser.add_argument('--work', metavar='FOLDER', help='where the unfinished part and the Python packages are kept (default: your account on this computer)')
    parser.add_argument('--workers', type=int, metavar='N', help='files read at the same time')
    parser.add_argument('--packages', metavar='FOLDER', help='install the Python packages from this folder, for a computer without internet access')
    parser.add_argument('--stop-after', type=int, help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def default_output():
    return Path.home() / 'Atlas scans'


CONFIRM = 'I may scan this data for {company}. It holds no patient records and no payment card numbers.'


def clock(seconds):
    seconds = int(seconds)
    return f'{seconds // 3600} h {seconds % 3600 // 60:02d} min' if seconds >= 3600 else f'{seconds // 60} min {seconds % 60:02d} s'


class Terminal:
    """Progress in plain lines. A long scan writes one line a minute, so a saved log stays short."""
    def __init__(self):
        self.phase, self.last, self.values = None, 0, {}

    def __call__(self, phase, **v):
        now = time.monotonic()
        if phase != self.phase and self.phase == 'listing' and phase != 'notice':
            print(f'Listed: {self.values["files"]:,} files in {self.values["folders"]:,} folders', file=sys.stderr, flush=True)
        self.values = v
        if phase == self.phase and now - self.last < (60 if not sys.stderr.isatty() else 5):
            return
        first, self.phase, self.last = phase != self.phase, phase, now
        text = {
            'listing': lambda: 'Listing the files' if first else f'Listing: {v["files"]:,} files in {v["folders"]:,} folders',
            'reading': lambda: (f'Continuing: {v["continued"]:,} of {v["files"]:,} files are already read' if first and v.get('continued') else
                                f'Reading: {v["done"]:,} of {v["files"]:,} files, {v["read"] / 1e9:,.1f} of {v["bytes"] / 1e9:,.1f} GB' +
                                (f', about {clock(v["left"])} left' if v.get('left') else '')),
            'sampling': lambda: 'Checking languages and table columns', 'checking': lambda: 'Comparing the files',
            'history': lambda: f'Reading the commits of {v["repositories"]:,} Git repositories',
            'verifying': lambda: 'Listing the files again' if first else f'Second listing: {v["files"]:,} files', 'writing': lambda: 'Writing the result', 'notice': lambda: v['text']}.get(phase)
        if text:
            print(text(), file=sys.stderr, flush=True)


def summary(result):
    """The totals in plain lines, without the name of any file or folder in the selection."""
    import tables
    rows = [('Files', result['files']), ('Folders', result['folders']), ('Size', tables.readable(result['bytes'])),
            *((label, files) for label, files, _ in result['main']), ('Duplicates', result['copies']),
            *((label, number) for label, number in (
                ('Folders left out because of their name', len(result['skipped'])), ('Folders that could not be opened', result['denied']),
                ('Folders listed only in part', result['incomplete']), ('Files that could not be measured', result['unmeasured']),
                ('Changes during the scan', result['changed'])) if number)]
    lines = ['', *(f'{label[:1].upper() + label[1:]}: {value if isinstance(value, str) else format(value, ",")}' for label, value in rows)]
    if result['listed']:
        lines.append('What was left out is listed with its names in "Private - do not send/Left out.csv".')
    if any(row['eligible'] for row in result['skipped']):
        lines.append('To count a folder that was left out because of its name, run the same command again with --include and its path.')
    return '\n'.join(lines + ['', f'Saved in {result["folder"]}', '', 'Add spec.json to your project in Atlas. Keep the folder "Private - do not send" on this computer.'])


def confirmed():
    """A typed yes. An agent has no keyboard; Windows takes its empty input for one and then finds nothing to read."""
    try:
        return sys.stdin.isatty() and input('Type yes to start: ').strip().lower() == 'yes'
    except EOFError:
        return False


def command_line(options, engine, brand):
    output = options.output or default_output()
    roots = engine.choose(options.source)
    if not options.yes:
        print('\n'.join(['Selected:', *(f'  {engine.plain(root)}' for root in roots), f'Result: {output}', '', CONFIRM.format(company=brand['company'])]))
        if not confirmed():
            print('Not started. Add --yes to confirm.', file=sys.stderr)
            return 2
    result = engine.run([str(root) for root in roots], output, emit=Terminal(), work=options.work, include=options.include, workers=options.workers, stop_after=options.stop_after)
    print(summary(result))
    return 0


def quoted(text):
    return '"' + text + '"' if re.search(r'[^\w./:\\-]', text) else text


def show_drives(work):
    """Drives by name and size, and interrupted scans with the options that continue them. No folder is opened."""
    import drives
    import saved
    print('Drives and network shares of this computer:', *drives.table(), sep='\n')
    for row in saved.unfinished(work):
        words = ['--edition', 'bio' if row['edition'] == 'lab' else row['edition'], *(word for path in row['sources'] for word in ('--source', drives.plain(path))),
                 *(word for path in row['include'] for word in ('--include', path)), '--output', row['save'] or str(default_output()), *(['--work', work] if work else []), '--yes']
        print(f'\nInterrupted scan, {row["done"]:,} of {row["files"]:,} files read. This continues it:', '  ' + ' '.join(map(quoted, words)), sep='\n')


def main(argv=None):
    # Windows would write to a file or an agent in its old character set and stop at a name with other letters.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding='utf-8', errors='backslashreplace')
    # A server that shuts down, or a closed terminal, ends the scan like Ctrl+C: the finished part is saved.
    for name in ('SIGTERM', 'SIGHUP', 'SIGBREAK'):
        number = getattr(signal, name, None)
        if number is not None and signal.getsignal(number) is not signal.SIG_IGN:
            signal.signal(number, signal.default_int_handler)
    try:
        return start(arguments(argv))
    except KeyboardInterrupt:
        print('\nStopped before anything was read.', file=sys.stderr)
        return 3


def start(options):
    if options.drives:
        show_drives(options.work)
        return 0
    if options.forget:
        import saved
        saved.forget(options.work)
        print('Deleted what the scanner kept on this computer.' if not saved.folders(options.work) else 'Deleted what the scanner kept, apart from the scan that is still running.')
        return 0
    if not options.edition:
        print('Add --edition general, cad, bio or gaming.', file=sys.stderr)
        return 2
    os.environ['SCAN_EDITION'] = EDITIONS[options.edition]
    import edition
    import engine
    try:
        return command_line(options, engine, edition.BRAND)
    except engine.Interrupted as error:
        print(f'\n{error}', file=sys.stderr)
        return 3
    except engine.Problem as error:
        print(f'\n{error}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    multiprocessing.freeze_support()
    sys.exit(main())
