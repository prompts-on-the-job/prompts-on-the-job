# SPDX-License-Identifier: EUPL-1.2
"""Prompts on the Job's hubs kept as code: the municipality list of a
deployment (prompts-on-the-job/potj-deploy) made into Kik-OS hubs, each with a schema
of its own (``KIK_TENANCY=schemas``). Used by ``manage.py potj_hubs_sync``.

Built on Kik-OS's own hub provisioning (``kik_os.project.hubs.provision``);
the list and how it is applied are this project's."""

import dataclasses
import logging
import os
import re

from kik_os import tenancy
from kik_os.project.hubs import RESERVED, provision

logger = logging.getLogger(__name__)

#: A hub slug from a list: lower case letters, digits and ``-``, not starting
#: with ``-``, as ``slugify`` leaves it (kik_oidc.hubs takes the same from the
#: ``organization`` claim).
_SLUG = re.compile(r"[a-z0-9][a-z0-9-]*\Z")


#: An administrator's address is also their username, which holds no more.
MAX_EMAIL = 150


class HubListError(ValueError):
    """The hub list cannot be used as it is; nothing was changed."""


@dataclasses.dataclass(frozen=True)
class HubConfig:
    """One municipality from the list: the hub to have."""

    slug: str
    name: str
    active: bool = True
    #: The domains (lower case) of its people's e-mail addresses.
    email_domains: tuple[str, ...] = ()
    #: E-mail addresses (lower case) of its first administrators.
    administrators: tuple[str, ...] = ()

    @property
    def schema(self):
        """The name of the hub's schema."""
        return tenancy.Schemas.PREFIX + self.slug.replace("-", "_")


def _texts(entry, key, where):
    """The list of texts *key* of *entry*, in lower case; none when absent."""
    value = entry.get(key)
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(text, str) for text in value):
        raise HubListError(f'{where}: "{key}" must be a list of texts')
    return tuple(text.strip().lower() for text in value)


def parse_hub_list(text):
    """The municipality list (YAML, ``municipalities:``) as
    ``[HubConfig]``. Only the shape is checked here (a list of mappings, each
    with a text ``slug`` and ``name``, a boolean ``active`` and lists of
    texts ``emailDomains`` and ``administrators``); ``check_hub_list`` checks the values. Keys
    this module does not use (the identity provider's) are ignored."""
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
        where = f"entry {number} ({slug})"
        found.append(
            HubConfig(
                slug=slug,
                name=name.strip(),
                active=active,
                email_domains=_texts(entry, "emailDomains", where),
                administrators=_texts(entry, "administrators", where),
            )
        )
    return found


def check_hub_list(hubs):
    """Check the *hubs* of a list (``parse_hub_list``) before anything is
    made from them: every slug usable as a hub slug and a schema name, and
    listed once; every name a short, non-empty text; every administrator an
    e-mail address, listed once for that hub. Raises ``HubListError`` naming
    every problem."""
    from django.core.exceptions import ValidationError
    from django.core.validators import validate_email
    from django.utils.text import slugify

    problems, seen = [], set()
    for number, hub in enumerate(hubs, 1):
        slug = hub.slug
        emails = set()
        for email in hub.administrators:
            try:
                validate_email(email)
                usable = len(email) <= MAX_EMAIL
            except ValidationError:
                usable = False
            if not usable:
                problems.append(
                    f"entry {number} ({slug}): administrator {email!r} is not a "
                    "usable e-mail address"
                )
            elif email in emails:
                problems.append(
                    f"entry {number} ({slug}): administrator {email!r} is listed twice"
                )
            emails.add(email)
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


def _has_sso_profile(user):
    from django.apps import apps

    if not apps.is_installed("kik_oidc"):
        return False
    from kik_oidc.models import SsoProfile

    return SsoProfile.objects.using(tenancy.CENTRAL).filter(user=user).exists()


def _administrator_account(email):
    """The account to make an administrator for *email*, as ``(user, made,
    problem)``. Without one, a waiting account is made as Kik-OS's Admin app
    makes it: no usable password, linked by kik_oidc at the first sign-in.
    With a *problem* (a text) there is no account to use."""
    from django.contrib.auth import get_user_model
    from django.db.models import Q

    model = get_user_model()
    users = model.objects.using(tenancy.CENTRAL)
    found = list(users.filter(email__iexact=email, is_active=True)[:2])
    if len(found) > 1:
        return None, False, "several accounts have this address"
    if found:
        (user,) = found
        if (user.is_superuser or user.has_usable_password()) and not _has_sso_profile(
            user
        ):
            return (
                None,
                False,
                (
                    "its account has a password or is a superuser, so single "
                    "sign-on cannot be linked to it"
                ),
            )
        return user, False, None
    if users.filter(Q(email__iexact=email) | Q(username__iexact=email)).exists():
        return (
            None,
            False,
            (
                "an inactive account has this address, or another account has it "
                "as its username"
            ),
        )
    if email == os.environ.get("KIK_ADMIN_EMAIL", "").strip().lower():
        # kik_setup, which runs after this, makes that account a superuser.
        return None, False, "it is the installation's administrator (KIK_ADMIN_EMAIL)"
    user = model(username=email, email=email)
    user.set_unusable_password()
    user.save(using=tenancy.CENTRAL)
    return user, True, None


def assign_administrators(hub, entry, say):
    """Give the administrators of *entry* (its ``HubConfig``) the admin role
    in *hub* when it has no administrator: when it was just made, or never got
    one. A hub that has one is left alone, so a role removed there is not
    given again; a listed address that is no administrator of it is only
    logged as a warning, as is one that cannot be used. An address outside the
    entry's e-mail domains is skipped with a warning."""
    from django.db.models import Q
    from kik_os import people

    emails = []
    for email in entry.administrators:
        if email.rpartition("@")[2] in entry.email_domains:
            emails.append(email)
        else:
            logger.warning(
                "%s is listed as administrator of the hub %s, but is not in one of "
                "its e-mail domains: skipped.",
                email,
                hub.slug,
            )
    membership = people.membership_model()
    rows = membership.objects.using(tenancy.CENTRAL).filter(
        **{membership.HUB_FIELD: hub}
    )
    admins = rows.filter(
        role=membership.ROLE_ADMIN,
        state=membership.STATE_ACCEPTED,
        user__is_active=True,
    )
    if admins.exists():
        for email in emails:
            # A waiting account keeps the address as its username when a
            # sign-in changes its e-mail address.
            if not admins.filter(
                Q(user__email__iexact=email) | Q(user__username__iexact=email)
            ).exists():
                logger.warning(
                    "%s is listed as administrator of the hub %s, but is not one. "
                    "The hub has administrators, so the role is not given.",
                    email,
                    hub.slug,
                )
        return
    for email in emails:
        user, made, problem = _administrator_account(email)
        row = rows.filter(user=user).first() if user is not None else None
        if row is not None and row.state != membership.STATE_ACCEPTED:
            problem = f"its membership is {row.state}"
        elif (
            user is not None
            and row is None
            and _has_sso_profile(user)
            and membership.objects.using(tenancy.CENTRAL).filter(user=user).exists()
        ):
            # The address is what that hub's identity provider says it is: not
            # enough to make its user an administrator here.
            problem = "its account signs in to another hub"
        if problem:
            logger.warning(
                "%s is not made administrator of the hub %s: %s.",
                email,
                hub.slug,
                problem,
            )
            continue
        if row is None:
            rows.create(
                **{
                    "user": user,
                    membership.HUB_FIELD: hub,
                    "role": membership.ROLE_ADMIN,
                    "state": membership.STATE_ACCEPTED,
                }
            )
        else:
            row.role = membership.ROLE_ADMIN
            row.save(using=tenancy.CENTRAL, update_fields=["role"])
        if made:
            say(f"Made an account for {email}, linked at the first sign-in.")
        say(f"{email} administers the hub {hub.slug}.")


def sync_hubs(entries, stdout=None):
    """Make the hubs match *entries* (``[HubConfig]``, from
    ``read_hub_list``): missing ones made, names and active state set, hubs
    not listed deactivated, hubs without an administrator given the listed
    ones (``assign_administrators``). Then every listed hub's schema is made when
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
        for hub in model.objects.using(tenancy.CENTRAL).filter(slug__in=list(wanted)):
            assign_administrators(hub, wanted[hub.slug], say)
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
