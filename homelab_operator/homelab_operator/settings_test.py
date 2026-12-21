'''Settings for the test suite.

Uses SQLite (DEBUG=True) and builds the webui tables directly from the models, so tests do not
depend on every model change already having a migration.

Usage: python3 manage.py test webui --settings=homelab_operator.settings_test
'''
import os

os.environ.setdefault('DEBUG', 'True')

from .settings import *  # noqa: F401,F403  pylint: disable=wildcard-import,unused-wildcard-import,wrong-import-position

MIGRATION_MODULES = {'webui': None}
