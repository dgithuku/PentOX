import os
import sys
import tempfile
import unittest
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

        # A stand-in tool that works the same on Windows, macOS and Linux.
        tool = self.home / "tool.py"
        tool.write_text("import sys\nprint(*sys.argv[1:])\nsys.exit('fail' in sys.argv)\n")
        self.tool = (sys.executable, str(tool))

    def px(self, *args):
        args = [w for a in args for w in (self.tool if a == "TOOL" else (a,))]
        return pentox.main(args)

    def lab(self):
        self.assertEqual(self.px("new", "lab"), 0)
        self.assertEqual(self.px("scope", "add", "10.10.10.0/24", "*.lab.htb"), 0)
        self.assertEqual(self.px("scope", "exclude", "10.10.10.1"), 0)


class Scope(Base):
    def test_blocks_and_allows(self):
        self.lab()
        cases = {
            ("10.10.10.5",): 0,
            ("http://10.10.10.5:8080/a.php",): 0,
            ("--url=http://web.lab.htb/",): 0,
            ("10.10.10.5", "8.8.8.8"): 3,
            ("10.10.10.1",): 3,
            ("10.10.10.0/24",): 3,
            ("10.10.10.0/24", "--exclude", "10.10.10.1"): 0,
            ("10.10.10.0/23",): 3,
            ("10.10.10.20-30",): 0,
            ("10.10.10.250-10.10.11.5",): 3,
            ("10.10.*.5",): 3,
            ("https://example.com",): 3,
            ("evil-lab.htb",): 3,
            ("user@example.com",): 3,
            ("//10.9.9.9/share",): 3,
            ("https://10.10.10.5@example.com/",): 3,
            ("curl 9.9.9.9",): 3,
            ("2001:db8::1",): 3,
            ("just-words",): 3,
            ("-oN", "scan.txt", "10.10.10.5"): 0,
            ("C:\\tools\\run.py", "10.10.10.5"): 0,
            ("\\\\10.9.9.9\\share",): 3,
        }
        for words, expected in cases.items():
            with self.subTest(words=words):
                self.assertEqual(self.px("run", "TOOL", *words), expected)

    def test_target_file(self):
        self.lab()
        f = self.home / "hosts.txt"
        f.write_text("10.10.10.5\n")
        self.assertEqual(self.px("run", "TOOL", "-iL", str(f)), 0)
        f.write_text("10.10.10.5\n8.8.8.8\n")
        self.assertEqual(self.px("run", "TOOL", "-iL", str(f)), 3)

    def test_ignore_and_local(self):
        self.lab()
        self.assertEqual(self.px("run", "--ignore", "10.10.14.3", "TOOL", "LHOST=10.10.14.3", "10.10.10.5"), 0)
        self.assertEqual(self.px("run", "--local", "TOOL", "hi"), 0)
        self.assertEqual(self.px("run", "--local", "TOOL", "8.8.8.8"), 3)

    def test_host_resolving_to_excluded_ip(self):
        self.lab()
        with mock.patch("pentox.resolve", return_value={pentox.ipaddress.ip_address("10.10.10.1")}):
            self.assertEqual(self.px("run", "TOOL", "gw.lab.htb"), 3)

    def test_empty_scope_blocks(self):
        self.px("new", "empty")
        self.assertEqual(self.px("run", "TOOL", "10.0.0.1"), 3)


class Modes(Base):
    def test_lab_refuses_public(self):
        self.px("new", "lab")
        self.assertEqual(self.px("scope", "add", "8.8.8.8"), 2)

    def test_pro_needs_authorisation_and_window(self):
        self.assertEqual(self.px("new", "acme", "--pro"), 2)
        self.assertEqual(
            self.px("new", "acme", "--pro", "--client", "Acme", "--auth", "SOW-1", "--until", "2020-01-01"), 0
        )
        self.assertEqual(self.px("scope", "add", "192.0.2.0/24"), 0)
        self.assertEqual(self.px("run", "TOOL", "192.0.2.5"), 3)

    def test_bad_names(self):
        self.assertEqual(self.px("new", "../x"), 2)
        self.assertEqual(self.px("use", "../x"), 2)


class Guard(Base):
    def state(self, returncode, stdout="", stderr=""):
        done = pentox.subprocess.CompletedProcess([], returncode, stdout, stderr)
        with (
            mock.patch("pentox.sys.platform", "linux"),
            mock.patch("pentox.shutil.which", return_value="/usr/sbin/nft"),
            mock.patch("pentox.os.geteuid", return_value=0, create=True),
            mock.patch("pentox.subprocess.run", return_value=done),
        ):
            ws = pentox.Workspace.active()
            try:
                return pentox.guard_state(ws)
            finally:
                ws.db.close()

    def test_state_follows_scope(self):
        self.lab()
        ws = pentox.Workspace.active()
        rules = pentox.nft_rules(ws)
        ws.db.close()
        self.assertEqual(self.state(0, rules), "on")
        self.assertEqual(self.state(1, stderr="Error: No such file or directory"), "off")
        self.assertEqual(self.state(1, stderr="sudo: a password is required"), "unknown")
        self.px("scope", "add", "10.10.20.0/24")
        self.assertEqual(self.state(0, rules), "outdated")


class Evidence(Base):
    def test_report_and_tamper_check(self):
        self.lab()
        self.assertEqual(self.px("run", "TOOL", "open", "10.10.10.5"), 0)
        self.assertEqual(self.px("finding", "Telnet open", "-s", "high", "--run", "1"), 0)
        self.assertEqual(self.px("finding", "x", "-s", "low", "--run", "99"), 2)
        self.px("note", "--lesson", "check", "all", "ports")
        self.assertEqual(self.px("report"), 0)
        text = (self.home / "lab" / "report.md").read_text(encoding="utf-8")
        for part in ("Telnet open (High)", "open 10.10.10.5", "check all ports"):
            self.assertIn(part, text)
        self.assertEqual(self.px("verify"), 0)
        next((self.home / "lab/evidence").glob("0001-*")).write_text("changed")
        self.assertEqual(self.px("verify"), 1)

    def test_exit_code_is_kept(self):
        self.lab()
        self.assertEqual(self.px("run", "--target", "10.10.10.5", "TOOL", "fail"), 1)


if __name__ == "__main__":
    unittest.main()
