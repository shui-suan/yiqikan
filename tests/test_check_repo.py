from collections import Counter
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import check_repo as tool


class RepositoryChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.names = []
        self.stats = Counter()

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        self.names.append(name)

    def test_links(self):
        self.write("docs/指南 A.md", "\ufeff## 看 `MPV`！\r\n## 看 MPV！\r\n<a id='跳转' href='../'></a>")
        self.write("docs/image(1).png", b"\x89PNG\0\xff")
        self.write("README.md", f"""# Start
[here](#start) [doc](docs/指南%20A.md#看-mpv-1 "标题")
![img](docs/image(1).png) <img src="/docs/image(1).png">
[guide]: <docs/指南 A.md?view=1#%E8%B7%B3%E8%BD%AC>
[source]({tool.REPO_URL}docs/指南%20A.md#看-mpv)
[external](https://example.org/users/abc/doc) [web](//example.org/)
<!-- [ignore](missing.md) -->
`[example](missing.md)`
````text
```
[example](missing.md)
````
~~~sh
[example](missing.md)
~~~""")
        self.assertEqual(list(tool.check(self.root, self.names, self.stats)), [])
        self.assertEqual(self.stats, {"markdown": 2, "text": 2, "links": 7, "anchors": 4})

    def test_broken_links(self):
        self.write("docs/README.md", "# OK\n```\n# hidden\n```")
        self.write("a.md", """[bad](docs/#hidden)
[case](docs/readme.md)
[outside](%2e%2e/a.md)
[unknown](#missing)
[local](file:///example)
<img src="gone.png">""")
        issues = list(tool.check(self.root, self.names, self.stats))
        self.assertEqual([number for _, number, _ in issues], list(range(1, 7)))
        self.assertEqual([kind for _, _, kind in issues].count("missing Markdown anchor"), 2)

    def test_credentials_and_test_placeholders(self):
        for sample in ("-----BEGIN " + "OPENSSH PRIVATE KEY-----",
                       "Bearer " + "a" * 25, "token='" + "b" * 30 + "'",
                       "C:" + r"\\Users\\Alice\\Pictures", "/home/" + "alice/work",
                       "/Users/" + "alice", "file:///home/" + "alice/work"):
            with self.subTest(sample=sample[:4]):
                self.assertTrue(list(tool.private_data("tests/test_demo.py", sample)))
        self.assertFalse(list(tool.private_data("tests/test_demo.py", "/home/" + "me/SECRET")))
        self.assertFalse(list(tool.private_data("config", "token=$TOKEN\npassword=example")))
        self.write("nested/profile.json", "{}")
        self.assertEqual(list(tool.check(self.root, self.names, self.stats)),
                         [("nested/profile.json", 1, "private file")])

    def command(self, *args):
        output = io.StringIO()
        with patch.object(tool, "ROOT", self.root), contextlib.redirect_stdout(output), \
                contextlib.redirect_stderr(output):
            return tool.main(args), output.getvalue()

    def test_cli_redaction_and_git_scope(self):
        token = "ghp_" + "z" * 36
        self.write("a.md", f"~~~\n{token}\n~~~\n[link](private-name?key={token})")
        with patch.object(tool.subprocess, "check_output", return_value=b"a.md\0") as git:
            code, output = self.command()
            self.assertEqual(code, 2)
            self.assertIn(".git", output)
            git.assert_not_called()
            (self.root / ".git").touch()
            code, output = self.command()
            self.assertNotIn("--others", git.call_args.args[0])
            self.assertEqual(code, 1)
            self.assertIn("access token", output)
            self.assertIn("missing link target", output)
            self.assertNotIn(token, output)
            self.assertNotIn("private-name", output)
            self.command("--include-untracked")
            self.assertIn("--others", git.call_args.args[0])
            self.assertIn("--exclude-standard", git.call_args.args[0])
            git.return_value = token.encode() + b".txt\0"
            code, output = self.command()
            self.assertEqual(code, 1)
            self.assertNotIn(token, output)

    def test_git_failure(self):
        (self.root / ".git").mkdir()
        with patch.object(tool.subprocess, "check_output", side_effect=FileNotFoundError("hidden")):
            code, output = self.command()
            self.assertEqual(code, 2)
            self.assertIn("Git", output)
            self.assertNotIn("hidden", output)


if __name__ == "__main__":
    unittest.main()
