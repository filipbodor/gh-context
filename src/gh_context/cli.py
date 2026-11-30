"""CLI entrypoint, optional transparent wrapper, and read-only context checks."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from gh_context import __version__
from gh_context.config import ContextError, config_path, find_gh, init_config, load, unwrap, wrap
from gh_context.core import authenticated_env, credential_request, git_credential, resolve

HELP = """gh-context: select GitHub CLI credentials for each command.

  gh-context init                  Write an example config; never overwrite it
  gh-context status [--check]       Explain routing; optionally verify access
  gh-context status --repo HOST/OWNER/REPO
  gh-context wrap [--bin-dir PATH]  Install a transparent gh wrapper
  gh-context unwrap [--bin-dir PATH]
  gh-context git-credential get     Git HTTPS credential helper using the same routing
  gh-context pr list --repo OWNER/REPO
  GH_CONTEXT=work gh-context api graphql ...

With the optional wrapper installed, use gh normally and gh context to inspect it.
Configuration: $GH_CONTEXT_CONFIG or $XDG_CONFIG_HOME/gh-context/config.json
"""
PASSTHROUGH = {
    "auth",
    "help",
    "version",
    "--version",
    "--help",
    "-h",
    "completion",
    "config",
    "alias",
}


def check(context, env, native):
    child = authenticated_env(context, env, native)
    result = subprocess.run(
        [native, "api", "user", "--jq", ".login"],
        env=child,
        capture_output=True,
        text=True,
        timeout=20,
    )
    if result.returncode:
        raise ContextError("authentication check failed; check network access and gh auth login")
    context["authenticated_as"] = result.stdout.strip()
    if context["repository"]:
        result = subprocess.run(
            [
                native,
                "api",
                "repos/" + context["repository"],
                "--jq",
                "{repository: .full_name, permissions: .permissions}",
            ],
            env=child,
            capture_output=True,
            text=True,
            timeout=20,
        )
        if result.returncode:
            raise ContextError("selected account cannot read this repository; check its access")
        try:
            context["access"] = json.loads(result.stdout)
        except ValueError:
            raise ContextError("unexpected access-check response from native gh") from None


def main(args=None):
    args = list(sys.argv[1:] if args is None else args)
    wrapped = Path(sys.argv[0]).name == "gh"
    try:
        if not wrapped and (not args or args[0] in ("--help", "-h")):
            print(HELP)
            return 0
        if not wrapped and args[0] == "--version":
            print(f"gh-context {__version__}")
            return 0
        path = config_path()
        if not wrapped and args[0] == "init":
            if len(args) != 1:
                raise ContextError("usage: gh-context init")
            init_config(path)
            print(
                f"Created {path}; replace the example logins with accounts already saved by gh auth login"
            )
            return 0
        if not wrapped and args[0] in ("wrap", "unwrap"):
            parser = argparse.ArgumentParser(prog="gh-context " + args[0])
            parser.add_argument("--bin-dir", type=Path, default=Path.home() / ".local/bin")
            options = parser.parse_args(args[1:])
            if args[0] == "wrap":
                find_gh(load(path))
                target = wrap(options.bin_dir.expanduser().resolve())
                print(
                    f"Installed {target}; place its directory before native gh in PATH (rehash in existing shells)"
                )
            else:
                print(
                    f"Removed {unwrap(options.bin_dir.expanduser().resolve())}; configuration and credentials preserved"
                )
            return 0
        if not wrapped and args[0] == "git-credential":
            # Git calls helpers with get, store, or erase; tokens stay in gh's store.
            if len(args) != 2 or args[1] not in ("get", "store", "erase"):
                raise ContextError("usage: gh-context git-credential get|store|erase")
            request = sys.stdin.read()
            if args[1] != "get":
                return 0
            config = load(path)
            sys.stdout.write(
                git_credential(
                    credential_request(request),
                    Path.cwd().resolve(),
                    os.environ,
                    config,
                    find_gh(config),
                )
            )
            return 0
        # Native account-management/help commands work even before configuration exists.
        if args and args[0] in PASSTHROUGH:
            native = find_gh(load(path) if path.exists() else {})
            os.execve(native, [native, *args], os.environ.copy())
        config = load(path)
        is_status = (wrapped and args and args[0] == "context") or (
            not wrapped and args[0] in ("status", "context")
        )
        if is_status:
            parser = argparse.ArgumentParser(prog="gh context" if wrapped else "gh-context status")
            parser.add_argument("--check", action="store_true")
            parser.add_argument("--repo", "-R")
            parser.add_argument("--hostname")
            options = parser.parse_args(args[1:])
            target = []
            if options.repo:
                target += ["--repo", options.repo]
            if options.hostname:
                target += ["--hostname", options.hostname]
            context = resolve(target, Path.cwd().resolve(), os.environ, config)
            context["config"] = str(path)
            if options.check:
                check(context, os.environ, find_gh(config))
            print(json.dumps(context, indent=2))
            return 0
        native = find_gh(config)
        context = resolve(args, Path.cwd().resolve(), os.environ, config)
        child = authenticated_env(context, os.environ, native)
        os.execve(native, [native, *args], child)
    except ContextError as error:
        print(f"gh-context: {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
        # Native token lookup output and malformed config values can contain secrets.
        print(
            "gh-context: routing failed; check local configuration and native gh availability",
            file=sys.stderr,
        )
        return 1
    except KeyboardInterrupt:
        return 130
