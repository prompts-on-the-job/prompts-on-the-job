# SPDX-License-Identifier: EUPL-1.2
"""/api/prompts/, where the MCP server makes prompts (ADR-005): reached
without a session, outside any hub, and answered with a bearer challenge
rather than a sign-in redirect. Needs no database."""

from test_hubs_sync import _run

OIDC = {
    "KIK_REQUIRE_OIDC": "1",
    "OIDC_ISSUER": "https://auth.example/realms/potj",
    "OIDC_CLIENT_ID": "potj-web",
    "OIDC_CLIENT_SECRET": "secret",
    "KIK_OS_SECRET_KEY": "test-secret-key",
    "OIDC_API_AUDIENCE": "potj-web-api",
}

POST = """
from django.test import Client
response = Client(headers={"host": "localhost"}).post(
    "/api/prompts/", data='{"body": "Tekst."}', content_type="application/json"
)
print(response.status_code, response.get("WWW-Authenticate", ""))
"""


def test_without_a_token_it_asks_for_one(tmp_path):
    done = _run(["shell", "-c", POST], tmp_path, env=OIDC)
    assert done.returncode == 0, done.stderr
    status, _, challenge = done.stdout.strip().splitlines()[-1].partition(" ")
    assert status == "401"
    assert challenge.startswith("Bearer")


SETTINGS = """
from django.conf import settings
print(settings.PROMPTS_API_AUTHENTICATE, settings.OIDC_API_AUDIENCE)
"""


def test_the_api_authenticates_with_kik_oidc(tmp_path):
    done = _run(["shell", "-c", SETTINGS], tmp_path, env=OIDC)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split()[-2:] == ["kik_oidc.bearer.authenticate", "potj-web-api"]
