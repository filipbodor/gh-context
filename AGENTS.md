# gh-context

Read README.md for setup and docs/reference.md for routing precedence and the CLI boundary.

- Keep runtime dependencies empty and Python 3.11 compatibility.
- Never store tokens, real account mappings, internal hosts, or local paths in this repo.
  Examples and tests use synthetic identities.
- Preserve native gh arguments, exit status, explicit token precedence, and account
  management. Routing must not mutate global authentication state or retry another account.
- Do not infer targets from PR bodies or GraphQL payloads. Add regression tests for
  changes to supported target parsing, config precedence, and wrapper installation.
- Run `python -m unittest discover -s tests -v` in the installed development environment,
  `ruff check .`, `ruff format --check .`, and `python -m build` for packaging changes.
- Remote checks must be read-only and explicitly scoped to the intended account/repo.
