"""The one command of the Atlas Data Card: python3 start.py --edition cad --source <drive or folder> --output <folder>

The first start sets up a private Python environment with the packages in scan/requirements.lock. It is removed again after
a finished scan, so only the result stays on the computer. All options: python3 start.py --help"""
import hashlib
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent / 'scan'
LOCK = HERE / 'requirements.lock'
OLDEST, NEWEST = (3, 12), (3, 15)
PLAIN = ('--help', '-h', '--drives')           # these need no packages
CHECK = 'import numpy, olefile, openpyxl, PIL, py3langid, pypdf, pypdfium2, reportlab'
STOPS = [getattr(signal, name) for name in ('SIGINT', 'SIGTERM', 'SIGHUP', 'SIGBREAK') if hasattr(signal, name)]


class Stopped(Exception):
    pass


def run(words, **options):
    """Run one step and wait for it. Ctrl+C reaches the step by itself; a stop request for this process alone is passed on."""
    asked, step = [], []

    def stop(number, frame):
        asked.append(number)
        if os.name != 'nt' and number != signal.SIGINT and step and step[0].poll() is None:
            step[0].send_signal(number)
    before = {number: signal.signal(number, stop) for number in STOPS if signal.getsignal(number) is not signal.SIG_IGN}
    try:
        step.append(subprocess.Popen(words, **options))
        code = step[0].wait()
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)
    if asked and code not in (0, 2, 3):
        raise Stopped
    return code


def value_of(words, name):
    for position, word in enumerate(words):
        if word == name and position + 1 < len(words):
            return words[position + 1]
        if word.startswith(name + '='):
            return word[len(name) + 1:]
    return None


class Environment:
    """The private folder with Python and the pinned packages. Starts that run at the same time share it."""
    def __init__(self, work, packages):
        import portable
        import saved
        self.portable, self.packages = portable, packages
        base = saved.private(saved.base(work))
        key = hashlib.sha256(LOCK.read_bytes() + repr((sys.version, sys.base_prefix)).encode()).hexdigest()[:16]
        self.saved, self.work, self.place = saved, work, base / ('python-' + key)
        self.guard_file = base / 'python.lock'
        self.guard = os.open(self.guard_file, os.O_RDWR | os.O_CREAT, 0o600)
        self.mine = None

    @property
    def python(self):
        """The Python of the environment. Windows moves what the Python of the Microsoft Store writes; only the real place can be started."""
        return Path(os.path.realpath(self.place / 'Scripts/python.exe')) if os.name == 'nt' else self.place / 'bin/python'

    def alone(self):
        """Wait until no other start sets up or removes an environment."""
        while True:
            try:
                return self.portable.lock(self.guard)
            except OSError:
                time.sleep(.5)

    def free(self):
        self.portable.unlock(self.guard)

    def used(self, place):
        return any(self.saved.held(path) for path in place.glob('used-*') if path != self.mine)

    def prepare(self):
        self.alone()
        try:
            for old in self.place.parent.glob('python-*'):
                if old != self.place and not self.used(old):
                    self.portable.remove_tree(old)
            if not self.ready():
                self.portable.remove_tree(self.place)
                print('Preparing the scanner. The first time this takes about a minute.', flush=True)
                self.build()
            self.mine = self.place / f'used-{os.getpid()}'
            self.lock = os.open(self.mine, os.O_RDWR | os.O_CREAT, 0o600)
            self.portable.lock(self.lock)
        finally:
            self.free()
        return self.python

    def ready(self):
        """A finished environment that still works: the Python it was made from can have been updated or removed since."""
        return (self.place / 'ready').is_file() and self.python.exists() and not subprocess.run(
            [str(self.python), '-I', '-B', '-c', CHECK], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode

    def build(self):
        try:
            if run([sys.executable, '-I', '-B', '-m', 'venv', str(self.place)]):
                raise SystemExit('Python could not set up a private environment.' + (' On Debian or Ubuntu, install python3-venv first.' if sys.platform == 'linux' else ''))
            source = ['--no-index', '--find-links', os.path.abspath(self.packages)] if self.packages else ['--index-url', 'https://pypi.org/simple']
            if run([str(self.python), '-I', '-B', '-m', 'pip', '--isolated', 'install', '--quiet', '--disable-pip-version-check', '--no-input', '--require-hashes',
                    '--only-binary=:all:', *source, '-r', str(LOCK)]):
                raise SystemExit('The packages could not be installed. Check the internet connection and start again.\n'
                                 'For a computer without internet access see step 2 in SKILL.md.')
            (self.place / 'ready').touch()
        except BaseException:
            self.portable.remove_tree(self.place)
            raise

    def release(self, finished):
        """After a finished scan nothing is left behind, unless another start or a kept scan still needs it."""
        os.close(self.lock)
        self.mine.unlink(missing_ok=True)
        self.alone()
        try:
            if finished and not self.saved.folders(self.work) and not self.used(self.place):
                self.portable.remove_tree(self.place)
        finally:
            self.free()
            os.close(self.guard)

    def forget(self):
        """Remove every environment and, if nothing else is kept, the private folder itself."""
        self.alone()
        try:
            for place in self.place.parent.glob('python-*'):
                if not self.used(place):
                    self.portable.remove_tree(place)
        finally:
            self.free()
            os.close(self.guard)
        if [path.name for path in self.guard_file.parent.iterdir()] == [self.guard_file.name]:
            self.guard_file.unlink(missing_ok=True)
            self.guard_file.parent.rmdir()


def main(words):
    if not OLDEST <= sys.version_info[:2] <= NEWEST:
        print('Python %d.%d to %d.%d is needed; this is Python %d.%d. Install the current version from python.org, then start again.'
              % (*OLDEST, *NEWEST, *sys.version_info[:2]), file=sys.stderr)
        return 2
    sys.path[:0] = [str(HERE), str(HERE / 'scripts')]
    scanner = [sys.executable, '-I', '-B', str(HERE / 'scanner.py')]
    if any(word in PLAIN for word in words):
        return subprocess.call([*scanner, *words])
    if '--forget' in words:
        code = subprocess.call([*scanner, *words])
        Environment(value_of(words, '--work'), None).forget()
        return code
    packages = value_of(words, '--packages')
    if packages is not None:
        words = [word for position, word in enumerate(words) if not (word == '--packages' or word.startswith('--packages=') or position and words[position - 1] == '--packages')]
    environment = Environment(value_of(words, '--work'), packages)
    python = environment.prepare()
    code = 3
    try:
        code = run([str(python), '-I', '-B', str(HERE / 'scanner.py'), *words])
    finally:
        environment.release(code == 0)
    return code


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except (KeyboardInterrupt, Stopped):
        print('\nStopped.', file=sys.stderr)
        sys.exit(3)
