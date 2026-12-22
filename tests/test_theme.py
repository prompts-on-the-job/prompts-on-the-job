# SPDX-License-Identifier: EUPL-1.2
"""The VNG theme is the default until the owner chooses another. Needs no
database: without one, Kik-OS reads the owner's choice as none."""

import pathlib

from test_hubs_sync import _run

VNG = pathlib.Path(__file__).parent.parent / "theme" / "vng"

STYLESHEET = """
from configuration import store
from django.contrib.staticfiles import finders
from kik_os import themes

def show():
    path = themes.stylesheet()
    print("theme:", path or "none", bool(path and finders.find(path)))

show()
store.theme = lambda: "other"
show()
"""


def _themes(tmp_path, **env):
    done = _run(["shell", "-c", STYLESHEET], tmp_path, env=env)
    assert done.returncode == 0, done.stderr
    return [
        line.removeprefix("theme: ")
        for line in done.stdout.splitlines()
        if line.startswith("theme: ")
    ]


def test_vng_until_the_owner_chooses(tmp_path):
    other = tmp_path / "themes" / "other" / "style"
    other.mkdir(parents=True)
    (other / "all.css").write_text(":root {}")
    assert _themes(
        tmp_path, KIK_THEME_DIR=str(VNG), KIK_THEMES_DIR=str(tmp_path / "themes")
    ) == ["themes/vng/style/all.css True", "themes/other/style/all.css True"]


def test_kik_os_look_without_the_vng_theme(tmp_path):
    assert _themes(tmp_path, KIK_THEME_DIR="") == ["none False", "none False"]
