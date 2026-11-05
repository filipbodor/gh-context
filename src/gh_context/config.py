"""Local configuration and native gh discovery. No credentials are stored here."""

import json
import os
import re
import sys
from pathlib import Path

MARKER = "# Managed by gh-context."


class ContextError(Exception):
    """An actionable error that contains no credential command output."""


def config_path(env=None):
    env = os.environ if env is None else env
    if env.get("GH_CONTEXT_CONFIG"):
        return Path(env["GH_CONTEXT_CONFIG"]).expanduser()
    return Path(env.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "gh-context/config.json"


def validate(config):
    if not isinstance(config, dict) or set(config) - {
        "profiles",
        "defaults",
        "owners",
        "directories",
        "real_gh",
    }:
        raise ContextError("unsupported config keys; see the example configuration")
    profiles = config.get("profiles")
    if not isinstance(profiles, dict) or not profiles:
        raise ContextError("config must define at least one profile")
    for name, entry in profiles.items():
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", name) or not isinstance(entry, dict):
            raise ContextError("invalid profile name or definition")
        if set(entry) != {"host", "account"} or not all(isinstance(v, str) for v in entry.values()):
            raise ContextError("each profile must contain only host and account strings")
        if not re.fullmatch(r"[a-zA-Z0-9.-]+", entry["host"]) or not re.fullmatch(
            r"[a-zA-Z0-9_-]+", entry["account"]
        ):
            raise ContextError(
                "profile hosts and account names must not contain URLs or credentials"
            )
        entry["host"] = entry["host"].lower()
    for field in ("defaults", "owners", "directories"):
        config.setdefault(field, {})
        if not isinstance(config[field], dict):
            raise ContextError(f"{field} must be a mapping")
        for key, profile in config[field].items():
            if (
                not isinstance(key, str)
                or not key
                or not isinstance(profile, str)
                or profile not in profiles
            ):
                raise ContextError(f"{field} contains an invalid key or unknown profile")
            if field in ("defaults", "owners"):
                host = key.split("/", 1)[0].lower()
                if host != profiles[profile]["host"]:
                    raise ContextError(f"{field} rule and profile host do not match")
            if field == "owners" and (key.count("/") != 1 or not key.split("/")[1]):
                raise ContextError("owner rules must use host/owner keys")
            if field == "directories" and not Path(key).expanduser().is_absolute():
                raise ContextError("directory rules must use absolute paths or ~/ paths")
        if field != "directories":
            config[field] = {key.lower(): value for key, value in config[field].items()}
    if "real_gh" in config and (not isinstance(config["real_gh"], str) or not config["real_gh"]):
        raise ContextError("real_gh must be an executable path")
    return config


def load(path):
    try:
        return validate(json.loads(path.read_text()))
    except FileNotFoundError:
        raise ContextError(
            "configuration missing; run gh-context init, then edit its account mappings"
        ) from None
    except (OSError, ValueError):
        raise ContextError("cannot read config JSON; check the local configuration file") from None


def managed(path):
    try:
        with path.open("rb") as stream:
            return MARKER.encode() in stream.read(512)
    except OSError:
        return False


def find_gh(config, env=None):
    env = os.environ if env is None else env
    explicit = config.get("real_gh")
    if explicit:
        candidate = Path(explicit).expanduser()
        if not candidate.is_absolute():
            raise ContextError("real_gh must be an absolute executable path")
        candidates = [candidate]
    else:
        candidates = [
            Path(directory) / "gh"
            for directory in env.get("PATH", "").split(os.pathsep)
            if directory
        ]
    launcher = Path(sys.argv[0]).resolve()
    for path in candidates:
        if (
            path.is_file()
            and os.access(path, os.X_OK)
            and path.resolve() != launcher
            and not managed(path)
        ):
            return str(path.resolve())
    raise ContextError(
        "native gh not found; install GitHub CLI or set real_gh to its absolute path"
    )


def init_config(path):
    example = Path(__file__).with_name("example.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise ContextError(
            "existing configuration preserved; edit it instead of running init"
        ) from None
    with os.fdopen(descriptor, "w") as stream:
        stream.write(example.read_text())


def wrap(bin_dir):
    if os.name != "posix":
        raise ContextError("automatic gh wrapping currently supports macOS and Linux")
    target = bin_dir / "gh"
    if target.is_symlink() or (target.exists() and not managed(target)):
        raise ContextError("existing gh executable preserved; choose another --bin-dir")
    if "\n" in sys.executable or " " in sys.executable:
        raise ContextError("wrapper requires a Python interpreter path without spaces or newlines")
    bin_dir.mkdir(parents=True, exist_ok=True)
    # The interpreter belongs to the tool's isolated installation, not the user's project.
    body = (
        f"#!{sys.executable}\n{MARKER}\nfrom gh_context.cli import main\nraise SystemExit(main())\n"
    )
    if target.exists():
        target.write_text(body)
    else:
        with target.open("x") as stream:
            stream.write(body)
    target.chmod(0o755)
    return target


def unwrap(bin_dir):
    target = bin_dir / "gh"
    if target.is_symlink() or not managed(target):
        raise ContextError("only a gh-context-managed wrapper can be removed")
    target.unlink()
    return target
