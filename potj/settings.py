"""Prompts on the Job deployment settings, including optional OIDC."""

import os

from kik_os.project.settings import *

ROOT_URLCONF = "potj.urls"

# This project as an app of its own: its management commands (potj_hubs_sync).
INSTALLED_APPS.append("potj")

# The built stylesheet (build_styles) in a folder of its own, such as one in
# the image, instead of the data volume: the image sets KIK_STYLES_DIR, so a
# server with a read-only root file system writes nothing but its media.
if _styles_dir := os.environ.get("KIK_STYLES_DIR", "").strip():
    os.makedirs(_styles_dir, exist_ok=True)
    STATICFILES_DIRS = [
        (prefix, _styles_dir if path == KIK_OS_STYLES["ROOT"] else path)
        for prefix, path in STATICFILES_DIRS
    ]
    KIK_OS_STYLES = {**KIK_OS_STYLES, "ROOT": _styles_dir}

# The VNG theme until the owner chooses another (Configuration -> Settings).
KIK_OS_INSTALLATION = {**KIK_OS_INSTALLATION, "THEME": "potj.themes.theme"}

# The Text Embeddings Inference server behind the prompt search (kik-prompts,
# prompts/embeddings.py). Empty: a search looks at the words only.
PROMPTS_EMBEDDING_URL = os.environ.get("PROMPTS_EMBEDDING_URL", "").strip()

# The Redis the MCP server (potj-mcp) counts prompt_get calls in;
# sync_mcp_accesses (kik-prompts) adds those counts to the prompts. Empty: that
# command fails.
PROMPTS_MCP_REDIS_URL = os.environ.get("PROMPTS_MCP_REDIS_URL", "").strip()

OIDC_REQUIRED = os.environ.get("KIK_REQUIRE_OIDC", "").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
OIDC_HTTP_TIMEOUT = 10
# Whether a sign-in may create the hub of an organisation it does not know
# (kik_oidc). Off where hubs come only from the municipality list
# (potj_hubs_sync, the Kubernetes setup Job).
OIDC_CREATE_HUBS = os.environ.get(
    "KIK_OIDC_CREATE_HUBS", "yes"
).strip().lower() not in (
    "0",
    "false",
    "no",
    "off",
)
KIK_OS_SECRET_KEY = os.environ.get("KIK_OS_SECRET_KEY", "")
if OIDC_REQUIRED and not KIK_OS_SECRET_KEY and not os.environ.get("KIK_OS_SECRET_BOX"):
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured("Set KIK_OS_SECRET_KEY to encrypt OIDC credentials.")

if OIDC_REQUIRED:
    from kik_os.project.settings import _env

    INSTALLED_APPS.append("kik_oidc")
    # Add to, never replace, what Kik-OS opens (its OPEN list has /healthz).
    # /api/ authenticates each request with a bearer token, not a session
    # (prompts.api, ADR-005): open to the sign-in gate, and outside any hub
    # in the address (the token's organization names the hub).
    KIK_EXTRA_OPEN_PATHS = (*KIK_EXTRA_OPEN_PATHS, "/oidc", "/api/")
    KIK_CENTRAL_PATHS = ("/oidc/", "/logout/", "/api/")
    issuer = _env("OIDC_ISSUER")
    OIDC_RP_SCOPES = _env("OIDC_SCOPES", "openid email profile")
    AUTHLIB_OAUTH_CLIENTS = {
        "oidc": {
            "client_id": _env("OIDC_CLIENT_ID"),
            "client_secret": _env("OIDC_CLIENT_SECRET"),
            "server_metadata_url": issuer.removesuffix("/")
            + "/.well-known/openid-configuration",
            "client_kwargs": {
                "scope": OIDC_RP_SCOPES,
                "default_timeout": OIDC_HTTP_TIMEOUT,
                **(
                    {"code_challenge_method": "S256"}
                    if os.environ.get("OIDC_PKCE", "").lower()
                    in ("1", "true", "yes", "on")
                    else {}
                ),
            },
        },
    }
    LOGIN_URL = "/oidc/login"
    # Agents make prompts through the MCP server, which forwards the user's
    # access token to /api/prompts/ (ADR-005). The token must be for this
    # audience and carry the prompt:write scope. No default, as for the
    # issuer: kik_oidc refuses an unset audience instead of guessing one.
    PROMPTS_API_AUTHENTICATE = "kik_oidc.bearer.authenticate"
    OIDC_API_AUDIENCE = _env("OIDC_API_AUDIENCE")
    AUTHENTICATION_BACKENDS = [
        "kik_oidc.auth.SsoAuthenticationBackend",
        "django.contrib.auth.backends.ModelBackend",
    ]
    MIDDLEWARE.insert(
        MIDDLEWARE.index("django.contrib.auth.middleware.AuthenticationMiddleware") + 1,
        "kik_oidc.middleware.OidcSessionMiddleware",
    )

# Kiki may call the tools of the MCP servers listed for the "prompts" use
# (Configuration -> Settings). A server whose authorization is the user's
# sign-in token gets the signed-in person's OIDC access token (ADR-004).
KIK_OS_ASSISTANT = {
    **KIK_OS_ASSISTANT,
    "TOOL_USE": os.environ.get("KIK_ASSISTANT_TOOL_USE", "prompts").strip(),
}
if OIDC_REQUIRED:
    KIK_OS_ASSISTANT["USER_TOKEN"] = "kik_oidc.tokens.bearer"
