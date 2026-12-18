# SPDX-License-Identifier: EUPL-1.2
"""Prompts on the Job's hubs kept as code: the municipality list of a
deployment (prompts-on-the-job/potj-deploy) made into Kik-OS hubs, each with a schema
of its own (``KIK_TENANCY=schemas``). Used by ``manage.py potj_hubs_sync``.

Built on Kik-OS's own hub provisioning (``kik_os.project.hubs.provision``);
the list and how it is applied are this project's."""

import dataclasses
import re

from kik_os import tenancy
from kik_os.project.hubs import RESERVED, provision

#: A hub slug from a list: lower case letters, digits and ``-``, not starting
#: with ``-``, as ``slugify`` leaves it (kik_oidc.hubs takes the same from the
#: ``organization`` claim).
_SLUG = re.compile(r"[a-z0-9][a-z0-9-]*\Z")


class HubListError(ValueError):
    """The hub list cannot be used as it is; nothing was changed."""


@dataclasses.dataclass(frozen=True)
class HubConfig:
    """One municipality from the list: the hub to have."""

    slug: str
    name: str
    active: bool = True

    @property
    def schema(self):
        """The name of the hub's schema."""
        return tenancy.Schemas.PREFIX + self.slug.replace("-", "_")


def parse_hub_list(text):
    """The municipality list (YAML, ``municipalities:``) as
    ``[HubConfig]``. Only the shape is checked here (a list of mappings, each
    with a text ``slug`` and ``name`` and a boolean ``active``);
    ``check_hub_list`` checks the values. Keys this module does not use (the
    identity provider's) are ignored."""
    import yaml

    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise HubListError(f"not valid YAML: {exc}") from None
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise HubListError('expected a mapping with "municipalities"')
    entries = data.get("municipalities") or []
    if not isinstance(entries, list):
        raise HubListError('"municipalities" must be a list')
    found = []
    for number, entry in enumerate(entries, 1):
        if not isinstance(entry, dict):
            raise HubListError(f"entry {number} is not a mapping")
        slug = entry.get("slug")
        if not isinstance(slug, str):
            raise HubListError(f'entry {number}: "slug" must be a text')
        name = entry.get("name", slug)
        if not isinstance(name, str):
            raise HubListError(f'entry {number} ({slug}): "name" must be a text')
        active = entry.get("active", True)
        if not isinstance(active, bool):
            raise HubListError(
                f'entry {number} ({slug}): "active" must be true or false'
            )
        found.append(HubConfig(slug=slug, name=name.strip(), active=active))
    return found


def check_hub_list(hubs):
    """Check the *hubs* of a list (``parse_hub_list``) before anything is
    made from them: every slug usable as a hub slug and a schema name, and
    listed once; every name a short, non-empty text. Raises ``HubListError``
    naming every problem."""
    from django.utils.text import slugify

    problems, seen = [], set()
    for number, hub in enumerate(hubs, 1):
        slug = hub.slug
        if (
            len(slug) > 100
            or not _SLUG.match(slug)
            or slug != slugify(slug)
            or slug in RESERVED
            # kik_oidc refuses this one at sign-in (its URLs are /oidc/...).
            or slug == "oidc"
        ):
            problems.append(f"entry {number}: {slug!r} is not a usable hub slug")
            continue
        if len(hub.schema.encode()) > 63:
            problems.append(f"entry {number}: {slug!r} is too long for a schema name")
        if slug in seen:
            problems.append(f"entry {number}: {slug!r} is listed twice")
        seen.add(slug)
        if not hub.name or len(hub.name) > 255:
            problems.append(f'entry {number} ({slug}): "name" must be a short text')
    if problems:
        raise HubListError("; ".join(problems))


def read_hub_list(text):
    """The hubs of a municipality list, parsed and checked."""
    hubs = parse_hub_list(text)
    check_hub_list(hubs)
    return hubs


def sync_hubs(entries, stdout=None):
    """Make the hubs match *entries* (``[HubConfig]``, from
    ``read_hub_list``): missing ones made, names and active state set, hubs
    not listed deactivated. Then every listed hub's schema is made when
    missing, inactive hubs' included, and every hub schema there is migrated:
    those of inactive hubs and of hubs no longer listed too, so a hub that is
    switched on again finds its schema up to date. Never drops a hub or a
    schema. Returns ``[(slug, schema)]`` of every hub whose schema exists."""
    from django.db import transaction
    from kik_os import people

    def say(line):
        if stdout is not None:
            stdout.write(line)

    model = people.hub_model()
    wanted = {entry.slug: entry for entry in entries}
    with transaction.atomic(using=tenancy.CENTRAL):
        for entry in entries:
            hub, made = model.objects.using(tenancy.CENTRAL).get_or_create(
                slug=entry.slug,
                defaults={"name": entry.name, "is_active": entry.active},
            )
            if made:
                say(f"Made the hub {hub.slug}.")
                continue
            values = {"name": entry.name, "is_active": entry.active}
            changed = [
                field for field, value in values.items() if getattr(hub, field) != value
            ]
            for field in changed:
                setattr(hub, field, values[field])
            if changed:
                hub.save(update_fields=changed)
                say(f"Updated the hub {hub.slug} ({', '.join(changed)}).")
        gone = (
            model.objects.using(tenancy.CENTRAL)
            .exclude(slug__in=list(wanted))
            .filter(is_active=True)
        )
        for hub in gone:
            hub.is_active = False
            hub.save(update_fields=["is_active"])
            say(f"Deactivated the hub {hub.slug}: not in the list.")
    schemas = []
    for hub in model.objects.using(tenancy.CENTRAL).order_by("slug"):
        if hub.slug in wanted:
            alias = provision(hub)
        else:
            # Not listed: its schema (if it has one) is kept and migrated,
            # none is made.
            alias = tenancy.db_for(hub.slug)
            if alias is None:
                continue
            provision(hub)
        schemas.append((hub.slug, alias))
        say(f"The hub {hub.slug} is migrated (schema {alias}).")
    return schemas


def _identifier(name):
    """*name* quoted as a Postgres identifier."""
    return '"' + name.replace('"', '""') + '"'


def grant_usage(schemas, roles, stdout=None):
    """``GRANT USAGE ON SCHEMA`` each of *schemas* (and ``public``) to each
    of *roles*. Repeating it is harmless."""
    from django.db import connections

    with connections[tenancy.CENTRAL].cursor() as cursor:
        for schema in ["public", *schemas]:
            for role in roles:
                cursor.execute(
                    f"GRANT USAGE ON SCHEMA {_identifier(schema)} "
                    f"TO {_identifier(role)}"
                )
            if stdout is not None:
                stdout.write(f"Granted usage on {schema} to {', '.join(roles)}.")
