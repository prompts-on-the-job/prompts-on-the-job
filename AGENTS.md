# Agent notes

This repository packages Prompts on the job for installation: settings, theme,
images and setup. The application code lives upstream in Kik-OS, Patterns,
kik-prompts and kik-oidc (see [README.md](README.md)); change it there, not
here. Read the README first.

## Layout

- `potj/` — the Django project: `settings.py`, `urls.py` and the municipality
  list (`hubs.py`, with the `potj_hubs_sync` and `potj_hubs_check` commands).
- `tests/` — pytest; needs a Postgres server (`KIK_TEST_DATABASE_*`).
- `container/` — `Containerfile` with the `server` and `assets` targets,
  `entrypoint.sh` and the nginx configuration.
- `theme/vng/` — the VNG theme: custom properties only, no selectors.
- `e2e/smoke_login.py` — the Compose sign-in check CI runs.
- `doc/adr/` — architecture decision records; add new ones to `index.md`.

## Building and testing

The upstream repositories are private. `uv sync` and image builds need
`GITHUB_TOKEN` set to a token that can read them (`gh auth token`).

```bash
uv sync
uv run pytest
prek run --all-files
```

`prek` runs markdownlint, ruff (check and format) and hadolint. Keep Markdown
lines within 80 characters; `CHANGELOG.md` is not linted.

Docker reads `.dockerignore`; `.containerignore` is the source, and CI copies
it before building. Edit `.containerignore` only.

## Dependencies

Upstream versions are pinned in `[tool.uv.sources]` in `pyproject.toml`. When
changing the kik-os rev, keep `override-dependencies` in step with it. Run
`uv lock` after any change and commit `uv.lock`.

## Metrics

The metrics come from Kik-OS (`kik_os/telemetry.py`) and kik-prompts
(embeddings); add new ones there. An attribute needs a small, fixed set of
values: never SQL, an address with ids, a prompt id or text a person typed.
Only counters have the hub (`kik_os.hub`): on a histogram it makes too many
series. The dashboard and the collector are in potj-deploy.

## Commits and releases

- Use [Conventional Commits](https://www.conventionalcommits.org/) for commit
  messages and pull request titles (`feat:`, `fix:`, `ci:`, `docs:`, `chore:`);
  a check enforces the title, and release-please builds the changelog and the
  next version from them.
- Do not edit `CHANGELOG.md`, `.release-please-manifest.json` or the version in
  `pyproject.toml` and `uv.lock`; release-please maintains them.
- A merged release pull request tags `vX.Y.Z` and publishes the `server` and
  `assets` images to `ghcr.io/prompts-on-the-job/prompts-on-the-job/`.

## GitHub Actions

Actions are pinned to exact versions, and `.github/workflows/actions.lock`
records them. It is generated: after adding or changing an action, run
`gh actions-lock` instead of editing it by hand. Workflows check out with
`persist-credentials: false`.
