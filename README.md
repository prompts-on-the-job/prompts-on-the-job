# Prompts on the job

The project repository for **Prompts on the job**: how a municipality installs
it. Not the code — the theme, the settings and the setup that put two
repositories together:

| | |
| --- | --- |
| **Kik-OS**, the platform | [cornae/kik-os](https://github.com/cornae/kik-os), installed as a package with its `project` extra: the installation's settings, sign-in, administration and first-run setup (`kik_os.project`) |
| **Patterns**, the front end's bottom layer | [cornae/patterns](https://github.com/cornae/patterns) |
| **Prompts**, the app | [cornae/kik-prompts](https://github.com/cornae/kik-prompts), a package that registers itself with Kik-OS |
| **OIDC**, the app | [prompts-on-the-job/kik-oidc](https://github.com/prompts-on-the-job/kik-oidc), a package that implements OIDC for Kik-OS |

The image installs these packages and nothing else.
Which version of each goes in is pinned in [`pyproject.toml`](pyproject.toml).

## What is here

- [`theme/vng/`](theme/vng/style/all.css) — the VNG theme: custom properties
  only, no selectors, linked between Kik-OS's stylesheet and its components.
  It is used unless the owner chooses another theme in Configuration →
  Settings.
- [`container/`](container/) — the image (`Containerfile`), what it does at start
  (`entrypoint.sh`: migrate, build the stylesheet, gather the static files,
  make the hub, its administrator and the language model; `k8s-setup` and
  `wait-migrations` for Kubernetes) and the nginx assets image.
- [`compose.yaml`](compose.yaml) — one installation: Postgres with pgvector,
  Redis, the app (one daphne process for HTTP and the assistant's sockets), the
  embeddings service behind the prompt search, nginx and traefik.
- [`.env.example`](.env.example) — the settings: the host, the hub and its
  first administrator, the database, the language model, mail.

## Install

```bash
# Fill in HOST, KIK_SECRET_KEY, the passwords, the admin and the model.
cp .env.example .env
export GITHUB_TOKEN=$(gh auth token)  # or use a classic token; see below
docker compose build
docker compose up -d
```

The site answers on port 8000; put TLS in front of it (Traefik can
[handle that automatically][traefik-tls]). The first start initialises a fresh
database, makes the hub (`KIK_HUB_NAME`), makes
`KIK_ADMIN_EMAIL` its administrator with `KIK_ADMIN_PASSWORD`, and adds the
language model from `KIK_LLM_*`. Every later start changes none of that.

The `seed` service adds fifty sample prompts
([`potj/sample_prompts.yaml`](potj/sample_prompts.yaml)): 25 in the hub
`KIK_HUB_SLUG` and 25 shared with every municipality, owned by
`KIK_ADMIN_EMAIL`. It runs on every `up` and only adds the ones that are
missing: edited prompts stay as they are, deleted ones come back.

With OIDC enabled (`KIK_REQUIRE_OIDC=yes`), register
`<origin>/oidc/callback` and `<origin>/oidc/logged-out` with the identity
provider, and provision a stable `KIK_OS_SECRET_KEY` for encrypted credentials.
The trusted UserInfo `organization` claim selects the hub by slug. In single-hub
mode the hub must already exist; in schema mode OIDC can create it.
The issuer migration requires an empty SSO profile table and aborts if it finds
legacy profiles whose issuers are unknown.

People and their roles, the hub and the language models are managed under
`/beheer/` (the administration), as the first administrator.

The repositories are private until the handover to the VNG, hence the token;
it is used in one build step and not kept in the image. It must read
`cornae/kik-os`, `cornae/patterns` and `cornae/kik-prompts` — accept the
collaborator invitation for each first. They belong to a personal account,
not an organisation, so a **fine-grained** token cannot reach them: use
`gh auth token` (after `gh auth login`) or a classic token with the `repo`
scope. Nothing else is fetched.

[traefik-tls]: https://doc.traefik.io/traefik/reference/install-configuration/tls/certificate-resolvers/acme/
[potj-deploy]: https://github.com/prompts-on-the-job/potj-deploy

## Kubernetes

The Helm charts, the municipality list and the local cluster setup live in
[prompts-on-the-job/potj-deploy][potj-deploy]. This repository provides three
images. From
[`container/Containerfile`](container/Containerfile):

- target `server`: daphne on port 8000, as UID/GID 999, with
  `KIK_TENANCY=schemas` set in the image. It runs with a read-only root file
  system; only `/tmp` and the data volume on `/srv/data` (uploads) must be
  writable. The built stylesheet is in the image (`KIK_STYLES_DIR`).
- target `assets`: unprivileged nginx on port 8080 (UID 101) serving the
  static files under `/assets/`; it writes only to `/tmp`.

From [`container/embeddings/`](container/embeddings/Containerfile), on its own:

- `embeddings`: Text Embeddings Inference on port 8080 (UID 65534) with the
  model of the prompt search in the image. It needs no internet access and no
  volume.

Every release publishes them, for linux/amd64 only, as
`ghcr.io/prompts-on-the-job/prompts-on-the-job/server`, `…/assets` and
`…/embeddings`, tagged with the version
(`0.2.0`), its major and minor version (`0.2`) and `latest`.

The entrypoint knows these commands besides `setup` (compose) and `web`:

- `k8s-setup`: `migrate`; then `potj_hubs_sync --file
  "$KIK_MUNICIPALITIES_FILE" --grant-usage-to "$KIK_GRANT_USAGE_TO"`
  (skipped when `KIK_MUNICIPALITIES_FILE` is not set); then `kik_setup`. No
  `collectstatic`.
- `wait-migrations`: runs `migrate --check` every 5 seconds until it
  succeeds, then exits 0 (for an init container).
- `check-municipalities [FILE...]`: checks municipality lists without
  applying them (`potj_hubs_check`), as `potj_hubs_sync` would before it
  changes anything; without a file it reads standard input. It needs no
  database or secret key, so CI can run
  `docker run --rm -i ghcr.io/prompts-on-the-job/prompts-on-the-job/server
  check-municipalities < municipalities.yaml`.
- anything else: `django-admin` with those arguments.

A municipality in the list can name its first administrators:

```yaml
municipalities:
  - slug: leiden
    name: Gemeente Leiden
    emailDomains: [leiden.nl]
    administrators:
      - beheer@leiden.nl
```

`potj_hubs_sync` gives these addresses the admin role when it makes the hub,
or when the hub has no administrator. An address without an account gets one
without a usable password; kik-oidc links it at the first sign-in, when the
identity provider sends that address as verified. No e-mail is sent. An
address outside the `emailDomains`, or one it cannot use, such as that of an
account with a password, of one that signs in to another hub or of
`KIK_ADMIN_EMAIL`, is skipped with a warning.

A hub that has an administrator is left alone: manage its administrators
under Admin in the hub. A listed address that is not one of them, because the
role was removed or the address was added to the list later, only logs a
warning.

The prompt search needs the `vector` extension (pgvector) in the database; a
superuser must create it before the first migration. `PROMPTS_EMBEDDING_URL`
is the address of the `embeddings` image; without it a search looks at the
words only. Run `update_embeddings --only-missing` after a deployment and
regularly after that.

The MCP server counts the prompts it returns in Redis.
`sync_mcp_accesses` adds those counts to the prompts; run it regularly, with
`PROMPTS_MCP_REDIS_URL` set to the address of that Redis. Without it the
command fails.

`KIK_OIDC_CREATE_HUBS=no` stops a sign-in from creating a hub: hubs then come
only from the municipality list (`potj_hubs_sync`, in this project:
[`potj/hubs.py`](potj/hubs.py)). Probes: `GET /livez` is liveness (the process
answers; no host check, sign-in or database), `GET /healthz` is readiness
(it queries the database).

## Metrics

The web process can send metrics to an [OpenTelemetry][otel] collector, with
OTLP over HTTP. It sends none until `OTEL_EXPORTER_OTLP_ENDPOINT` has the
address of the collector, such as `http://collector:4318`. Also set
`OTEL_SERVICE_NAME`, and with several processes a different
`service.instance.id` for each in `OTEL_RESOURCE_ATTRIBUTES` (default: the
host name).

Measured are the latency and errors of pages, PostgreSQL, Redis, MCP servers,
language models and the embeddings service. Those are for all hubs together.
Per hub (`kik_os.hub`, the slug) it counts pages, calls of MCP tools and
answers of language models, so the collector gets the slugs of the hubs.

Management commands send nothing. The code is in Kik-OS (`kik_os/telemetry.py`
and `kik_os/project/metrics.py`).

[otel]: https://opentelemetry.io/

## Checks

Run `prek run --all-files` (or `pre-commit run --all-files`) to lint Markdown
and the Containerfile locally. Install Node.js 22 or later and Hadolint 2.15.1
first. Use `prek install` to run the checks on commit.

GitHub Actions lints every pull request. For same-repository pull requests
(excluding Dependabot), it also builds both images and verifies that the test
administrator can sign in through Compose. The workflow uses a disposable
`.env`, not your local one. Set the `PRIVATE_DEPS_TOKEN` repository Actions
secret to a token that can read the three private upstream repositories; the
release workflow needs it too, to build the published images.

## Releases

Releases are made by [release-please](https://github.com/googleapis/release-please):
it keeps a release pull request open with the next version and the changelog,
drawn from the conventional commit messages on `main`. Merging that pull
request tags the release and publishes the images. Pull request titles must
follow [Conventional Commits](https://www.conventionalcommits.org/); a check
enforces this.

## Upgrade

Update the `rev` values in the `[tool.uv.sources]` section in
[`pyproject.toml`](./pyproject.toml) and run `uv lock`. Then run `docker compose
build` and `docker compose up -d --force-recreate` to build and deploy the new
 version.

## Status

2026-11-18: built from Kik-OS, Patterns and kik-prompts alone (no build cache),
installed on a fresh database and run end to end (podman): sign-in, every
Prompts screen, writing, rating and commenting on prompts (comment threads
update live for every reader), the assistant workspace, Check and Test answered
live, challenges, help — no errors. The Helm chart for Haven comes later, next
to the compose file.

Licence: EUPL-1.2 (see `LICENSE`).
