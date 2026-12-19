# SPDX-License-Identifier: EUPL-1.2
"""``manage.py potj_hubs_sync``: (un)provision municipalities::

    manage.py potj_hubs_sync --file municipalities.yaml
    manage.py potj_hubs_sync --file municipalities.yaml --grant-usage-to potj_app,potj_mcp

The list (unknown keys, such as the identity provider's, are ignored)::

    municipalities:
      - slug: leiden          # the hub's slug; schema org_leiden
        name: Gemeente Leiden
        active: true          # default true; false deactivates the hub
        emailDomains: [leiden.nl]
        administrators:       # optional: addresses in those domains
          - beheer@leiden.nl

The listed administrators get the hub's admin role when the hub is made, or
when it has no administrator. An address without an account gets one without a
usable password, which kik_oidc links at the first sign-in with that
(verified) address; no e-mail is sent. An address that cannot be used,
or is in none of the ``emailDomains``, is skipped with a warning. A hub that has an administrator is left alone: a
listed address that is not one of them only logs a warning.

Needs ``KIK_TENANCY=schemas``. Missing hubs are made, names and active state
follow the list, hubs not in the list are deactivated. Every listed hub's
schema is made when missing, also for an inactive hub. Every hub schema
there is migrated, also those of inactive hubs and of hubs no longer in the
list, so a hub that is switched on again is up to date. Nothing is deleted,
no schema is dropped; running it again changes nothing. The list is checked
first (as ``potj_hubs_check`` does); a list with a problem changes nothing. With ``--grant-usage-to`` each
role gets ``USAGE`` on every hub schema and on ``public`` (the tables'
rights come from the database's default privileges).
"""

import pathlib

from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Make the installation's hubs match the municipality list (KIK_TENANCY=schemas)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--file",
            required=True,
            type=pathlib.Path,
            help="The municipality list (YAML).",
        )
        parser.add_argument(
            "--grant-usage-to",
            default="",
            metavar="ROLE[,ROLE…]",
            help="Database roles that get USAGE on every hub schema and public.",
        )

    def handle(self, *args, **options):
        from kik_os.project import hubs as kik_hubs

        from potj import hubs

        if not kik_hubs.enabled():
            raise CommandError(
                "potj_hubs_sync needs KIK_TENANCY=schemas: "
                "this installation has one hub."
            )
        path = options["file"]
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise CommandError(f"Cannot read {path}: {exc.strerror or exc}") from None
        try:
            entries = hubs.read_hub_list(text)
        except hubs.HubListError as exc:
            raise CommandError(f"{path}: {exc}") from None
        roles = [
            role.strip()
            for role in options["grant_usage_to"].split(",")
            if role.strip()
        ]
        schemas = hubs.sync_hubs(entries, stdout=self.stdout)
        if roles:
            hubs.grant_usage([alias for _, alias in schemas], roles, stdout=self.stdout)
