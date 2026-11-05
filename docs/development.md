# Development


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
