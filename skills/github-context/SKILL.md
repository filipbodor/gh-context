---
name: github-context
description: Select and verify the correct GitHub CLI account for personal, work, or enterprise repositories using an installed gh-context router. Use for cross-account repository work and authentication or repository-not-found failures.
---

# GitHub account context

Use the installed `gh-context` CLI, or `gh` from PATH when its optional wrapper is
installed. Routing uses the command target, Git configuration, directory rules, and
host defaults. It selects credentials for the child process without changing native
gh's globally active account. Account names and rules belong in the user's local config.

- Inspect with `gh-context status`; add `--check` to verify authenticated identity
  and repository access. With the wrapper, use `gh context [--check]`.
- Pass explicit targets when operating outside the checkout:
  `gh-context status --check --repo HOST/OWNER/REPO`.
- For GraphQL, search, aliases, or extensions whose targets cannot be inferred,
  run from the correct checkout or use `GH_CONTEXT=PROFILE gh-context ...`.
- Do not fix routine routing with `gh auth switch`: it changes shared state.
  Native `gh auth status` reports the global account, not the routed command identity.
- Explicit token environment variables take precedence. Do not print their values,
  read tokens manually, or put credentials in command arguments or repository files.
- GitHub MCP connections and browser sessions use independent authentication. A
  connector's access error does not prove that the routed CLI account lacks access.
  Prefer the routed CLI for verification when appropriate to the user's task.

Ordinary `git` uses its own credential configuration unless a repository or Git
config opts in to `gh-context git-credential`; then HTTPS pushes and fetches follow
the same routing, including owner rules for personal forks.

The router does not change ordinary Git signing or author identity, switch browser
accounts, grant permissions, or provision remote/cloud environments. Run only the
GitHub operations authorized by the user; installing this skill grants no extra scope.
