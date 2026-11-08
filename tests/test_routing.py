import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from gh_context import core as router


class ContextTests(unittest.TestCase):
    def setUp(self):
        self.config = {
            "profiles": {
                "personal": {"host": "github.com", "account": "personal-user"},
                "work": {"host": "github.com", "account": "work-user"},
                "sqbu": {"host": "git.enterprise.example", "account": "enterprise-user"},
            },
            "defaults": {"github.com": "personal", "git.enterprise.example": "sqbu"},
            "owners": {
                "github.com/example-company": "work",
                "github.com/personal-user": "personal",
            },
            "directories": {"/test/work": "work", "/test/personal": "personal"},
        }
        self.remote = ""
        self.git_account = ""
        mock = patch.object(router, "git_value", side_effect=self.git_value)
        mock.start()
        self.addCleanup(mock.stop)

    def git_value(self, cwd, *args):
        return self.remote if args[-1] == "remote.origin.url" else self.git_account

    def resolve(self, args, cwd="/test/personal", env=None):
        return router.resolve(args, Path(cwd), env or {}, self.config)

    def test_work_directory_routes_without_global_switch(self):
        result = self.resolve(["api", "user"], "/test/work/repo")
        self.assertEqual(result["account"], "work-user")
        self.assertEqual(result["reason"], "working directory")
        self.assertEqual(self.resolve(["api", "user"])["account"], "personal-user")

    def test_explicit_work_targets_override_personal_directory(self):
        commands = [
            ["pr", "list", "-R", "example-company/client"],
            ["repo", "view", "example-company/client"],
            ["pr", "view", "https://github.com/example-company/client/pull/12"],
            ["api", "repos/example-company/client/pulls"],
            ["api", "--method", "GET", "/repos/example-company/client"],
            ["api", "https://api.github.com/repos/example-company/client"],
            ["context", "--repo=github.com/example-company/client"],
            ["pr", "list", "-Rexample-company/client"],
        ]
        for command in commands:
            with self.subTest(command=command):
                result = self.resolve(command)
                self.assertEqual(
                    (result["host"], result["account"], result["repository"]),
                    ("github.com", "work-user", "example-company/client"),
                )

    def test_explicit_personal_target_overrides_work_directory(self):
        result = self.resolve(["repo", "view", "personal-user/site"], "/test/work/repo")
        self.assertEqual(result["account"], "personal-user")

    def test_remote_owner_and_git_profile_cover_external_worktrees(self):
        self.remote = "git@github.com:example-company/client.git"
        self.assertEqual(self.resolve(["pr", "list"], "/tmp/worktree")["account"], "work-user")
        self.remote = "https://github.com/public-org/sdk.git"
        self.git_account = "work-user"
        self.assertEqual(self.resolve(["pr", "list"], "/tmp/worktree")["account"], "work-user")

    def test_enterprise_host_and_override_do_not_use_github_account(self):
        for command, env in [
            (["api", "user", "--hostname", "git.enterprise.example"], {}),
            (["api", "user"], {"GH_CONTEXT": "sqbu"}),
        ]:
            result = self.resolve(command, env=env)
            self.assertEqual(
                (result["host"], result["account"]), ("git.enterprise.example", "enterprise-user")
            )
        with self.assertRaises(router.ContextError):
            self.resolve(
                ["repo", "view", "github.com/example-company/client"], env={"GH_CONTEXT": "sqbu"}
            )

    def test_payload_urls_are_not_treated_as_command_targets(self):
        result = self.resolve(
            [
                "pr",
                "create",
                "--title",
                "Fix",
                "--body",
                "https://github.com/example-company/client/pull/1",
            ]
        )
        self.assertEqual(result["account"], "personal-user")

    def test_short_body_values_do_not_choose_the_account(self):
        for group in ("pr", "issue"):
            for action in ("create", "new", "edit", "comment"):
                for body in (
                    "Fixes https://github.com/example-company/other/issues/1",
                    "https://github.com/example-company/other/issues/1",
                    "--repo=example-company/other",
                ):
                    command = [group, action, "-b", body]
                    with self.subTest(command=command):
                        result = self.resolve(command)
                        self.assertEqual(result["account"], "personal-user")
                        self.assertIsNone(result["repository"])

    def test_short_body_preserves_checkout_and_explicit_targets(self):
        self.remote = "https://github.com/example-company/client.git"
        body = "https://github.com/personal-user/other/issues/1"
        for command in (
            ["pr", "create", "-b", body],
            ["issue", "create", "-b", body, "-R", "example-company/client"],
            ["pr", "comment", "-b", body, "https://github.com/example-company/client/pull/2"],
        ):
            with self.subTest(command=command):
                result = self.resolve(command)
                self.assertEqual(result["account"], "work-user")
                self.assertEqual(result["repository"], "example-company/client")

    def test_create_and_edit_short_option_values_are_not_targets(self):
        payload = "https://github.com/example-company/other/issues/1"
        for group in ("pr", "issue"):
            for action in ("create", "new", "edit"):
                flags = ["-m"]
                if action == "edit":
                    flags += [
                        "--add-assignee",
                        "--remove-assignee",
                        "--add-label",
                        "--remove-label",
                        "--add-project",
                        "--remove-project",
                    ]
                    if group == "pr":
                        flags += ["-B", "--add-reviewer", "--remove-reviewer"]
                else:
                    flags += ["-a", "-l", "-p", "-T", "--milestone", "--project", "--recover"]
                    if group == "pr":
                        flags += ["-B", "-r"]
                for flag in flags:
                    with self.subTest(group=group, action=action, flag=flag):
                        result = self.resolve([group, action, flag, payload])
                        self.assertEqual(result["account"], "personal-user")
                        self.assertIsNone(result["repository"])

    def test_boolean_short_options_preserve_positional_urls(self):
        url = "https://github.com/example-company/client/pull/2"
        for command in (
            ["pr", "merge", "-m", url],
            ["pr", "merge", "-r", url],
            ["pr", "review", "-a", url],
        ):
            with self.subTest(command=command):
                result = self.resolve(command)
                self.assertEqual(result["account"], "work-user")
                self.assertEqual(result["repository"], "example-company/client")

    def test_mutating_repo_commands_use_the_explicit_owner(self):
        for action in ("create", "delete", "archive", "edit", "sync"):
            result = self.resolve(["repo", action, "example-company/app"])
            self.assertEqual(result["account"], "work-user")
        self.assertEqual(self.resolve(["repo", "create", "new-app"])["account"], "personal-user")

    def test_host_conflicts_and_embedded_credentials_fail_before_authentication(self):
        for command in [
            [
                "api",
                "https://api.github.com/repos/example-company/app",
                "--hostname",
                "git.enterprise.example",
            ],
            [
                "repo",
                "view",
                "github.com/example-company/app",
                "--hostname",
                "git.enterprise.example",
            ],
            ["api", "https://secret@example.com/repos/team/app"],
            ["repo", "view", "https://secret@example.com/team/app"],
            ["repo", "view", "https://github.com/team/.."],
        ]:
            with self.subTest(command=command), self.assertRaises(router.ContextError) as error:
                self.resolve(command)
            self.assertNotIn("secret", str(error.exception))

    def test_profile_override_establishes_host_for_unqualified_target(self):
        self.remote = "https://git.enterprise.example/team/app.git"
        result = self.resolve(
            ["pr", "list", "-R", "example-company/app"], env={"GH_CONTEXT": "work"}
        )
        self.assertEqual((result["host"], result["account"]), ("github.com", "work-user"))

    def test_api_placeholders_and_directory_boundaries(self):
        self.remote = "https://github.com/example-company/app.git"
        result = self.resolve(["api", "repos/{owner}/{repo}/pulls"])
        self.assertEqual(result["repository"], "example-company/app")
        self.remote = ""
        result = self.resolve(["api", "user"], "/test/work-copy")
        self.assertEqual(result["account"], "personal-user")
        self.config["directories"]["/test/work/personal"] = "personal"
        result = self.resolve(["api", "user"], "/test/work/personal/repo")
        self.assertEqual(result["account"], "personal-user")

    def test_unknown_host_never_falls_back_to_another_stored_account(self):
        result = self.resolve(["api", "user", "--hostname", "unknown.example"])
        self.assertIsNone(result["account"])
        with patch.object(router.subprocess, "run") as run, self.assertRaises(router.ContextError):
            router.authenticated_env(result, {}, "/native/gh")
        run.assert_not_called()

    def test_gh_repo_and_explicit_account_overrides(self):
        result = self.resolve(["pr", "list"], env={"GH_REPO": "example-company/client"})
        self.assertEqual(result["account"], "work-user")
        result = self.resolve(["api", "graphql"], env={"GH_CONTEXT": "work"})
        self.assertEqual(result["account"], "work-user")
        with self.assertRaises(router.ContextError):
            self.resolve(["api", "user"], env={"GH_CONTEXT": "unknown"})

    def test_tokens_are_only_in_child_environment_and_not_global_state(self):
        context = self.resolve(["api", "user"], "/test/work")
        original = {"PATH": "/bin"}
        with patch.object(
            router.subprocess,
            "run",
            return_value=subprocess.CompletedProcess([], 0, stdout="private-test-token\n"),
        ) as run:
            result = router.authenticated_env(context, original, "/native/gh")
        self.assertEqual(result["GH_TOKEN"], "private-test-token")
        self.assertEqual(original, {"PATH": "/bin"})
        command = run.call_args.args[0]
        self.assertEqual(
            command,
            ["/native/gh", "auth", "token", "--hostname", "github.com", "--user", "work-user"],
        )
        self.assertNotIn("private-test-token", json.dumps(context))
        self.assertNotIn("private-test-token", " ".join(command))
        self.assertEqual(result["GIT_CONFIG_COUNT"], "2")
        self.assertEqual(result["GIT_CONFIG_KEY_0"], "credential.https://github.com.helper")
        self.assertEqual(result["GIT_CONFIG_VALUE_0"], "")
        self.assertEqual(result["GIT_CONFIG_VALUE_1"], "!/native/gh auth git-credential")

    def test_child_git_configuration_preserves_existing_settings(self):
        env = {
            "GH_TOKEN": "explicit-token",
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "user.name",
            "GIT_CONFIG_VALUE_0": "Custom",
        }
        result = router.authenticated_env(self.resolve(["api", "user"], env=env), env, "/native/gh")
        self.assertEqual(result["GIT_CONFIG_COUNT"], "3")
        self.assertEqual(result["GIT_CONFIG_KEY_0"], "user.name")
        self.assertEqual(result["GIT_CONFIG_VALUE_0"], "Custom")
        self.assertEqual(result["GIT_CONFIG_VALUE_1"], "")
        self.assertEqual(env["GIT_CONFIG_COUNT"], "1")

    def test_explicit_environment_token_is_preserved(self):
        env = {"GH_TOKEN": "explicit-token"}
        context = self.resolve(["api", "user"], env=env)
        with patch.object(router.subprocess, "run") as run:
            result = router.authenticated_env(context, env, "/native/gh")
            run.assert_not_called()
        self.assertEqual(result["GH_TOKEN"], "explicit-token")
        self.assertEqual(context["token_source"], "GH_TOKEN")
        self.assertNotIn("explicit-token", json.dumps(context))

    def test_missing_token_fails_without_fallback_or_secret_errors(self):
        context = self.resolve(["api", "user"], "/test/work")
        with patch.object(
            router.subprocess,
            "run",
            return_value=subprocess.CompletedProcess(
                [], 1, stdout="private-output", stderr="private-error"
            ),
        ) as run:
            with self.assertRaises(router.ContextError) as raised:
                router.authenticated_env(context, {}, "/native/gh")
            self.assertEqual(run.call_count, 1)
        self.assertNotIn("private", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
