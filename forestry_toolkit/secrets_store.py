"""
API keys, encrypted with the master password in the QGIS authentication database of the user's profile.

    get_secret(name) -> str ("" when nothing is stored), set_secret(name, value), has_secret(name), delete_secret(name)

Names in use: "firms" (NASA FIRMS MAP_KEY). A key belongs nowhere else: not in QgsSettings, logs, messages or files.
QGIS asks for the master password when it needs it. A disabled or locked authentication system raises ValueError.

Threads: QGIS opens a database connection per thread and shows the password prompt in the main thread, so all four
functions work in a background thread too (checked in QGIS 3.40 and 4.4).
"""
from qgis.core import QgsApplication

_PREFIX = "forestry_toolkit/"
_LOCKED = ("The QGIS authentication database is locked. Enter the QGIS master password when QGIS asks for it, then try "
           "again.")


def _manager():
    manager = QgsApplication.authManager()
    if manager.isDisabled():
        raise ValueError("The authentication system of QGIS is disabled, so API keys cannot be saved or read. "
                         "See Settings > Options > Authentication.")
    return manager


def has_secret(name):
    """Whether a key is stored. Needs no master password."""
    return _manager().existsAuthSetting(_PREFIX + name)


def get_secret(name):
    if not has_secret(name):
        return ""
    value = _manager().authSetting(_PREFIX + name, "", True)
    if not value:
        raise ValueError(_LOCKED)
    return value


def set_secret(name, value):
    if not _manager().storeAuthSetting(_PREFIX + name, value, True):
        raise ValueError(_LOCKED)


def delete_secret(name):
    """Forget a key. Does nothing when none is stored."""
    if has_secret(name) and not _manager().removeAuthSetting(_PREFIX + name):
        raise ValueError("The key could not be removed from the QGIS authentication database.")
