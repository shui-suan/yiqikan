"""Local-only ticket art. Writers and maintenance callers own the diary lock.

Images are independent of the JSON archive. No arbitrary file names, locations,
remote sources or URLs are accepted here, including during offline inspection.
"""
import base64
import os
from pathlib import Path
import re
import stat
import tempfile

from . import public_posters
from .local_video import _checked

DIR = "diary-posters"
MAX_BYTES = 32 * 1024
NAME = re.compile(r"(d_[0-9a-f]{24})\.jpg")


def clean(data):
    """Allow only a small JPEG with a single frame. Strip every APP and COM."""
    if isinstance(data, bytes):
        image = public_posters._jpeg(data)
        if image and len(image) <= MAX_BYTES:
            return image
    return None


def validate(data):
    """Disk/backup images must be clean already. Never accept a repaired ZIP."""
    if not isinstance(data, bytes) or len(data) > MAX_BYTES or clean(data) != data:
        raise ValueError("invalid diary image")
    return True


def _folder(data_dir, *, create=False):
    root = os.path.abspath(data_dir)
    if not _checked(root, folder=True):
        raise ValueError("invalid profile directory")
    folder = Path(root, DIR)
    try:
        folder.lstat()
    except FileNotFoundError:
        if not create:
            raise
        folder.mkdir(mode=0o700)
    if not _checked(str(folder), folder=True):
        raise ValueError("invalid diary image directory")
    return folder


def list_names(data_dir):
    try:
        folder = _folder(data_dir)
    except FileNotFoundError:
        return []
    with os.scandir(folder) as entries:
        names = []
        for entry in entries:
            if len(names) >= 1024:
                raise ValueError("too many diary images")
            names.append(entry.name)
        return names


def _file(data_dir, key, *, create=False):
    if not isinstance(key, str) or not NAME.fullmatch(key + ".jpg"):
        raise ValueError("invalid ticket id")
    return _folder(data_dir, create=create) / (key + ".jpg")


def _regular(path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("invalid diary image file")
    return info


def read(data_dir, key):
    from .posters import _readonly
    path = _file(data_dir, key)
    info = _regular(path)
    if not 0 < info.st_size <= MAX_BYTES:
        raise ValueError("invalid diary image size")
    with open(str(path), "rb", opener=_readonly) as f:
        current = os.fstat(f.fileno())
        if not os.path.samestat(info, current) or current.st_nlink != 1:
            raise ValueError("unexpected diary image")
        data = f.read(MAX_BYTES + 1)
    if len(data) != info.st_size:
        raise ValueError("truncated diary image")
    validate(data)
    return data


def image(data_dir, key):
    try:
        data = read(data_dir, key)
    except (OSError, ValueError):
        return ""
    return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")


def write(data_dir, key, data):
    tmp = None
    try:
        validate(data)
        path = _file(data_dir, key, create=True)
        folder = path.parent.lstat()
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".dy-", delete=False) as f:
            tmp = f.name
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if not os.path.samestat(folder, _folder(data_dir).lstat()):
            return False
        try:
            _regular(path)
        except FileNotFoundError:
            pass
        os.replace(tmp, path)
        tmp = None
        return True
    except (ValueError, OSError):
        return False
    finally:
        if tmp:
            try:
                if os.path.samestat(folder, _folder(data_dir).lstat()):
                    os.unlink(tmp)
            except (ValueError, OSError):
                pass


def remove(data_dir, key):
    path = _file(data_dir, key)
    _regular(path)
    path.unlink()
    return True


def discard(data_dir, key):
    try:
        return remove(data_dir, key)
    except (ValueError, OSError):
        # A missing or unsafe optional image must not roll back a ticket deletion.
        return False
