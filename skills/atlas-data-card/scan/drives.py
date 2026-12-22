"""The drives and network shares of this computer. Uses only what Python brings along, and opens none of them."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import portable

NETWORK = frozenset('smbfs smb2 smb3 cifs afpfs nfs nfs3 nfs4 webdav davfs ftp fuse.sshfs fuse.rclone ceph glusterfs lustre beegfs gpfs afs 9p'.split())


def plain(path):
    return portable._short(str(path)) if portable.WINDOWS else str(path)


def is_system_disk(path):
    if portable.WINDOWS:
        return plain(path).rstrip('\\').lower() == os.environ.get('SystemDrive', 'C:').lower()
    return str(path) in ('/', '/System/Volumes/Data')


def connected():
    """[(path, name)], the disk the computer starts from first."""
    if portable.WINDOWS:
        import ctypes
        kernel = ctypes.windll.kernel32
        mask, system, found = kernel.GetLogicalDrives(), os.environ.get('SystemDrive', 'C:').upper(), []
        for number in range(26):
            letter = chr(65 + number) + ':'
            if mask >> number & 1 and letter != system and kernel.GetDriveTypeW(letter + '\\') in (2, 3, 4):     # removable, fixed, network
                name = ctypes.create_unicode_buffer(261)
                kernel.GetVolumeInformationW(letter + '\\', name, 261, None, None, None, None, 0)
                found.append((letter + '\\', name.value or 'Drive'))
        return [(system + '\\', 'This computer'), *found]
    if sys.platform == 'darwin':
        places, first = [Path('/Volumes')], ('/', 'This Mac')
    else:
        user = os.environ.get('USER', '')
        places, first = [Path('/media') / user, Path('/run/media') / user, Path('/mnt')], ('/', 'This computer')
    found = [first]
    for place in places:
        try:
            found += [(str(path), path.name) for path in sorted(place.iterdir()) if not path.is_symlink() and not path.name.startswith('.') and os.path.ismount(path)]
        except OSError:
            continue
    return found


def kind(root):
    """What kind of place a source is, without its name: a network share, a drive or a folder on this computer."""
    if is_system_disk(root):
        return 'Whole computer'
    if portable.WINDOWS:
        import ctypes
        anchor = Path(plain(root)).anchor
        number = 4 if anchor.startswith('\\\\') else ctypes.windll.kernel32.GetDriveTypeW(anchor)
        return 'Network share' if number == 4 else 'Folder on this computer' if is_system_disk(anchor) else 'Drive'
    place, system = '/', ''
    try:
        if sys.platform == 'darwin':
            listed = subprocess.run(['/sbin/mount'], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20).stdout
            rows = re.findall(r' on (/.*) \((\w+)[,)]', listed.decode('utf-8', 'surrogateescape'))
        else:
            rows = [line.split(' ')[1:3] for line in Path('/proc/self/mounts').read_text(encoding='utf-8', errors='surrogateescape').splitlines()]
            rows = [(re.sub(r'\\(\d{3})', lambda m: chr(int(m[1], 8)), where), name) for where, name in rows]
        for where, name in rows:
            if len(where) >= len(place) and (where == str(root) or Path(where) in Path(root).parents):
                place, system = where, name
    except (OSError, subprocess.SubprocessError, IndexError, ValueError):
        pass
    return 'Network share' if system.lower() in NETWORK else 'Folder on this computer' if place in ('/', '/System/Volumes/Data', '/home') else 'Drive'


def table():
    """The lines --drives prints: path, name, kind and how much of it is used."""
    lines = []
    for path, name in connected():
        try:
            used = f'{shutil.disk_usage(path).used / 1e9:,.0f} GB used'
        except OSError:
            used = 'size unknown'
        lines.append((path, name, kind(path).lower(), used))
    widths = [max(len(row[k]) for row in lines) for k in range(3)]
    return ['  ' + '  '.join([*(row[k].ljust(widths[k]) for k in range(3)), row[3]]) for row in lines]
