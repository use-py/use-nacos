# Contributing to use-nacos

Thanks for helping out. This guide covers the local workflow for this repository.

## Prerequisites

- Python 3.11 or newer (the CI matrix runs 3.11 and 3.12)
- [uv](https://docs.astral.sh/uv/) for dependency and environment management
- A running Nacos server only if you want to run the integration tests

## Set up the environment

```shell
git clone git@github.com:use-py/use-nacos.git
cd use-nacos
uv sync --group test
```

`uv sync` alone installs only runtime dependencies; the test and lint tooling
(`pytest`, `black`, `isort`, `flake8`) lives in the `test` dependency group.
`make install` runs both commands for you.

## Run the tests

```shell
uv run pytest -q tests
```

Tests that need a real Nacos server are marked `nacos` and are skipped
automatically unless `SERVER_ADDR` or `NACOS_SERVER_ADDR` is set. To run them:

```shell
NACOS_SERVER_ADDR=http://127.0.0.1:8848 uv run pytest -v tests
```

`make test` runs the same suite with verbose output.

## Lint and format

```shell
make lint    # isort --check, black --check, flake8
make format  # isort and black, in place
```

CI runs `make lint` as a separate job, so a formatting-only mistake will fail
the build. Run `make format` before pushing.

## Build and verify the distribution

```shell
uv build
uvx twine check dist/*
```

## Pull requests

1. Branch off `main` (`git switch -c fix/short-description`).
2. Keep the change focused; avoid unrelated refactors in the same PR.
3. Add or update tests for behavior changes.
4. Add user-visible changes to `CHANGELOG.md` under `## [Unreleased]`.
5. Make sure `uv run pytest -q tests` and `make lint` pass locally.
6. Fill in the pull request template, including how you verified the change.

Release tagging and publishing are done by the maintainers; please do not bump
the version or push tags in a pull request unless asked to.

## Code style

- Line length is 88 characters (`black`, `isort` profile `black`, `flake8`).
- Public functions and classes carry docstrings with `Args`, `Returns`, and
  `Raises` sections, matching the existing modules.
- Keep type annotations on public APIs. The project now requires Python 3.11, so
  `X | None` and `list[X]` are supported; existing code still uses
  `typing.Optional`/`typing.List`, so match the surrounding module.

## Reporting bugs

Use the bug report issue template and include a minimal reproduction, the
installed version, and your Python and Nacos server versions. Remove
credentials, tokens, and internal hostnames from logs before posting.
