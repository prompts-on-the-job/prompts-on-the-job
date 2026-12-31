# SPDX-License-Identifier: EUPL-1.2
"""The hubs from the municipality list (manage.py potj_hubs_sync and
potj_hubs_check). Run: uv run pytest

The list is read without a database. What needs the installation runs it in
a process of its own (``potj.settings``). potj_hubs_sync itself needs
Postgres: set KIK_TEST_DATABASE_HOST (and _PORT, _USER, _PASSWORD; a role
that may create databases and roles) and it runs against a database of its
own."""

import json
import os
import pathlib
import subprocess
import sys
import textwrap
import uuid

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from potj import hubs

LIST = textwrap.dedent("""
    municipalities:
      - slug: leiden
        name: Gemeente Leiden
        active: true
        emailDomains: [leiden.nl]
        idp: {type: oidc, issuer: https://login.example/x, clientId: abc}
      - slug: den-haag
        name: Gemeente Den Haag
      - slug: utrecht
        name: Gemeente Utrecht
        active: false
""")


def _run(args, data_dir, env=None, stdin=None):
    """``python -m django *args`` as an installation would run it."""
    full = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("KIK_") and k != "DJANGO_SETTINGS_MODULE"
    }
    full.update(
        DJANGO_SETTINGS_MODULE="potj.settings",
        KIK_DEBUG="1",
        KIK_DATA_DIR=str(data_dir),
        PYTHONPATH=str(ROOT),
    )
    full.update(env or {})
    # The caller checks the return code.
    return subprocess.run(
        [sys.executable, "-m", "django", *args],
        env=full,
        input=stdin,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


# The list, read and checked ------------------------------------------------


def test_entries_with_defaults_unknown_keys_ignored():
    assert hubs.read_hub_list(LIST) == [
        hubs.HubConfig("leiden", "Gemeente Leiden", email_domains=("leiden.nl",)),
        hubs.HubConfig("den-haag", "Gemeente Den Haag"),
        hubs.HubConfig("utrecht", "Gemeente Utrecht", active=False),
    ]


@pytest.mark.parametrize("text", ["", "municipalities: []"])
def test_empty_list_is_no_hubs(text):
    assert hubs.read_hub_list(text) == []


def test_name_defaults_to_slug():
    assert hubs.read_hub_list("municipalities: [{slug: zeist}]") == [
        hubs.HubConfig("zeist", "zeist")
    ]


@pytest.mark.parametrize(
    "slug",
    [
        "Leiden",
        "den_haag",
        "-x",
        "x-",
        "a--b",
        "apps",
        "healthz",
        "livez",
        "oidc",
        "",
        "x" * 101,
        "12 3",
    ],
)
def test_bad_slug(slug):
    with pytest.raises(hubs.HubListError, match="not a usable hub slug"):
        hubs.read_hub_list(f'municipalities: [{{slug: "{slug}"}}]')


@pytest.mark.parametrize(
    ("text", "words"),
    [
        (f"municipalities: [{{slug: {'a' * 60}}}]", "too long for a schema name"),
        ("municipalities: [{slug: a}, {slug: a}]", "listed twice"),
        ("[1, 2]", "expected a mapping"),
        ("municipalities: {slug: a}", "must be a list"),
        ("municipalities: [a]", "not a mapping"),
        ("municipalities: [{name: x}]", '"slug" must be a text'),
        ('municipalities: [{slug: a, active: "no"}]', '"active" must be'),
        ('municipalities: [{slug: a, name: ""}]', '"name" must be'),
        ("municipalities: [{slug: a, name: 3}]", '"name" must be'),
        ("municipalities: [{slug: a", "not valid YAML"),
        (
            "municipalities: [{slug: a, administrators: x@a.nl}]",
            '"administrators" must be a list',
        ),
        (
            "municipalities: [{slug: a, administrators: [3]}]",
            '"administrators" must be a list',
        ),
        (
            "municipalities: [{slug: a, emailDomains: a.nl}]",
            '"emailDomains" must be a list',
        ),
        (
            "municipalities: [{slug: a, administrators: [x]}]",
            "entry 1 (a): administrator 'x' is not a usable e-mail address",
        ),
        (
            "municipalities: [{slug: a, administrators: [x@a.nl, X@a.nl]}]",
            "entry 1 (a): administrator 'x@a.nl' is listed twice",
        ),
    ],
)
def test_bad_list(text, words):
    with pytest.raises(hubs.HubListError) as caught:
        hubs.read_hub_list(text)
    assert words in str(caught.value)


@pytest.mark.parametrize(
    ("value", "found"),
    [
        ("", ()),
        ("[]", ()),
        ("[' Jan@Leiden.NL ', piet@leiden.nl]", ("jan@leiden.nl", "piet@leiden.nl")),
    ],
)
def test_administrators(value, found):
    (hub,) = hubs.read_hub_list(
        f"municipalities: [{{slug: leiden, administrators: {value}}}]"
    )
    assert hub.administrators == found


def test_administrator_of_two_hubs():
    found = hubs.read_hub_list("""
        municipalities:
          - {slug: a, administrators: [x@a.nl]}
          - {slug: b, administrators: [x@a.nl]}
    """)
    assert [hub.administrators for hub in found] == [("x@a.nl",)] * 2


def test_every_administrator_problem():
    # A valid address, but too long for a username.
    long = "x@" + ".".join(["a" * 60] * 3) + ".nl"
    with pytest.raises(hubs.HubListError) as caught:
        hubs.read_hub_list(
            f"municipalities: [{{slug: A, administrators: ['', x, {long}]}}]"
        )
    for words in ("'' is not", "'x' is not", f"'{long}' is not", "'A' is not"):
        assert words in str(caught.value)


def test_parse_then_check():
    parsed = hubs.parse_hub_list("municipalities: [{slug: A}, {slug: a}, {slug: a}]")
    assert [hub.slug for hub in parsed] == ["A", "a", "a"]
    with pytest.raises(hubs.HubListError) as caught:
        hubs.check_hub_list(parsed)
    # Every problem, not only the first.
    assert "entry 1: 'A' is not a usable hub slug" in str(caught.value)
    assert "entry 3: 'a' is listed twice" in str(caught.value)


def test_schema_name():
    assert hubs.HubConfig("den-haag", "x").schema == "org_den_haag"


# The commands, without a database -------------------------------------------


@pytest.fixture
def lists(tmp_path):
    (tmp_path / "good.yaml").write_text(LIST)
    (tmp_path / "bad.yaml").write_text("municipalities: [{slug: a}, {slug: a}]")
    return tmp_path


@pytest.mark.parametrize(
    ("args", "stdin", "code", "output"),
    [
        (["good.yaml"], None, 0, "good.yaml: 3 municipalities, all usable"),
        (["good.yaml", "bad.yaml"], None, 1, "bad.yaml: entry 2: 'a' is listed twice"),
        (["missing.yaml"], None, 1, "missing.yaml: cannot read"),
        ([], LIST, 0, "<stdin>: 3 municipalities, all usable"),
        (["-"], "municipalities: [{slug: A}]", 1, "<stdin>: entry 1: 'A'"),
    ],
)
def test_potj_hubs_check(lists, args, stdin, code, output):
    done = _run(
        ["potj_hubs_check", *(arg if arg == "-" else str(lists / arg) for arg in args)],
        data_dir=lists,
        stdin=stdin,
    )
    assert done.returncode == code, done.stdout + done.stderr
    assert output in done.stdout + done.stderr


def test_potj_hubs_sync_needs_schemas(lists):
    done = _run(
        ["potj_hubs_sync", "--file", str(lists / "good.yaml")],
        data_dir=lists,
        env={"KIK_TENANCY": "single"},
    )
    assert done.returncode != 0
    assert "KIK_TENANCY=schemas" in done.stderr


# potj_hubs_sync against Postgres ---------------------------------------------


class Installation:
    """An installation in a database of its own, with two roles to grant
    to."""

    def __init__(self, directory):
        import psycopg

        self.dir = directory
        self.name = "kik_sync_" + uuid.uuid4().hex[:10]
        self.roles = [self.name + "_app", self.name + " mcp"]
        self.server = {
            "host": os.environ["KIK_TEST_DATABASE_HOST"],
            "port": os.environ.get("KIK_TEST_DATABASE_PORT", "5432"),
            "user": os.environ.get("KIK_TEST_DATABASE_USER", "postgres"),
            "password": os.environ.get("KIK_TEST_DATABASE_PASSWORD", ""),
        }
        with psycopg.connect(dbname="postgres", autocommit=True, **self.server) as conn:
            conn.execute(f'CREATE DATABASE "{self.name}"')
            for role in self.roles:
                conn.execute(f'CREATE ROLE "{role}"')
        self.env = {
            "KIK_TENANCY": "schemas",
            "KIK_DATABASE_NAME": self.name,
            "KIK_DATABASE_HOST": self.server["host"],
            "KIK_DATABASE_PORT": str(self.server["port"]),
            "KIK_DATABASE_USER": self.server["user"],
            "KIK_DATABASE_PASSWORD": self.server["password"],
        }

    def drop(self):
        import psycopg

        with psycopg.connect(dbname="postgres", autocommit=True, **self.server) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{self.name}" WITH (FORCE)')
            for role in self.roles:
                conn.execute(f'DROP ROLE IF EXISTS "{role}"')

    def run(self, *args):
        return _run(args, env=self.env, data_dir=self.dir)

    def manage(self, *args):
        done = self.run(*args)
        assert done.returncode == 0, done.stdout + done.stderr
        return done.stdout

    def sync(self, text, *extra):
        (self.dir / "list.yaml").write_text(textwrap.dedent(text))
        return self.manage(
            "potj_hubs_sync", "--file", str(self.dir / "list.yaml"), *extra
        )

    def sync_administrators(self, **listed):
        """Sync hubs with these administrators, whose domains are all the
        hub's; what was said and logged."""
        entries = [
            {
                "slug": slug,
                "emailDomains": sorted({email.split("@")[1] for email in emails}),
                "administrators": emails,
            }
            for slug, emails in listed.items()
        ]
        return self.sync_entries(entries)

    def sync_entries(self, entries):
        # JSON is YAML.
        (self.dir / "list.yaml").write_text(json.dumps({"municipalities": entries}))
        done = self.run("potj_hubs_sync", "--file", str(self.dir / "list.yaml"))
        assert done.returncode == 0, done.stdout + done.stderr
        return done.stdout, done.stderr

    def execute(self, sql, params=None):
        import psycopg

        with psycopg.connect(dbname=self.name, **self.server) as conn:
            conn.execute(sql, params)

    def add_user(self, username, email, password="!unusable", active=True):
        ((pk,),) = self.query(
            "INSERT INTO auth_user (username, email, password, is_active, "
            "is_superuser, is_staff, first_name, last_name, date_joined) "
            "VALUES (%s, %s, %s, %s, false, false, '', '', now()) RETURNING id",
            [username, email, password, active],
        )
        return pk

    def members(self):
        return self.query(
            "SELECT h.slug, u.username, m.role, m.state FROM kik_people_membership m "
            "JOIN kik_people_hub h ON h.id = m.hub_id "
            "JOIN auth_user u ON u.id = m.user_id ORDER BY 1, 2"
        )

    def query(self, sql, params=None):
        import psycopg

        with psycopg.connect(dbname=self.name, **self.server) as conn:
            return conn.execute(sql, params).fetchall()

    def hubs(self):
        return self.query(
            "SELECT slug, name, is_active FROM kik_people_hub ORDER BY slug"
        )

    def hub_schemas(self):
        return {
            schema
            for (schema,) in self.query(
                "SELECT DISTINCT table_schema FROM information_schema.tables "
                "WHERE table_schema LIKE 'org\\_%' AND table_name = 'comments_comment'"
            )
        }


@pytest.fixture
def installation(tmp_path):
    if not os.environ.get("KIK_TEST_DATABASE_HOST"):
        pytest.skip("set KIK_TEST_DATABASE_HOST to run against Postgres")
    pytest.importorskip("psycopg")
    found = Installation(tmp_path)
    try:
        found.manage("migrate", "-v0")
        yield found
    finally:
        found.drop()


def test_sync(installation):
    out = installation.sync(LIST, "--grant-usage-to", ",".join(installation.roles))
    assert "Made the hub leiden." in out
    assert installation.hubs() == [
        ("den-haag", "Gemeente Den Haag", True),
        ("leiden", "Gemeente Leiden", True),
        ("utrecht", "Gemeente Utrecht", False),
    ]
    # Every listed hub's schema, migrated - the inactive one's too.
    assert installation.hub_schemas() == {"org_den_haag", "org_leiden", "org_utrecht"}
    for schema in ("public", "org_den_haag", "org_leiden", "org_utrecht"):
        for role in installation.roles:
            assert installation.query(
                "SELECT has_schema_privilege(%s, %s, 'USAGE')", [role, schema]
            ) == [(True,)], (schema, role)

    # Again: nothing changes.
    before = installation.query("SELECT id, slug FROM kik_people_hub ORDER BY id")
    out = installation.sync(LIST)
    assert "Made the hub" not in out
    assert "Updated" not in out
    assert (
        installation.query("SELECT id, slug FROM kik_people_hub ORDER BY id") == before
    )

    # Renamed, switched on, one left out: deactivated, its schema kept.
    out = installation.sync("""
        municipalities:
          - {slug: leiden, name: Leiden}
          - {slug: utrecht, name: Gemeente Utrecht, active: true}
    """)
    assert "Deactivated the hub den-haag" in out
    assert installation.hubs() == [
        ("den-haag", "Gemeente Den Haag", False),
        ("leiden", "Leiden", True),
        ("utrecht", "Gemeente Utrecht", True),
    ]
    assert installation.hub_schemas() == {"org_den_haag", "org_leiden", "org_utrecht"}


def test_a_bad_list_changes_nothing(installation):
    (installation.dir / "list.yaml").write_text(
        "municipalities: [{slug: a}, {slug: A}]"
    )
    done = installation.run(
        "potj_hubs_sync", "--file", str(installation.dir / "list.yaml")
    )
    assert done.returncode != 0
    assert "'A' is not a usable hub slug" in done.stderr
    assert installation.hubs() == []


# The administrators from the list ---------------------------------------------

NOT_ONE = "{} is listed as administrator of the hub {}, but is not one."
SKIPPED = "{} is not made administrator of the hub leiden: "


def test_administrators_of_a_new_hub(installation):
    out, log = installation.sync_administrators(
        leiden=["Jan@leiden.nl", "piet@leiden.nl"], utrecht=["jan@leiden.nl"]
    )
    assert "Made an account for jan@leiden.nl" in out
    assert "administrator of the hub" not in log
    made = [
        ("leiden", "jan@leiden.nl", "admin", "accepted"),
        ("leiden", "piet@leiden.nl", "admin", "accepted"),
        ("utrecht", "jan@leiden.nl", "admin", "accepted"),
    ]
    assert installation.members() == made
    # As Kik-OS makes a waiting account; "!" is Django's unusable password.
    accounts = installation.query(
        "SELECT username, email, left(password, 1), is_active, is_staff, "
        "is_superuser FROM auth_user ORDER BY username"
    )
    assert accounts == [
        ("jan@leiden.nl", "jan@leiden.nl", "!", True, False, False),
        ("piet@leiden.nl", "piet@leiden.nl", "!", True, False, False),
    ]

    # Again: nothing changes, nor when a sign-in changed an address.
    installation.execute(
        "UPDATE auth_user SET email = 'j.jansen@leiden.nl' "
        "WHERE username = 'jan@leiden.nl'"
    )
    out, log = installation.sync_administrators(
        leiden=["jan@leiden.nl", "piet@leiden.nl"], utrecht=["jan@leiden.nl"]
    )
    assert "administers" not in out
    assert "administrator of the hub" not in log
    assert installation.members() == made


def test_an_administrator_outside_the_email_domains_is_skipped(installation):
    entry = {
        "slug": "leiden",
        "emailDomains": ["Leiden.nl"],
        "administrators": ["jan@leiden.nl", "x@utrecht.nl", "y@sub.leiden.nl"],
    }
    other = {"slug": "utrecht", "administrators": ["u@utrecht.nl"]}
    for _ in range(2):
        _, log = installation.sync_entries([entry, other])
        for email, hub in (
            ("x@utrecht.nl", "leiden"),
            ("y@sub.leiden.nl", "leiden"),
            ("u@utrecht.nl", "utrecht"),
        ):
            assert (
                f"{email} is listed as administrator of the hub {hub}, but is not "
                "in one of its e-mail domains: skipped."
            ) in log
            assert log.count(email) == 1
        assert installation.members() == [
            ("leiden", "jan@leiden.nl", "admin", "accepted")
        ]
    assert installation.query("SELECT count(*) FROM auth_user") == [(1,)]


def test_a_hub_with_an_administrator_is_left_alone(installation):
    listed = ["jan@leiden.nl", "piet@leiden.nl", "els@leiden.nl"]
    installation.sync_administrators(leiden=listed)
    installation.execute(
        "UPDATE kik_people_membership SET role = 'member' WHERE user_id = "
        "(SELECT id FROM auth_user WHERE username = 'piet@leiden.nl')"
    )
    installation.execute(
        "DELETE FROM kik_people_membership WHERE user_id = "
        "(SELECT id FROM auth_user WHERE username = 'els@leiden.nl')"
    )
    left = [
        ("leiden", "jan@leiden.nl", "admin", "accepted"),
        ("leiden", "piet@leiden.nl", "member", "accepted"),
    ]
    # Removed roles and an address listed later: a warning, no change.
    out, log = installation.sync_administrators(leiden=[*listed, "new@leiden.nl"])
    assert "administers" not in out
    for name in ("piet", "els", "new"):
        assert NOT_ONE.format(f"{name}@leiden.nl", "leiden") in log
    assert "jan@leiden.nl" not in log
    assert installation.members() == left
    assert installation.query("SELECT count(*) FROM auth_user") == [(3,)]

    # Off the list: nothing is revoked.
    _, log = installation.sync_administrators(leiden=[])
    assert "administrator of the hub" not in log
    assert installation.members() == left


def test_a_hub_without_an_administrator_gets_the_listed_ones(installation):
    installation.sync_administrators(leiden=[], utrecht=["u@utrecht.nl"])
    installation.sync_administrators(leiden=["jan@leiden.nl"], utrecht=["u@utrecht.nl"])
    made = [
        ("leiden", "jan@leiden.nl", "admin", "accepted"),
        ("utrecht", "u@utrecht.nl", "admin", "accepted"),
    ]
    assert installation.members() == made
    # An inactive administrator is none, another hub's does not count.
    installation.execute(
        "UPDATE kik_people_membership SET state = 'inactive' WHERE user_id = "
        "(SELECT id FROM auth_user WHERE username = 'jan@leiden.nl')"
    )
    _, log = installation.sync_administrators(
        leiden=["jan@leiden.nl", "piet@leiden.nl"], utrecht=["u@utrecht.nl"]
    )
    assert SKIPPED.format("jan@leiden.nl") + "its membership is inactive" in log
    assert ("leiden", "piet@leiden.nl", "admin", "accepted") in installation.members()

    # Nor is one whose account is deactivated.
    installation.execute(
        "UPDATE auth_user SET is_active = false WHERE username = 'piet@leiden.nl'"
    )
    _, log = installation.sync_administrators(
        leiden=["piet@leiden.nl", "els@leiden.nl"], utrecht=["u@utrecht.nl"]
    )
    assert SKIPPED.format("piet@leiden.nl") + "an inactive account" in log
    assert ("leiden", "els@leiden.nl", "admin", "accepted") in installation.members()


def test_administrators_with_an_account(installation):
    installation.sync_administrators(leiden=[])
    installation.env["KIK_ADMIN_EMAIL"] = "Root@example.org"
    states = {"member": "accepted", "pending": "pending", "former": "inactive"}
    for name, state in states.items():
        pk = installation.add_user(f"oidc-{name}", f"{name.capitalize()}@leiden.nl")
        installation.execute(
            "INSERT INTO kik_people_membership (role, state, joined_at, hub_id, "
            "user_id) SELECT 'member', %s, now(), id, %s FROM kik_people_hub",
            [state, pk],
        )
    installation.add_user("password", "password@leiden.nl", password="pbkdf2_sha256$x")
    installation.add_user("twice-1", "twice@leiden.nl")
    installation.add_user("twice-2", "Twice@leiden.nl")
    installation.add_user("gone", "gone@leiden.nl", active=False)
    installation.add_user("Moved@leiden.nl", "elsewhere@leiden.nl")
    users = installation.query("SELECT count(*) FROM auth_user")

    skipped = {
        "pending@leiden.nl": "its membership is pending",
        "former@leiden.nl": "its membership is inactive",
        "password@leiden.nl": "its account has a password",
        "twice@leiden.nl": "several accounts",
        "gone@leiden.nl": "an inactive account",
        "moved@leiden.nl": "an inactive account has this address, or another",
        "root@example.org": "it is the installation's administrator",
    }
    _, log = installation.sync_administrators(leiden=["member@leiden.nl", *skipped])
    for email, reason in skipped.items():
        assert SKIPPED.format(email) + reason in log
    assert installation.members() == [
        ("leiden", "oidc-former", "member", "inactive"),
        ("leiden", "oidc-member", "admin", "accepted"),
        ("leiden", "oidc-pending", "member", "pending"),
    ]
    assert installation.query("SELECT count(*) FROM auth_user") == users

    # The hub has an administrator now: what was skipped is not tried again.
    installation.execute("DELETE FROM auth_user WHERE username = 'twice-2'")
    members = installation.members()
    _, log = installation.sync_administrators(leiden=["twice@leiden.nl"])
    assert NOT_ONE.format("twice@leiden.nl", "leiden") in log
    assert installation.members() == members


SIGN_IN = """
from kik_oidc.auth import SsoAuthenticationBackend
from kik_os import people

user = SsoAuthenticationBackend().authenticate(None, claims={
    "iss": "https://login.example", "sub": "1", "email": "Jan@Leiden.nl",
    "email_verified": True, "given_name": "Jan", "organization": "leiden",
})
print(user.username, user.ssoprofile.sub, people.is_admin(user, people.hub("leiden")))
"""


@pytest.fixture
def oidc_installation(tmp_path):
    """An installation with kik_oidc, whose hubs come only from the list."""
    if not os.environ.get("KIK_TEST_DATABASE_HOST"):
        pytest.skip("set KIK_TEST_DATABASE_HOST to run against Postgres")
    found = Installation(tmp_path)
    found.env.update(
        KIK_REQUIRE_OIDC="yes",
        KIK_OIDC_CREATE_HUBS="no",
        KIK_OS_SECRET_KEY="test-only",
        OIDC_ISSUER="https://login.example",
        OIDC_CLIENT_ID="test",
        OIDC_CLIENT_SECRET="test",
    )
    try:
        found.manage("migrate", "-v0")
        yield found
    finally:
        found.drop()


def test_first_sign_in_links_the_administrator(oidc_installation):
    installation = oidc_installation
    installation.sync_administrators(leiden=["jan@leiden.nl"], utrecht=[])
    assert "jan@leiden.nl 1 True" in installation.manage("shell", "-c", SIGN_IN)
    assert installation.query("SELECT count(*) FROM auth_user") == [(1,)]

    # A linked account is found by its address, even a superuser's, but one that
    # signs in to another hub gets no role here.
    installation.execute("UPDATE auth_user SET is_superuser = true")
    installation.execute("DELETE FROM kik_people_membership")
    _, log = installation.sync_administrators(
        leiden=["jan@leiden.nl"], utrecht=["jan@leiden.nl"]
    )
    assert "administrator of the hub leiden" not in log
    assert (
        "jan@leiden.nl is not made administrator of the hub utrecht: "
        "its account signs in to another hub"
    ) in log
    assert installation.members() == [("leiden", "jan@leiden.nl", "admin", "accepted")]
