"""End-to-end tests use fake gh and isolated config; no network or real credentials."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from gh_context.config import wrap

FAKE_GH = """#!{python}
import json, os, sys
args = sys.argv[1:]
if args[:2] == ["auth", "token"]:
    print("test-token-for-" + args[args.index("--user") + 1])
elif args[:2] == ["auth", "switch"]:
    raise SystemExit(91)
elif args[:2] == ["auth", "status"]:
    print("native-global-account")
elif args == ["--version"]:
    print("fake native gh")
elif args == ["fail"]:
    print("native failure", file=sys.stderr)
    raise SystemExit(37)
elif args[:2] == ["api", "user"]:
    token = os.environ.get("GH_TOKEN") or os.environ.get("GH_ENTERPRISE_TOKEN", "")
    print(token.removeprefix("test-token-for-"))
elif len(args) > 1 and args[0] == "api" and args[1].startswith("repos/"):
    print(json.dumps({{"repository": args[1][6:], "permissions": {{"pull": True, "push": False}}}}))
else:
    print(json.dumps(args))
"""


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.native = self.root / "native-gh"
        self.native.write_text(FAKE_GH.format(python=sys.executable))
        self.native.chmod(0o755)
        self.config_path = self.root / "config.json"
        self.config_path.write_text(
            json.dumps(
                {
                    "real_gh": str(self.native),
                    "profiles": {
                        "personal": {"host": "github.com", "account": "personal-user"},
                        "work": {"host": "github.com", "account": "work-user"},
                    },
                    "defaults": {"github.com": "personal"},
                    "owners": {"github.com/example-company": "work"},
                }
            )
        )
        self.env = {
            key: value
            for key, value in os.environ.items()
            if key
            not in (
                "GH_TOKEN",
                "GITHUB_TOKEN",
                "GH_ENTERPRISE_TOKEN",
                "GITHUB_ENTERPRISE_TOKEN",
                "GH_HOST",
                "GH_REPO",
                "GH_CONTEXT",
                "GH_CONTEXT_CONFIG",
            )
        }
        self.env["GH_CONTEXT_CONFIG"] = str(self.config_path)
        # Run the package under test, including in subprocesses and installed wrappers.
        self.env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")

    def run_cli(self, *args, **kwargs):
        return subprocess.run(
            [sys.executable, "-m", "gh_context", *args],
            env=self.env,
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=15,
            **kwargs,
        )

    def test_routed_identity_and_read_only_diagnostics(self):
        before = self.config_path.read_bytes()
        result = self.run_cli("status", "--repo", "example-company/app", "--check")
        self.assertEqual(result.returncode, 0, result.stderr)
        status = json.loads(result.stdout)
        self.assertEqual(status["authenticated_as"], "work-user")
        self.assertEqual(status["access"]["permissions"], {"pull": True, "push": False})
        self.assertNotIn("test-token-for-", result.stdout)
        self.assertEqual(self.config_path.read_bytes(), before)

    def test_short_body_is_forwarded_unchanged(self):
        args = ["pr", "create", "-b", "Fixes https://github.com/example-company/app/issues/1"]
        result = self.run_cli(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), args)

    def test_forwarding_preserves_exit_status_and_stderr(self):
        result = self.run_cli("fail")
        self.assertEqual(result.returncode, 37)
        self.assertEqual(result.stderr.strip(), "native failure")
        self.assertEqual(result.stdout, "")

    def test_parallel_profiles_are_independent(self):
        children = []
        for profile in ("personal", "work"):
            children.append(
                subprocess.Popen(
                    [sys.executable, "-m", "gh_context", "api", "user"],
                    cwd=self.root,
                    env={**self.env, "GH_CONTEXT": profile},
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
            )
        try:
            for child, expected in zip(children, ("personal-user", "work-user")):
                stdout, stderr = child.communicate(timeout=15)
                self.assertEqual(child.returncode, 0, stderr)
                self.assertEqual(stdout.strip(), expected)
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                    child.wait()
        self.assertEqual(self.run_cli("auth", "status").stdout.strip(), "native-global-account")

    def test_explicit_token_precedence_and_unknown_profile(self):
        self.env["GH_TOKEN"] = "test-token-for-explicit-user"
        self.assertEqual(self.run_cli("api", "user").stdout.strip(), "explicit-user")
        self.env["GH_CONTEXT"] = "typo"
        result = self.run_cli("api", "user")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("test-token-for-", result.stderr)

    def test_transparent_wrapper_and_native_passthrough(self):
        directory = self.root / "bin"
        wrapper = wrap(directory)
        for arguments, expected in [
            (["api", "user"], "personal-user"),
            (["auth", "status"], "native-global-account"),
            (["--version"], "fake native gh"),
        ]:
            result = subprocess.run(
                [str(wrapper), *arguments],
                env=self.env,
                cwd=self.root,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), expected)
        result = subprocess.run(
            [str(wrapper), "context", "--repo", "example-company/app"],
            env=self.env,
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(json.loads(result.stdout)["account"], "work-user")

    def git_credential(self, request, operation="get"):
        return self.run_cli("git-credential", operation, input=request)

    def test_git_credential_routes_by_request_path(self):
        cases = [
            ("path=example-company/app.git\n", "work-user"),
            ("path=personal-owner/tool.git\n", "personal-user"),
            ("", "personal-user"),
        ]
        for path, account in cases:
            with self.subTest(path=path):
                result = self.git_credential(f"protocol=https\nhost=github.com\n{path}\n")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(
                    result.stdout,
                    f"username={account}\npassword=test-token-for-{account}\n",
                )

    def test_git_credential_owner_rule_beats_directory_rule(self):
        config = json.loads(self.config_path.read_text())
        config["directories"] = {str(self.root): "work"}
        config["owners"]["github.com/personal-user"] = "personal"
        self.config_path.write_text(json.dumps(config))
        result = self.git_credential("protocol=https\nhost=github.com\npath=personal-user/fork\n")
        self.assertEqual(
            result.stdout, "username=personal-user\npassword=test-token-for-personal-user\n"
        )
        result = self.git_credential("protocol=https\nhost=github.com\npath=other/repo\n")
        self.assertEqual(result.stdout, "username=work-user\npassword=test-token-for-work-user\n")

    def test_git_credential_declines_other_requests(self):
        for request, operation in [
            ("protocol=ssh\nhost=github.com\n", "get"),
            ("protocol=https\nhost=github.com\nusername=a\npassword=b\n", "store"),
            ("protocol=https\nhost=github.com\n", "erase"),
        ]:
            with self.subTest(request=request, operation=operation):
                result = self.git_credential(request, operation)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "")
        result = self.git_credential("protocol=https\nhost=github.com\n", "list")
        self.assertEqual(result.returncode, 1)

    def test_git_credential_keeps_explicit_token_precedence(self):
        self.env["GH_TOKEN"] = "test-token-for-explicit-user"
        result = self.git_credential("protocol=https\nhost=github.com\npath=example-company/app\n")
        self.assertEqual(
            result.stdout, "username=work-user\npassword=test-token-for-explicit-user\n"
        )

    def test_missing_config_is_actionable_and_native_auth_still_works(self):
        self.config_path.unlink()
        result = self.run_cli("status")
        self.assertEqual(result.returncode, 1)
        self.assertIn("init", result.stderr)
        native_directory = self.root / "native"
        native_directory.mkdir()
        (native_directory / "gh").symlink_to(self.native)
        self.env["PATH"] = str(native_directory) + os.pathsep + self.env["PATH"]
        result = self.run_cli("auth", "status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "native-global-account")


if __name__ == "__main__":
    unittest.main()
