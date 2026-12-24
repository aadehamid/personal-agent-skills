"""File promises that hold on Windows as they do on macOS and Linux: whole-file locks, opening a file without following a
link, replacing a file, a folder that only its owner can read, and a folder that nobody can swap while it is used.

Copied unchanged into each skill that needs it. Standard library only. On Windows it calls the Windows API through
ctypes and needs no administrator rights. Every failure is an OSError, and nothing has changed when one is raised.
"""
import errno
import os
import stat
import time

WINDOWS = os.name == "nt"
READ_FLAGS = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
REPLACE_SECONDS = 5.0   # how long replace() waits on Windows for another process to let go of the file

if WINDOWS:
    import ctypes
    import msvcrt
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _adv = ctypes.WinDLL("advapi32", use_last_error=True)
    _READ, _WRITE, _LIST = 0x80000000, 0x40000000, 0x0001
    _SHARE_READ, _SHARE_WRITE, _SHARE_DELETE = 1, 2, 4
    _CREATE_NEW, _OPEN_EXISTING, _OPEN_ALWAYS = 1, 3, 4
    _BACKUP, _REPARSE_ITSELF = 0x02000000, 0x00200000
    _EXCLUSIVE = 2
    _INVALID = ctypes.c_void_p(-1).value

    class _Overlapped(ctypes.Structure):
        _fields_ = [("Internal", ctypes.c_void_p), ("InternalHigh", ctypes.c_void_p), ("Offset", wintypes.DWORD),
                    ("OffsetHigh", wintypes.DWORD), ("hEvent", wintypes.HANDLE)]

    class _Tag(ctypes.Structure):
        _fields_ = [("attributes", wintypes.DWORD), ("tag", wintypes.DWORD)]

    def _declare(library, name, result, *arguments):
        function = getattr(library, name)
        function.restype, function.argtypes = result, arguments
        return function

    _create = _declare(_k32, "CreateFileW", wintypes.HANDLE, wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                       ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    _close = _declare(_k32, "CloseHandle", wintypes.BOOL, wintypes.HANDLE)
    _about = _declare(_k32, "GetFileInformationByHandleEx", wintypes.BOOL, wintypes.HANDLE, ctypes.c_int,
                      ctypes.c_void_p, wintypes.DWORD)
    _lock = _declare(_k32, "LockFileEx", wintypes.BOOL, wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                     wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(_Overlapped))
    _unlock = _declare(_k32, "UnlockFileEx", wintypes.BOOL, wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                       wintypes.DWORD, ctypes.POINTER(_Overlapped))
    _final = _declare(_k32, "GetFinalPathNameByHandleW", wintypes.DWORD, wintypes.HANDLE, wintypes.LPWSTR,
                      wintypes.DWORD, wintypes.DWORD)
    _free = _declare(_k32, "LocalFree", ctypes.c_void_p, ctypes.c_void_p)
    _security = _declare(_adv, "GetNamedSecurityInfoW", wintypes.DWORD, wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD,
                         ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                         ctypes.POINTER(ctypes.c_void_p))
    _sddl = _declare(_adv, "ConvertSecurityDescriptorToStringSecurityDescriptorW", wintypes.BOOL, ctypes.c_void_p,
                     wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p)

    def _far():
        """The byte that lock() takes, past the end of any file: on Windows nobody else can read a locked byte."""
        return ctypes.byref(_Overlapped(OffsetHigh=0x7FFFFFFF))

    def _failed():
        return ctypes.WinError(ctypes.get_last_error())

    def _handle(path, access, share, creation, extra):
        found = _create(os.fspath(path), access, share, None, creation, extra, None)
        if found == _INVALID:
            raise _failed()
        return found

    def _reparse(handle):
        """The reparse tag of what the handle has open, or 0."""
        tag = _Tag()
        if not _about(handle, 9, ctypes.byref(tag), ctypes.sizeof(tag)):
            raise _failed()
        return tag.tag if tag.attributes & 0x400 else 0

    def _place(handle):
        """The path of what the handle has open, with no link in it, or None on a drive that cannot say."""
        text = ctypes.create_unicode_buffer(32768)
        if not 0 < _final(handle, text, len(text), 0) < len(text):
            return None
        path = text.value
        return "\\\\" + path[8:] if path.startswith("\\\\?\\UNC\\") else path[4:] if path.startswith("\\\\?\\") else path

    def _is_link(tag):
        """A symbolic link or a junction stands for another name. A file that a cloud folder keeps online does not."""
        return bool(tag & 0x20000000)
else:
    import fcntl


def lock(fd, shared=False):
    """Wait for a lock on the file, shared or exclusive. It holds back whoever asks for a lock too, and no reader or
    writer that does not. Release it with unlock() before closing the file."""
    if not WINDOWS:
        fcntl.flock(fd, fcntl.LOCK_SH if shared else fcntl.LOCK_EX)
    elif not _lock(msvcrt.get_osfhandle(fd), 0 if shared else _EXCLUSIVE, 0, 1, 0, _far()):
        raise _failed()


def unlock(fd):
    if not WINDOWS:
        fcntl.flock(fd, fcntl.LOCK_UN)
    elif not _unlock(msvcrt.get_osfhandle(fd), 0, 1, 0, _far()):
        raise _failed()


def open_plain(path, flags, mode=0o600):
    """os.open for bytes that never follows a link at path and never waits for a named pipe."""
    if not WINDOWS:
        return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, mode)
    access = _READ | _WRITE if flags & os.O_RDWR else _WRITE if flags & os.O_WRONLY else _READ
    creation = _OPEN_EXISTING if not flags & os.O_CREAT else _CREATE_NEW if flags & os.O_EXCL else _OPEN_ALWAYS
    share = _SHARE_READ | _SHARE_WRITE | _SHARE_DELETE
    handle = _handle(path, access, share, creation, _REPARSE_ITSELF)
    try:
        tag = _reparse(handle)
        if _is_link(tag):
            raise OSError(errno.ELOOP, "it is a link", os.fspath(path))
        fd = msvcrt.open_osfhandle(handle, os.O_BINARY | (flags & os.O_APPEND))
    except BaseException:
        _close(handle)
        raise
    if not tag:
        return fd
    # a file kept online by a cloud folder: open it again so that its content is fetched, and see that it is the same
    try:
        handle = _handle(path, access, share, _OPEN_EXISTING, 0)
        again = msvcrt.open_osfhandle(handle, os.O_BINARY | (flags & os.O_APPEND))
        if not os.path.samestat(os.fstat(fd), os.fstat(again)):
            os.close(again)
            raise OSError(errno.ELOOP, "it changed while it was opened", os.fspath(path))
        return again
    finally:
        os.close(fd)


def replace(new, path):
    """os.replace. Windows refuses while another process has the file open, so there it is tried again for a while."""
    until = time.monotonic() + REPLACE_SECONDS
    while True:
        try:
            return os.replace(new, path)
        except PermissionError:
            if not WINDOWS or time.monotonic() >= until:
                raise
            time.sleep(0.02)


def private(folder):
    """Whether only the folder's owner can read it. On Windows the system and the computer's administrators can too."""
    if not WINDOWS:
        return not os.stat(folder).st_mode & 0o077
    found, text = ctypes.c_void_p(), ctypes.c_void_p()
    code = _security(os.fspath(folder), 1, 0x1 | 0x4, None, None, None, None, ctypes.byref(found))  # owner and access list
    if code:
        raise ctypes.WinError(code)
    try:
        if not _sddl(found, 1, 0x1 | 0x4, ctypes.byref(text), None):
            raise _failed()
        try:
            return private_list(ctypes.wstring_at(text.value))
        finally:
            _free(text)
    finally:
        _free(found)


def private_list(sddl):
    """Whether a Windows access list, as text, lets in nobody but the owner, the system and the administrators.

    A list that cannot be read as expected is not private. Pure, so it is tested on every system."""
    owner, mark, rest = sddl.partition("D:")
    if not mark or not owner.startswith("O:"):
        return False
    owner = owner[2:].partition("G:")[0]
    head, mark, entries = rest.partition("(")
    if not mark or not entries.endswith(")") or "NO_ACCESS_CONTROL" in head:
        return False   # no list at all lets everybody in; an empty one is not something this tool makes
    allowed = {owner, "SY", "BA", "OW", "CO", "S-1-5-18", "S-1-5-32-544", "S-1-3-0", "S-1-3-4"}
    for entry in entries[:-1].split(")("):
        parts = entry.split(";")
        if len(parts) != 6 or parts[0] not in ("A", "D") or parts[0] == "A" and parts[5] not in allowed:
            return False
    return True


class Folder:
    """An open folder whose files are reached by name, without following links, and that cannot be swapped meanwhile.

    On macOS and Linux every call is relative to the open folder. On Windows the folder stays open in a way that
    refuses to have it, or a folder above it, renamed or deleted, so its path keeps its meaning until close()."""

    def __init__(self, path, *, inside=None):
        """The folder at path, or, with inside, the one of that name in another open Folder, which is not a link."""
        self.path = os.path.abspath(path) if inside is None else os.path.join(inside.path, path)
        self.fd = self.handle = None
        flags = getattr(os, "O_DIRECTORY", 0) | os.O_RDONLY
        if not WINDOWS:
            self.fd = os.open(path, flags) if inside is None else os.open(path, flags | os.O_NOFOLLOW, dir_fd=inside.fd)
            return
        self.handle = _handle(self.path, _LIST, _SHARE_READ | _SHARE_WRITE, _OPEN_EXISTING,
                              _BACKUP | (0 if inside is None else _REPARSE_ITSELF))
        try:
            if inside is not None and _is_link(_reparse(self.handle)):
                raise OSError(errno.ELOOP, "it is a link", self.path)
            if inside is None:   # a link on the way here can be pointed elsewhere; the folder that is held cannot
                self.path = _place(self.handle) or os.path.realpath(self.path, strict=True)
            if not stat.S_ISDIR(os.stat(self.path).st_mode):
                raise NotADirectoryError(errno.ENOTDIR, "it is not a folder", self.path)
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
        if self.handle is not None:
            _close(self.handle)
        self.fd = self.handle = None

    def _at(self, name):
        """The arguments that name a file of this folder."""
        return (name, {"dir_fd": self.fd}) if self.fd is not None else (os.path.join(self.path, name), {})

    def names(self):
        if self.fd is None:
            return os.listdir(self.path)
        os.stat(".", dir_fd=self.fd)   # needs search permission, as any lookup in the folder does
        return os.listdir(self.fd)

    def info(self, name=None):
        """What stands at name, itself rather than what a link leads to; without a name, the folder."""
        if name is None:
            return os.fstat(self.fd) if self.fd is not None else os.stat(self.path)
        path, at = self._at(name)
        return os.stat(path, follow_symlinks=False, **at)

    def open(self, name, flags, mode=0o600):
        if self.fd is None:
            return open_plain(os.path.join(self.path, name), flags, mode)
        return os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, mode, dir_fd=self.fd)

    def follow(self, name):
        """Open a file to read, through a link if it is one. Never waits for a named pipe."""
        path, at = self._at(name)
        return os.open(path, READ_FLAGS, **at)

    def link(self, name, new):
        """Give the file a second name. Fails when something is there."""
        if self.fd is None:
            return os.link(os.path.join(self.path, name), os.path.join(self.path, new))
        return os.link(name, new, src_dir_fd=self.fd, dst_dir_fd=self.fd, follow_symlinks=False)

    def rename(self, name, new):
        if self.fd is None:
            return os.rename(os.path.join(self.path, name), os.path.join(self.path, new))
        return os.rename(name, new, src_dir_fd=self.fd, dst_dir_fd=self.fd)

    def unlink(self, name):
        path, at = self._at(name)
        return os.unlink(path, **at)
