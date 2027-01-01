#!/usr/bin/env python3
"""Tests for ci_run: head guards, the three checks and the status payload.

Every test drives the real functions on real files and real git repositories
in a temporary directory. Nothing is mocked and nothing reaches the network:
post_status takes an injected transport, which is how the posting test reads
the exact URL and body that would be sent.
"""
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ci_run


def make_repo(directory, files):
    subprocess.run(["git", "init", "-q", directory], check=True)
    for name, content in files.items():
        path = os.path.join(directory, name)
        os.makedirs(os.path.dirname(path) or directory, exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
    subprocess.run(["git", "-C", directory, "add", "-A"], check=True)
    subprocess.run(["git", "-C", directory, "-c", "user.name=t",
                    "-c", "user.email=t@t", "commit", "-qm", "init"],
                   check=True)
    return ci_run.git(directory, "rev-parse", "HEAD")


class TestHeadGuard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.sha = make_repo(self.tmp.name, {"a.txt": "one\n"})

    def test_accepts_matching_sha(self):
        self.assertEqual(ci_run.verify_head(self.tmp.name, self.sha), self.sha)

    def test_rejects_other_sha(self):
        with self.assertRaises(ValueError):
            ci_run.verify_head(self.tmp.name, "0" * 40)

    def test_rejects_dirty_tree(self):
        with open(os.path.join(self.tmp.name, "a.txt"), "a") as handle:
            handle.write("changed\n")
        with self.assertRaises(ValueError):
            ci_run.verify_head(self.tmp.name, self.sha)

    def test_requires_sha(self):
        with self.assertRaises(ValueError):
            ci_run.verify_head(self.tmp.name, None)


class TestSyntaxCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_passes_valid_file(self):
        with open(os.path.join(self.tmp.name, "ok.py"), "w") as handle:
            handle.write("VALUE = 1\n")
        result = ci_run.check_syntax(self.tmp.name, ["ok.py"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["compiled"], 1)

    def test_flags_broken_file(self):
        with open(os.path.join(self.tmp.name, "bad.py"), "w") as handle:
            handle.write("def broken(:\n")
        result = ci_run.check_syntax(self.tmp.name, ["bad.py"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["failures"][0]["file"], "bad.py")


class TestSecretScan(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_finds_github_token(self):
        token = "ghp_" + "a1b2c3d4" * 5
        with open(os.path.join(self.tmp.name, "leak.txt"), "w") as handle:
            handle.write(f"token {token}\n")
        result = ci_run.check_secrets(self.tmp.name, ["leak.txt"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["findings"][0]["pattern"], "github-token")
        self.assertEqual(result["findings"][0]["line"], 1)

    def test_ignores_env_var_reference(self):
        with open(os.path.join(self.tmp.name, "code.py"), "w") as handle:
            handle.write('TOKEN = os.environ.get("GITHUB_TOKEN")\n')
        result = ci_run.check_secrets(self.tmp.name, ["code.py"])
        self.assertTrue(result["ok"])


class TestTestsCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_zero_tests_is_not_green(self):
        make_repo(self.tmp.name, {"tools/.keep": ""})
        result = ci_run.check_tests(self.tmp.name)
        self.assertEqual(result["ran"], 0)
        self.assertFalse(result["ok"])
        self.assertIn("0 is not green", result["reason"])

    def test_runs_real_suite(self):
        suite = textwrap.dedent("""
            import unittest

            class T(unittest.TestCase):
                def test_ok(self):
                    self.assertEqual(1, 1)

            if __name__ == "__main__":
                unittest.main()
            """)
        make_repo(self.tmp.name, {"tools/test_ok.py": suite})
        result = ci_run.check_tests(self.tmp.name)
        self.assertTrue(result["ok"])
        self.assertEqual(result["ran"], 1)


class TestStatusPayload(unittest.TestCase):
    def summary(self, ok=True):
        return {"ok": ok, "checks": {
            "tests": {"ok": ok, "ran": 12},
            "syntax": {"ok": ok, "compiled": 5},
            "secrets": {"ok": ok, "scanned": 20}}}

    def test_payload_shape(self):
        payload = ci_run.build_payload(self.summary())
        self.assertEqual(payload["context"], ci_run.CONTEXT)
        self.assertEqual(payload["state"], "success")
        self.assertLessEqual(len(payload["description"]),
                             ci_run.DESCRIPTION_LIMIT)
        self.assertIn("tests 12", payload["description"])

    def test_failing_summary_is_failure(self):
        payload = ci_run.build_payload(self.summary(ok=False))
        self.assertEqual(payload["state"], "failure")

    def test_missing_token_is_explicit_error(self):
        saved = os.environ.pop("GITHUB_TOKEN", None)
        try:
            with self.assertRaises(RuntimeError):
                ci_run.post_status("o/r", "0" * 40, {"state": "success"})
        finally:
            if saved is not None:
                os.environ["GITHUB_TOKEN"] = saved

    def test_transport_receives_url_and_body(self):
        sent = {}

        def transport(url, body, token):
            sent["url"], sent["body"], sent["token"] = url, body, token
            return {"state": "success", "context": ci_run.CONTEXT,
                    "sha": "f" * 40, "id": 1}

        os.environ["GITHUB_TOKEN"] = "test-token-not-a-secret"
        try:
            payload = ci_run.build_payload(self.summary())
            posted = ci_run.post_status("o/r", "f" * 40, payload,
                                        transport=transport)
        finally:
            os.environ.pop("GITHUB_TOKEN", None)
        self.assertTrue(sent["url"].endswith("/repos/o/r/statuses/" + "f" * 40))
        self.assertIn(b'"context": "ci/external-runner"', sent["body"])
        self.assertEqual(sent["token"], "test-token-not-a-secret")
        self.assertEqual(posted["id"], 1)


class TestCommandLine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        suite = textwrap.dedent("""
            import unittest

            class T(unittest.TestCase):
                def test_ok(self):
                    self.assertEqual(1, 1)

            if __name__ == "__main__":
                unittest.main()
            """)
        self.sha = make_repo(self.tmp.name, {"tools/test_ok.py": suite})

    def run_main(self, *extra):
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = ci_run.main(["--root", self.tmp.name, *extra])
        return code, out.getvalue()

    def test_dry_run_success_exits_zero(self):
        code, out = self.run_main("--sha", self.sha, "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn('"state": "success"', out)

    def test_dry_run_failure_exits_one(self):
        with open(os.path.join(self.tmp.name, "tools", "test_ok.py"), "w") as h:
            h.write("import unittest\n\nclass T(unittest.TestCase):\n"
                    "    def test_bad(self):\n        self.assertEqual(1, 2)\n")
        subprocess.run(["git", "-C", self.tmp.name, "add", "-A"], check=True)
        subprocess.run(["git", "-C", self.tmp.name, "-c", "user.name=t",
                        "-c", "user.email=t@t", "commit", "-qm", "red"],
                       check=True)
        sha = ci_run.git(self.tmp.name, "rev-parse", "HEAD")
        code, out = self.run_main("--sha", sha, "--dry-run")
        self.assertEqual(code, 1)
        self.assertIn('"state": "failure"', out)

    def test_report_on_wrong_sha_exits_two(self):
        code, _ = self.run_main("--sha", "0" * 40, "--report")
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
