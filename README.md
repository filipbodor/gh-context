# gh-context

Choose the right GitHub CLI account for each command, without switching the
globally active account.

Personal and work accounts can share `github.com`. With native `gh auth switch`,
switching in one terminal changes the account used by other sessions. `gh-context`
selects an existing account from the command target or working directory, then
passes its credentials only to that command. Concurrent terminals, scripts, and
coding agents can use different accounts.

```sh
# Explicit target selects the matching account, even from another project.
gh-context pr list --repo example-company/app

# Inspect the decision without retrieving tokens or making API requests.
gh-context status --repo example-company/app

# Optional: keep typing gh after installing the wrapper.
gh-context wrap
gh pr list --repo example-company/app
gh context --check
```

This is an independent wrapper around GitHub CLI. No AI agent is required.

## Install

Requires **Python 3.11+, Git, and [GitHub CLI](https://cli.github.com/)** on macOS
or Linux. Install into an isolated environment with [uv](https://docs.astral.sh/uv/):

```sh
uv tool install git+https://github.com/filipbodor/gh-context.git
gh-context init
```

Alternatively, clone the repository and run `pipx install .`.

Log in to each account with native `gh auth login` if you have not already done so.
Use `gh auth status` to see stored accounts. Edit the generated configuration at
`~/.config/gh-context/config.json`, replacing the example account names and rules:

```json
{
  "profiles": {
    "personal": {"host": "github.com", "account": "your-personal-login"},
    "work": {"host": "github.com", "account": "your-work-login"}
  },
  "defaults": {"github.com": "personal"},
  "owners": {
    "github.com/example-company": "work",
    "github.com/your-personal-login": "personal"
  },
  "directories": {"~/Developer/work": "work"}
}
```

Configuration contains **account names and routing rules, never tokens**. Credentials
stay in the existing `gh` credential store. `init` creates a private file and refuses
to overwrite existing configuration. Remove unused example profiles and rules.

Set `GH_CONTEXT_CONFIG` for a custom config file; `XDG_CONFIG_HOME` is also supported.
An optional `real_gh` absolute executable path overrides automatic native CLI discovery.

## Routing

The first matching rule wins:

1. `GH_CONTEXT` explicitly selects a configured profile.
2. A repository owner rule matches the resolved command target.
3. `git config github.account` matches a configured account on that host.
4. The most specific directory rule matches the current working directory.
5. Git's URL-scoped `credential.username` matches a configured account.
6. The configured default for the target host applies.

An explicit repository or URL takes priority over `GH_REPO` and the checkout's
`origin` when identifying the target. Supported target forms include `--repo`/`-R`,
`gh repo view|clone|fork|create|delete|archive|unarchive|edit|sync OWNER/REPO`, PR/issue/run/release URLs, and REST
`gh api repos/OWNER/REPO/...` endpoints. `--hostname`, full enterprise URLs, and
SSH/HTTPS origins identify the host. Conflicting explicit hosts fail before authentication.

GraphQL bodies, search filters, shell aliases, and extension-specific arguments are
not parsed for account selection. Run those commands from the appropriate checkout
or set a profile explicitly:

```sh
GH_CONTEXT=work gh-context api graphql -f query='query { viewer { login } }'
```

Add enterprise profiles using their actual hostname and configure a default or owner
rule for that host. Hosted enterprise domains ending in `.ghe.com` use `GH_TOKEN`;
other enterprise hosts use `GH_ENTERPRISE_TOKEN`.

Explicit token environment variables retain native `gh` precedence and override
stored credentials. `status` reports that token source without displaying its value;
`status --check` reports the identity actually authenticated by the server.

## Transparent gh wrapper

`gh-context wrap` installs a small launcher at `~/.local/bin/gh`. Put that directory
before native `gh` in `PATH`; run `rehash` or `hash -r` in existing shells if needed.
Use `--bin-dir PATH` to choose another directory. Existing executables and symlinks
are preserved. Native CLI discovery skips gh-context's managed launcher.

Account management (`gh auth ...`), configuration, aliases, and help retain native
semantics. In particular, `gh auth status` shows native gh's global selection;
**`gh context` shows this wrapper's per-command selection**. Native `gh status`
continues to work as usual.

For Git processes started by `gh`, such as clones and PR checkouts, an HTTPS
credential helper is supplied only in the child environment. Ordinary `git`
commands, commit identity, signing, and SSH keys are unchanged.

To remove the wrapper and package:

```sh
gh-context unwrap
uv tool uninstall gh-context
```

Configuration and stored credentials are preserved. The tool never logs in,
switches accounts, retries under another identity, or grants repository permissions.

## Coding agents

The optional [agent skill](skills/github-context/SKILL.md) explains routing and
access diagnostics. Copy or link its directory into your agent's personal skill
directory, such as `~/.codex/skills/` or `~/.claude/skills/`, without replacing an
existing skill. Routing itself is deterministic Python code and works without it.

GitHub MCP connections and browser sessions authenticate independently. This tool
routes local CLI processes only; remote/cloud agents need their own installation
and credentials. No account configuration is discovered from untrusted repository
files: configure rules in your local config or Git configuration deliberately.

## Development

```sh
uv venv --python 3.11
uv pip install -e .
.venv/bin/python -m unittest discover -s tests -v
uvx ruff check .
uvx ruff format --check .
uv build
```

Tests use synthetic accounts and a fake native CLI; they do not need tokens or
network access. CI tests Python 3.11 and 3.14 on macOS and Linux and builds the wheel
and source distribution. Windows is not currently supported.

MIT licensed. Contributions that improve routing correctness, diagnostics, and
installation are welcome; include a regression test for changed behavior.
