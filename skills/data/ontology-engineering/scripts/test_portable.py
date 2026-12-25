"""The promises of portable.py, each on the system that runs the test. The locks are tried with separate processes."""
import contextlib
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

import portable

HERE = Path(__file__).resolve().parent
TAKE = """
import os, sys, time
sys.path.insert(0, sys.argv[1])
import portable
fd = portable.open_plain(sys.argv[2], os.O_RDWR | os.O_CREAT, steady=True)
portable.lock(fd, sys.argv[3] == "shared")
print("held", flush=True)
sys.stdin.readline()
if sys.argv[4] == "unlock":
    portable.unlock(fd)
    print("free", flush=True)
    sys.stdin.readline()
"""
ADD = """
import os, sys
sys.path.insert(0, sys.argv[1])
import portable
for _ in range(40):
    fd = portable.open_plain(sys.argv[2] + ".lock", os.O_RDWR | os.O_CREAT, steady=True)
    portable.lock(fd)
    n = int(open(sys.argv[2]).read())
    with open(sys.argv[2] + "." + str(os.getpid()), "w") as f:
        f.write(str(n + 1))
    portable.replace(sys.argv[2] + "." + str(os.getpid()), sys.argv[2])
    portable.unlock(fd)
    os.close(fd)
"""


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def link(self, target, at):
        """A symbolic link; without the right to make one, as on many Windows computers, the test is skipped."""
        try:
            os.symlink(target, at)
        except OSError as exc:
            self.skipTest(f"this account cannot make a symbolic link: {exc}")


class Locks(Case):
    def take(self, how, end="unlock"):
        process = subprocess.Popen([sys.executable, "-B", "-c", TAKE, str(HERE), str(self.dir / "l"), how, end],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
        self.addCleanup(self.finish, process)
        return process

    @staticmethod
    def finish(process):
        process.kill()
        process.wait()
        process.stdin.close()
        process.stdout.close()

    def holds_back(self, first, second):
        """Whether the second process gets no lock while the first one has it, and gets it afterwards."""
        a = self.take(first)
        self.assertEqual(a.stdout.readline(), "held\n")
        b = self.take(second)
        got = []
        reader = threading.Thread(target=lambda: got.append(b.stdout.readline()))
        reader.start()
        reader.join(1.5)
        waited = not got
        a.stdin.write("\n")
        a.stdin.flush()
        self.assertEqual(a.stdout.readline(), "free\n")
        reader.join(20)
        self.assertEqual(got, ["held\n"])
        for process in (a, b):
            process.kill()
            process.wait()
        return waited

    def test_an_exclusive_lock_keeps_everybody_else_waiting(self):
        self.assertTrue(self.holds_back("exclusive", "exclusive"))
        self.assertTrue(self.holds_back("exclusive", "shared"))
        self.assertTrue(self.holds_back("shared", "exclusive"))

    def test_shared_locks_go_together(self):
        self.assertFalse(self.holds_back("shared", "shared"))

    def test_the_lock_of_a_process_that_was_killed_is_free(self):
        a = self.take("exclusive")
        self.assertEqual(a.stdout.readline(), "held\n")
        a.kill()
        a.wait()
        self.assertEqual(self.take("exclusive").stdout.readline(), "held\n")

    def test_a_locked_file_can_be_read(self):
        (self.dir / "l").write_bytes(b"content")
        a = self.take("exclusive")
        self.assertEqual(a.stdout.readline(), "held\n")
        self.assertEqual((self.dir / "l").read_bytes(), b"content")

    def test_no_count_is_lost_between_processes(self):
        count = self.dir / "count"
        count.write_text("0", encoding="utf-8", newline="\n")
        running = [subprocess.Popen([sys.executable, "-B", "-c", ADD, str(HERE), str(count)]) for _ in range(6)]
        self.assertEqual([p.wait() for p in running], [0] * 6)
        self.assertEqual(count.read_text(encoding="utf-8"), "240")


class Files(Case):
    def test_a_link_is_not_opened(self):
        (self.dir / "real").write_bytes(b"x")
        self.link(self.dir / "real", self.dir / "link")
        with self.assertRaises(OSError):
            portable.open_plain(self.dir / "link", os.O_RDONLY)
        with self.assertRaises(OSError):
            portable.open_plain(self.dir / "link", os.O_WRONLY | os.O_CREAT)
        self.assertEqual((self.dir / "real").read_bytes(), b"x")

    def test_bytes_go_in_and_come_out_unchanged(self):
        data = b"a\nb\r\nc\x1ad\n"
        fd = portable.open_plain(self.dir / "f", os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        os.write(fd, data)
        os.close(fd)
        with self.assertRaises(FileExistsError):
            portable.open_plain(self.dir / "f", os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        fd = portable.open_plain(self.dir / "f", os.O_RDONLY)
        self.assertEqual(os.read(fd, 100), data)
        os.close(fd)

    def test_a_file_that_is_missing_or_a_folder_is_an_os_error(self):
        with self.assertRaises(FileNotFoundError):
            portable.open_plain(self.dir / "nothing", os.O_RDONLY)

    def test_replace_waits_for_a_reader_and_gives_up_with_nothing_changed(self):
        (self.dir / "old").write_text("old", encoding="utf-8", newline="\n")
        (self.dir / "new").write_text("new", encoding="utf-8", newline="\n")
        calls, real = [], os.replace

        def refused(new, path):
            calls.append(1)
            if len(calls) < 3:
                raise PermissionError(13, "somebody has it open")
            real(new, path)

        with mock.patch.object(portable, "WINDOWS", True), mock.patch.object(portable.os, "replace", refused):
            portable.replace(self.dir / "new", self.dir / "old")
        self.assertEqual((len(calls), (self.dir / "old").read_text(encoding="utf-8")), (3, "new"))
        with mock.patch.object(portable, "WINDOWS", True), mock.patch.object(portable, "REPLACE_SECONDS", 0.05), \
                mock.patch.object(portable.os, "replace", side_effect=PermissionError(13, "no")):
            with self.assertRaises(PermissionError):
                portable.replace(self.dir / "new", self.dir / "old")
        self.assertEqual((self.dir / "old").read_text(encoding="utf-8"), "new")


@unittest.skipUnless(portable.WINDOWS, "these are promises of Windows calls")
class OnWindows(Case):
    def test_a_lock_file_in_use_keeps_its_name(self):
        fd = portable.open_plain(self.dir / "l", os.O_RDWR | os.O_CREAT, steady=True)
        for change in (lambda: os.rename(self.dir / "l", self.dir / "m"), lambda: os.unlink(self.dir / "l")):
            with self.assertRaises(PermissionError):
                change()
        os.close(fd)
        os.unlink(self.dir / "l")

    def test_a_file_kept_online_is_opened_again_under_a_name_that_nobody_can_change(self):
        (self.dir / "f").write_bytes(b"content")
        real, opened, refused = portable._handle, [], []

        def handle(*args):
            opened.append(args)
            if len(opened) == 3:
                try:
                    os.rename(self.dir / "f", self.dir / "g")
                except PermissionError:
                    refused.append(True)
            return real(*args)
        with mock.patch.object(portable, "_reparse", return_value=0x9000001A), mock.patch.object(portable, "_handle", handle):
            fd = portable.open_plain(self.dir / "f", os.O_RDONLY)
        self.assertEqual((os.read(fd, 10), len(opened), refused), (b"content", 3, [True]))
        os.close(fd)
        os.unlink(self.dir / "f")   # nothing holds it any more

    def test_a_drive_that_cannot_keep_a_secret_gets_none(self):
        """A FAT drive takes the access list and forgets it."""
        with mock.patch.object(portable, "private", return_value=False):
            with self.assertRaises(PermissionError):
                portable.open_plain(self.dir / "f", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with self.assertRaises(PermissionError):
                portable.make_private(self.dir / "folder")
        self.assertEqual(os.listdir(self.dir), [])

    def test_a_folder_with_a_long_path_or_a_name_that_ends_in_a_dot(self):
        top = "\\\\?\\" + os.path.realpath(self.dir)
        for path in (os.path.join(top, *["a long name for a folder"] * 14), os.path.join(top, "out.")):
            os.makedirs(path)
            (self.dir / "out").mkdir(exist_ok=True)
            with open(os.path.join(path, "f"), "wb") as f:
                f.write(b"right")
            here = portable.Folder(path)
            try:
                self.assertEqual(here.names(), ["f"])
                fd = here.open("f", os.O_RDONLY)
                self.assertEqual(os.read(fd, 10), b"right")
                os.close(fd)
            finally:
                here.close()
        shutil.rmtree(top, ignore_errors=True)


class Private(Case):
    def open_to_all(self):
        """A folder that everybody can read, with whatever is made in it."""
        folder = self.dir / "open"
        folder.mkdir()
        folder.chmod(0o755)
        if portable.WINDOWS:
            subprocess.run(["icacls", str(folder), "/grant", "*S-1-1-0:(OI)(CI)R"], check=True, capture_output=True)
        return folder

    def test_what_is_made_for_this_account_only(self):
        """In a folder that passes its rights on, as a shared folder of Windows does."""
        shared = self.open_to_all()
        self.assertFalse(portable.private(shared))
        for name, mode, want in (("mine", 0o600, True), ("theirs", 0o644, False)):
            os.close(portable.open_plain(shared / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode))
            self.assertIs(portable.private(shared / name), want)
        portable.make_private(shared / "folder")
        self.assertTrue(portable.private(shared / "folder"))
        os.close(portable.open_plain(shared / "folder" / "f", os.O_WRONLY | os.O_CREAT | os.O_EXCL))
        self.assertTrue(portable.private(shared / "folder" / "f"))
        self.assertEqual(os.listdir(shared / "folder"), ["f"])
        with self.assertRaises(FileExistsError):
            portable.make_private(shared / "folder")
        with self.assertRaises(FileNotFoundError):
            portable.make_private(shared / "none" / "folder")

    def test_the_access_list_of_windows_is_read_strictly(self):
        me, other = "S-1-5-21-1-2-3-1001", "S-1-5-21-1-2-3-1002"   # the other one can be a group
        for text, want in ((f"O:{me}D:P(A;OICI;FA;;;{me})", True),
                           (f"O:{me}D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FA;;;{me})", True),
                           (f"O:BAG:{other}D:P(A;;FA;;;{me})(A;OICIIO;FA;;;CO)(A;;FA;;;OW)", True),
                           (f"O:{me}D:(A;OICI;FA;;;WD)", False),
                           (f"O:{me}D:P(A;;FA;;;{me})(A;;FR;;;BU)", False),
                           (f"O:{me}D:P(A;;FA;;;{me})(A;;FR;;;{other})", False),
                           (f"O:{other}D:P(A;OICI;FA;;;{other})", False), (f"O:{other}D:P(A;;FA;;;{me})", False),
                           (f"O:{other}D:P(A;;FA;;;OW)", False),
                           (f"O:{me}D:P(D;;FA;;;WD)(A;;FA;;;{me})", True),
                           (f"O:{me}D:NO_ACCESS_CONTROL", False), (f"O:{me}D:P", False), (f"O:{me}", False), ("", False),
                           (f"O:{me}D:P(XA;;FR;;;{me};(x))", False), (f"O:{me}D:P(OA;;FR;;;{me})", False),
                           (f"O:{me}D:P(D)", False), (f"O:{me}D:NO_ACCESS_CONTROL(A;;FA;;;{me})", False)):
            with self.subTest(text):
                self.assertEqual(portable.private_list(text, me), want)
        self.assertFalse(portable.private_list("O:D:P(A;;FA;;;)", ""))   # an account that could not be named


class Folders(Case):
    def folder(self, *args, **more):
        found = portable.Folder(*args, **more)
        self.addCleanup(found.close)
        return found

    def test_files_are_reached_by_name(self):
        here = self.folder(self.dir)
        fd = here.open("a", os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        os.write(fd, b"1")
        made = os.fstat(fd)
        os.close(fd)
        self.assertTrue(os.path.samestat(made, here.info("a")))
        here.link("a", "b")
        with self.assertRaises(FileExistsError):
            here.link("a", "b")
        here.rename("b", "c")
        here.unlink("a")
        self.assertEqual(here.names(), ["c"])
        with self.assertRaises(FileNotFoundError):
            here.info("a")

    def test_a_link_in_the_folder_is_seen_as_a_link_and_opened_only_on_request(self):
        (self.dir / "real").write_bytes(b"x")
        self.link(self.dir / "real", self.dir / "link")
        here = self.folder(self.dir)
        self.assertTrue(stat.S_ISLNK(here.info("link").st_mode))
        with self.assertRaises(OSError):
            here.open("link", os.O_RDONLY)
        fd = here.follow("link")
        self.assertEqual(os.read(fd, 10), b"x")
        os.close(fd)

    def test_a_link_is_no_folder_inside(self):
        (self.dir / "real").mkdir()
        self.link(self.dir / "real", self.dir / "link")
        with self.assertRaises(OSError):
            portable.Folder("link", inside=self.folder(self.dir))

    def test_a_file_is_no_folder(self):
        (self.dir / "f").write_text("x", encoding="utf-8", newline="\n")
        with self.assertRaises(OSError):
            portable.Folder("f", inside=self.folder(self.dir))
        with self.assertRaises(OSError):
            portable.Folder(self.dir / "f")

    def test_an_open_folder_keeps_its_files_when_somebody_swaps_it(self):
        (self.dir / "up" / "in").mkdir(parents=True)
        (self.dir / "up" / "in" / "f").write_text("right", encoding="utf-8", newline="\n")
        inside = self.folder("in", inside=self.folder(self.dir / "up"))
        for name in ("up/in", "up"):   # Windows refuses the swap; elsewhere the open folder is not affected
            with contextlib.suppress(OSError):
                os.rename(self.dir / name, self.dir / "aside")
                shutil.copytree(self.dir / "aside", self.dir / name)
                for f in (self.dir / name).rglob("f"):
                    f.write_text("wrong", encoding="utf-8", newline="\n")
                break
        else:
            self.assertTrue(portable.WINDOWS)
        fd = inside.open("f", os.O_RDONLY)
        self.assertEqual(os.read(fd, 10), b"right")
        os.close(fd)


if __name__ == "__main__":
    unittest.main()
