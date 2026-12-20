# SPDX-License-Identifier: EUPL-1.2
"""The metrics this installation sends, with two hubs on Postgres: set
KIK_TEST_DATABASE_HOST (see test_hubs_sync)."""

import json
import os

import pytest
from test_hubs_sync import Installation

pytestmark = pytest.mark.skipif(
    not os.environ.get("KIK_TEST_DATABASE_HOST"),
    reason="KIK_TEST_DATABASE_HOST is not set",
)

# Run by `manage.py shell`, so as the installation itself.
PAGES = """
import json
from django.contrib.auth import get_user_model
from django.test import Client
from kik_os import people
from kik_os.people.models import Membership
from kik_os.project import metrics
from opentelemetry.sdk.metrics.export import InMemoryMetricReader

user = get_user_model().objects.create_user("visitor")
for slug in ("den-haag", "leiden"):
    Membership.objects.create(user=user, hub=people.hub(slug), role="member")
reader = InMemoryMetricReader()
metrics.configure(reader)
client = Client(headers={"host": "localhost"})
client.force_login(user)
for hub in ("den-haag", "den-haag", "leiden"):
    assert client.get(f"/{hub}/apps/prompts/").status_code == 200
assert client.get("/leiden/no-such-page/").status_code == 404
found = {}
for scope in reader.get_metrics_data().resource_metrics[0].scope_metrics:
    for metric in scope.metrics:
        for point in metric.data.data_points:
            found.setdefault(metric.name, []).append(
                [dict(point.attributes), getattr(point, "count", None) or point.value]
            )
print(json.dumps(found))
"""


@pytest.fixture
def installation(tmp_path):
    found = Installation(tmp_path)
    try:
        found.manage("migrate", "-v0")
        yield found
    finally:
        found.drop()


def test_pages_of_two_hubs(installation):
    installation.sync("municipalities: [{slug: leiden}, {slug: den-haag}]")
    found = json.loads(installation.manage("shell", "-c", PAGES).splitlines()[-1])

    requests = {a.get("kik_os.hub"): n for a, n in found["kik_os.web.requests"]}
    assert requests == {"den-haag": 2, "leiden": 2}

    pages = found["http.server.request.duration"]
    # One route for both hubs, without the hub in it.
    assert [n for a, n in pages if a.get("http.route") == "/apps/prompts/"] == [3]
    assert "leiden" not in json.dumps(pages)
    queries = found["db.client.operation.duration"]
    assert any(
        a == {"db.system.name": "postgresql", "db.operation.name": "SELECT"}
        for a, _n in queries
    )
    assert found["db.client.connection.create_time"]
