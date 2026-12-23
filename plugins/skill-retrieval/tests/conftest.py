"""Make the scripts/ directory importable from tests.

Tests import ``bm25_retriever`` as a top-level module (scripts/ on
sys.path). The plugin package imports the same file as
``scripts.bm25_retriever``. Alias those names onto one module object so
index caches are not split across two identities.
"""
import os
import sqlite3
import sys
import types
import urllib.request
from pathlib import Path

import pytest

# This fork changes three upstream defaults: system-prompt compaction off,
# Jev rerank on, OrcaRouter as the rerank provider. The upstream suite asserts
# upstream behavior, so it runs with the upstream values pinned explicitly
# (before any plugin module is imported). test_host_defaults.py unpins them to
# cover the fork defaults.
UPSTREAM_DEFAULTS = {
    "SKILL_RETRIEVAL_COMPACT": "1",
    "SKILL_RETRIEVAL_RERANK": "off",
    "SKILL_RETRIEVAL_RERANK_PROVIDER": "typesafe",
}
os.environ.update(UPSTREAM_DEFAULTS)

PROVIDER_KEY_VARS = ("ORCAROUTER_API_KEY", "OPENROUTER_API_KEY", "TYPESAFE_API_KEY", "TYPESAFE_KEY")

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN))  # after the SCRIPTS insert
import scripts.bm25_retriever as _br

sys.modules.setdefault("bm25_retriever", _br)  # unify module identity


@pytest.fixture(autouse=True)
def _hermetic_env_and_network(tmp_path, monkeypatch):
    """No test may read a real key, use the real home, or open a socket.

    HOME and HERMES_HOME point at paths under tmp_path (not created), provider
    keys are removed from the environment, and urllib's urlopen fails the test
    unless the test installs its own fake. ``pytest.fail`` is not an
    ``Exception``, so the rerank client's fail-soft ``except Exception`` cannot
    swallow the guard.
    """
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    for name in PROVIDER_KEY_VARS:
        if name in os.environ:
            monkeypatch.delenv(name)

    def _blocked(*args, **kwargs):
        pytest.fail("test attempted a real network call")

    monkeypatch.setattr(urllib.request, "urlopen", _blocked)


@pytest.fixture(autouse=True)
def _hermetic_disabled_skills(monkeypatch):
    """Neutralize host config bleed into the runtime cache key.

    When the ambient environment can import the real Hermes core (e.g. the
    agent kernel's PYTHONPATH), `_session_platform_key_parts` reads the
    host's real `skills:` config and folds ~78 real skill names into the
    index cache key — the suite's results then depend on where pytest ran.
    Tests that care about disabled sets monkeypatch this themselves (their
    patches run after this one and win). Host-config behavior is covered by
    test_index_cache's self-contained fixture, which stubs the whole agent
    module; nothing here exercises the real host config deliberately.
    """
    try:
        import agent.skill_utils as _su  # real core when ambient env exposes it
    except Exception:
        return  # hermetic env: nothing to neutralize
    monkeypatch.setattr(_su, "get_disabled_skill_names", lambda platform=None: set(), raising=True)


@pytest.fixture(autouse=True)
def _hermetic_plugin_storage(tmp_path, monkeypatch):
    """Stub plugins.plugin_storage for EVERY test (case-table row 15).

    The durable snapshot path resolves the storage factory from
    sys.modules FIRST and falls back to a real import; without this stub,
    any test that captures a snapshot without installing its own stub
    could resolve the host's real plugins.plugin_storage and open the
    active profile's plugin-data db. A tmp_path-backed sqlite stub keeps
    the suite hermetic. Tests that install their own stub override this
    entry (their patch runs later and wins); monkeypatch restores any
    pre-existing entry after each test.
    """
    def factory(name, filename="data.db"):
        return sqlite3.connect(tmp_path / f"{name}-{filename}")

    stub = types.ModuleType("plugins.plugin_storage")
    stub.plugin_db = factory
    monkeypatch.setitem(sys.modules, "plugins.plugin_storage", stub)
