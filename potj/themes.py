"""The installation's default theme."""

#: The theme of an installation whose owner chose none: theme/vng, which the
#: image has in KIK_THEME_DIR.
FALLBACK = "vng"


def theme() -> str:
    """``KIK_OS_INSTALLATION['THEME']``: the theme the owner chose in
    Configuration → Settings, else :data:`FALLBACK`. Kik-OS keeps its own look
    as an empty choice, so choosing that gives the fallback too. Where the
    fallback is not installed, Kik-OS uses its own look."""
    from configuration import store

    return store.theme() or FALLBACK
