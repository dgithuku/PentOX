"""Documents, archives, the security check and the text screens."""

import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import pentox


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        for patch in (
            mock.patch.dict(os.environ, PENTOX_HOME=tmp.name),
            mock.patch("pentox.resolve", return_value=set()),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        tool = self.home / "tool.py"
        tool.write_text("print('service list')\n")
        self.ok("new", "lab")
        self.ok("scope", "add", "10.0.0.5")
        self.ok("run", sys.executable, str(tool), "10.0.0.5")
        self.ok(
            "finding",
            "Old software",
            "-s",
            "high",
            "--target",
            "10.0.0.5",
            "--run",
            "1",
            "--desc",
            "=1+1",
            "--fix",
            "Update it",
        )

    def px(self, *args):
        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with redirect_stdout(out):
            code = pentox.main(list(args))
        out.flush()
        return code, out.buffer.getvalue().decode()

    def ok(self, *args):
        code, out = self.px(*args)
        self.assertEqual(code, 0, out)
        return out


class Documents(Base):
    def setUp(self):
        super().setUp()
        if not (importlib.util.find_spec("docx") and importlib.util.find_spec("openpyxl")):
            self.skipTest("document libraries are not installed")

    def test_all_three(self):
        import docx
        import openpyxl

        for what in ("report", "sheet", "slides"):
            self.ok("office", what)
        folder = self.home / "lab" / "documents"
        text = "\n".join(p.text for p in docx.Document(folder / "lab-report-v1.docx").paragraphs)
        self.assertIn("Old software", text)
        page = openpyxl.load_workbook(folder / "lab-sheet-v1.xlsx")["Findings"]
        self.assertEqual((page["C2"].value, page["F2"].value), ("Old software", "Open"))
        with zipfile.ZipFile(folder / "lab-slides-v1.pptx") as z:
            self.assertIsNone(z.testzip())
            self.assertIn("ppt/slides/slide1.xml", z.namelist())

    def test_earlier_versions_are_kept(self):
        self.ok("office", "sheet")
        self.ok("office", "sheet")
        self.assertEqual(len(list((self.home / "lab" / "documents").glob("*.xlsx"))), 2)

    def test_changed_evidence_stops_export(self):
        next((self.home / "lab" / "evidence").glob("0001-*")).write_text("changed")
        self.assertEqual(self.px("office", "report")[0], 2)
        self.assertEqual(self.px("office", "report", "--anyway")[0], 0)

    def test_other_client_stops_export(self):
        self.ok("new", "other", "--pro", "--client", "Globex", "--auth", "A", "--until", "2099-01-01")
        self.ok("use", "lab")
        self.ok("edit", "1", "--desc", "Same problem as at Globex")
        self.assertEqual(self.px("office", "check")[0], 1)

    def test_status(self):
        self.ok("edit", "1", "--status", "fixed")
        self.assertIn("fixed", self.ok("findings"))


@unittest.skipUnless(os.name == "posix" and shutil.which("gpg"), "needs GnuPG")
class Archive(Base):
    PASS = "four random words here"

    def lock(self):
        from pentox import archive

        target = self.home / "lab.tar.gz.gpg"
        archive.lock("lab", self.PASS, target)
        return target

    def test_round_trip(self):
        from pentox import archive

        before = {p.name: p.read_bytes() for p in (self.home / "lab" / "evidence").iterdir()}
        target = self.lock()
        self.assertNotIn(b"Old software", target.read_bytes())
        shutil.rmtree(self.home / "lab")
        self.assertEqual(archive.unlock(target, self.PASS), "lab")
        self.assertEqual(before, {p.name: p.read_bytes() for p in (self.home / "lab" / "evidence").iterdir()})
        self.assertIn("Old software", self.ok("findings"))

    def test_wrong_passphrase_and_damage(self):
        from pentox import archive

        target = self.lock()
        shutil.rmtree(self.home / "lab")
        with self.assertRaises(pentox.PentoxError):
            archive.unlock(target, "not the passphrase")
        data = bytearray(target.read_bytes())
        data[len(data) // 2] ^= 255
        target.write_bytes(data)
        with self.assertRaises(pentox.PentoxError):
            archive.unlock(target, self.PASS)
        self.assertFalse((self.home / "lab").exists())
        self.assertEqual(list(self.home.glob(".opening-*")), [])

    def test_never_replaces_an_open_engagement(self):
        from pentox import archive

        with self.assertRaises(pentox.PentoxError):
            archive.unlock(self.lock(), self.PASS)

    def test_close_removes_only_when_confirmed(self):
        from pentox import archive

        for answer, left in (("", True), ("lab", False)):
            with (
                mock.patch.object(archive, "ask_passphrase", return_value=self.PASS),
                mock.patch.object(archive, "guard_state", return_value="off"),
                mock.patch("builtins.input", return_value=answer),
            ):
                self.ok("close", "lab")
            self.assertEqual((self.home / "lab").exists(), left)


class Screens(Base):
    def test_modules_do_not_hide_core_names(self):
        # Loading pentox/NAME.py sets pentox.NAME, which would replace a function of that name.
        names = {p.stem for p in Path(pentox.__file__).parent.glob("*.py")} - {"__init__", "__main__"}
        source = Path(pentox.__file__).read_text(encoding="utf-8")
        for name in names:
            self.assertNotRegex(source, rf"(?m)^(def {name}\(|{name} = )")

    def test_old_engagements_are_upgraded(self):
        ws = pentox.Workspace.active()
        ws.db.executescript(
            "DROP TABLE steps; ALTER TABLE findings DROP COLUMN status; "
            "ALTER TABLE findings DROP COLUMN retested; PRAGMA user_version=0;"
        )
        ws.close()
        self.assertIn("open", self.ok("findings"))

    def test_status_line(self):
        self.assertTrue(self.ok("line").startswith("lab|lab|firewall"))
        self.assertIn("lab", self.ok("line", "--tmux"))

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux only")
    def test_security_and_welcome(self):
        code, out = self.px("security")
        self.assertIn(code, (0, 1))
        self.assertRegex(out, r"\d+ of \d+ good")

    def test_welcome(self):
        self.assertIn("lab (lab)", self.ok("hello"))

    def test_like_windows(self):
        """No curses module, and an output file that cannot hold every character."""

        def run(command):
            code = "import sys; sys.modules['curses'] = None; import pentox; sys.exit(pentox.main(sys.argv[1:]))"
            return subprocess.run(
                [sys.executable, "-c", code, command],
                env=dict(os.environ, PYTHONIOENCODING="cp1252"),
                cwd=Path(pentox.__file__).parents[1],
                capture_output=True,
                text=True,
                encoding="cp1252",
            )

        for command in ("line", "hello", "status"):
            done = run(command)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("lab", done.stdout)
        self.assertEqual(run("home").returncode, 2)


if __name__ == "__main__":
    unittest.main()
