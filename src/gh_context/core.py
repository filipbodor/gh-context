#!/usr/bin/env python3
"""Select gh credentials per command without changing gh's active account."""

import os
import re
import shlex
import subprocess
from pathlib import Path
from urllib.parse import urlparse

from gh_context.config import ContextError

TOKEN_KEYS = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")


def git_value(cwd, *args):
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
        timeout=10,
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def repository(value, default_host="github.com"):
    if not value:
        return None
    if re.match(r"git@[^:]+:", value):
        hostname, path = value[4:].split(":", 1)
    elif "://" in value:
        parsed = urlparse(value)
        if (
            parsed.scheme not in ("https", "ssh")
            or parsed.password
            or (parsed.scheme == "https" and parsed.username)
        ):
            raise ContextError("repository URLs must use HTTPS/SSH without embedded credentials")
        hostname, path = parsed.hostname, parsed.path.strip("/")
        if hostname == "api.github.com":
            hostname = "github.com"
        path = re.sub(r"^api/v3/", "", path)
        path = re.sub(r"^repos/", "", path)
    else:
        parts = value.strip("/").split("/")
        hostname = parts.pop(0) if len(parts) >= 3 and "." in parts[0] else default_host
        path = "/".join(parts)
    parts = path.strip("/").split("/")
    if not hostname or len(parts) < 2 or not all(parts[:2]):
        return None
    owner, name = parts[0], parts[1].removesuffix(".git")
    if not all(
        re.fullmatch(r"[a-zA-Z0-9_.-]+", part) and part not in (".", "..") for part in (owner, name)
    ):
        raise ContextError("cannot resolve repository target; use --repo host/owner/repo")
    return hostname.lower(), owner, name


def targets(args):
    """Read command targets, excluding PR bodies, fields, and other option values."""
    repo, host, positional = None, None, []
    with_values = {
        "--method",
        "-X",
        "--header",
        "-H",
        "--field",
        "-F",
        "--raw-field",
        "-f",
        "--jq",
        "-q",
        "--template",
        "-t",
        "--input",
        "--cache",
        "--json",
        "--body",
        "-b",
        "--body-file",
        "--title",
        "--head",
        "--base",
        "--label",
        "--reviewer",
        "--assignee",
        "--milestone",
        "--project",
        "--recover",
        "--add-assignee",
        "--remove-assignee",
        "--add-label",
        "--remove-label",
        "--add-project",
        "--remove-project",
        "--add-reviewer",
        "--remove-reviewer",
        "--limit",
        "-L",
        "--search",
        "-S",
    }
    # Short flags are command-specific: -m is a milestone on create/edit, but
    # a boolean merge strategy on `pr merge`; -a is boolean on `pr review`.
    create_values = {"-a", "-l", "-m", "-p", "-T"}
    short_values = {
        ("pr", "create"): create_values | {"-B", "-r"},
        ("pr", "new"): create_values | {"-B", "-r"},
        ("pr", "edit"): {"-B", "-m"},
        ("issue", "create"): create_values,
        ("issue", "new"): create_values,
        ("issue", "edit"): {"-m"},
    }
    index = 0
    while index < len(args):
        item = args[index]
        if item == "--":
            break
        if item in ("-R", "--repo", "--hostname"):
            index += 1
            if index < len(args):
                if item == "--hostname":
                    host = args[index]
                else:
                    repo = args[index]
        elif item.startswith("--repo="):
            repo = item.split("=", 1)[1]
        elif item.startswith("--hostname="):
            host = item.split("=", 1)[1]
        elif item.startswith("-R") and len(item) > 2:
            repo = item[2:].lstrip("=")
        elif item in with_values or item in short_values.get(tuple(positional[:2]), ()):
            index += 1
        elif not item.startswith("-"):
            positional.append(item)
        index += 1
    endpoint = positional[1] if len(positional) > 1 and positional[0] == "api" else ""
    if endpoint:
        if endpoint.startswith(("https://", "http://")):
            parsed = urlparse(endpoint)
            url_host = "github.com" if parsed.hostname == "api.github.com" else parsed.hostname
            if parsed.scheme != "https" or parsed.username or parsed.password:
                raise ContextError("API URLs must use HTTPS without embedded credentials")
            if host and host.lower() != url_host:
                raise ContextError("--hostname conflicts with the API URL")
            host = url_host
        match = re.search(r"(?:^|/)repos/([^/]+/[^/?]+)", endpoint)
        if match:
            repo = match.group(1)
    if not repo and len(positional) > 2:
        if positional[0] == "repo" and positional[1] in (
            "view",
            "clone",
            "fork",
            "create",
            "delete",
            "archive",
            "unarchive",
            "edit",
            "sync",
        ):
            if "/" in positional[2]:
                repo = positional[2]
        elif positional[0] in ("pr", "issue", "run", "release") and "://" in positional[2]:
            repo = positional[2]
    return repo, host


def resolve(args, cwd, env, config):
    target, explicit_host = targets(args)
    remote = git_value(cwd, "config", "--get", "remote.origin.url")
    current_repo = repository(remote)
    profile = env.get("GH_CONTEXT")
    if profile and profile not in config["profiles"]:
        raise ContextError("unknown GH_CONTEXT; choose " + ", ".join(config["profiles"]))
    host = (
        explicit_host
        or env.get("GH_HOST")
        or (config["profiles"][profile]["host"] if profile else None)
        or (current_repo[0] if current_repo else "github.com")
    )
    host = host.lower()
    if target and current_repo:
        target = target.replace("{owner}", current_repo[1]).replace("{repo}", current_repo[2])
    selected_repo = repository(target or env.get("GH_REPO"), host)
    if target and not selected_repo:
        raise ContextError("cannot resolve repository target; use --repo host/owner/repo")
    if selected_repo:
        if explicit_host and selected_repo[0] != explicit_host.lower():
            raise ContextError("--hostname conflicts with the repository target")
        host = selected_repo[0]
    elif current_repo and current_repo[0] == host:
        selected_repo = current_repo
    reason = "GH_CONTEXT override"
    if profile:
        if config["profiles"][profile]["host"] != host:
            raise ContextError("GH_CONTEXT host conflicts with the command target")
    else:
        owner_key = f"{host}/{selected_repo[1].lower()}" if selected_repo else ""
        profile = config["owners"].get(owner_key)
        reason = "repository owner"
        if not profile:
            account = git_value(cwd, "config", "--get", "github.account")
            profile = next(
                (
                    name
                    for name, entry in config["profiles"].items()
                    if entry["host"] == host and entry["account"] == account
                ),
                None,
            )
            reason = "git config github.account"
        if not profile:
            directories = [
                (Path(directory).expanduser().resolve(), candidate)
                for directory, candidate in config["directories"].items()
            ]
            for base, candidate in sorted(directories, key=lambda pair: -len(pair[0].parts)):
                if (cwd == base or base in cwd.parents) and config["profiles"][candidate][
                    "host"
                ] == host:
                    profile, reason = candidate, "working directory"
                    break
        if not profile:
            account = git_value(
                cwd, "config", "--get-urlmatch", "credential.username", "https://" + host
            )
            profile = next(
                (
                    name
                    for name, entry in config["profiles"].items()
                    if entry["host"] == host and entry["account"] == account
                ),
                None,
            )
            reason = "Git credential profile"
        if not profile:
            profile, reason = config["defaults"].get(host), "host default"
    account = config["profiles"][profile]["account"] if profile else None
    keys = TOKEN_KEYS[:2] if host == "github.com" or host.endswith(".ghe.com") else TOKEN_KEYS[2:]
    inherited = next((key for key in keys if env.get(key)), None)
    return {
        "host": host,
        "account": account,
        "profile": profile,
        "reason": reason,
        "repository": "/".join(selected_repo[1:]) if selected_repo else None,
        "token_source": inherited or ("gh credential store" if account else "gh default"),
    }


def credential_request(text):
    """Parse Git credential helper input up to the first blank line."""
    fields = {}
    for line in text.splitlines():
        if not line:
            break
        key, separator, value = line.partition("=")
        if separator:
            fields[key] = value
    return fields


def git_credential(fields, cwd, env, config, real_gh):
    """Return Git credential helper output for an HTTPS request, or "" to decline it."""
    if fields.get("protocol") != "https" or not fields.get("host"):
        return ""
    host = fields["host"].lower()
    # Git sends the repository path only with credential.useHttpPath; without it, the
    # owner rule cannot apply and the checkout, Git config, and directory rules decide.
    parts = fields.get("path", "").strip("/").split("/")
    if len(parts) >= 2 and all(parts[:2]):
        target = ["--repo", f"{host}/{parts[0]}/{parts[1]}"]
    else:
        target = ["--hostname", host]
    context = resolve(target, cwd, env, config)
    child = authenticated_env(context, env, real_gh)
    key = (
        context["token_source"]
        if context["token_source"] in TOKEN_KEYS
        else "GH_TOKEN"
        if host == "github.com" or host.endswith(".ghe.com")
        else "GH_ENTERPRISE_TOKEN"
    )
    username = context["account"] or "x-access-token"
    return f"username={username}\npassword={child[key]}\n"


def authenticated_env(context, env, real_gh):
    child = env.copy()
    child["GH_HOST"] = context["host"]
    if not context["account"]:
        if context["token_source"] not in TOKEN_KEYS:
            raise ContextError(
                "no account rule for this host; configure a default or use GH_CONTEXT"
            )
    if context["token_source"] not in TOKEN_KEYS:
        clean = {key: value for key, value in env.items() if key not in TOKEN_KEYS}
        token = subprocess.run(
            [real_gh, "auth", "token", "--hostname", context["host"], "--user", context["account"]],
            env=clean,
            capture_output=True,
            text=True,
            timeout=15,
        )
        if token.returncode or not token.stdout.strip():
            raise ContextError(
                f"no stored token for {context['account']} on {context['host']}; use gh auth login"
            )
        key = (
            "GH_TOKEN"
            if context["host"] == "github.com" or context["host"].endswith(".ghe.com")
            else "GH_ENTERPRISE_TOKEN"
        )
        child[key] = token.stdout.strip()
    # Git processes started by gh (clone/checkout) must use the same selected token.
    count = int(child.get("GIT_CONFIG_COUNT", "0"))
    for helper in ("", "!" + shlex.quote(real_gh) + " auth git-credential"):
        child[f"GIT_CONFIG_KEY_{count}"] = f"credential.https://{context['host']}.helper"
        child[f"GIT_CONFIG_VALUE_{count}"] = helper
        count += 1
    child["GIT_CONFIG_COUNT"] = str(count)
    return child
