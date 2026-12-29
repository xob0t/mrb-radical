"""Where this repo's Radical tools find Radical, and whether that Radical matches our API.

The work is Radical's tools/port_locate.py (Locator; Radical's docs/game-pack.md, "Port helpers"). This file finds
Radical's checkout (RADICAL_ROOT, or else a checkout named `radical` beside this repo or one of its parents, or in
their projects/), loads that module from it by path and describes this repo. Before a tool uses Radical, Locator
checks Radical's tools/api.json against API below.
"""

import importlib.util
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

# The Radical API versions this repo is written for (Radical's tools/api.json). port_helpers: this file loads
# tools/port_locate.py, and the pack takes Radical's repair engine (no toolchain.engine).
API = {"pipeline": 4, "run_harness": 3, "vita_target": 10, "vita_staging": 1, "texture_subst": 3, "web_builder": 6, "web_site": 1, "port_helpers": 1}


def _radical_root():
    given = os.environ.get("RADICAL_ROOT") or os.environ.get("RADICAL")
    if given:
        return Path(given).resolve()
    for parent in REPO.parents:
        for cand in (parent / "radical", parent / "projects" / "radical"):
            if (cand / "tools" / "recovered" / "build.py").is_file():
                return cand.resolve()
    sys.exit(f"can't find radical: set RADICAL_ROOT to its checkout (looked next to {REPO} and in each parent's "
             "projects/)")


_file = _radical_root() / "tools" / "port_locate.py"
if not _file.is_file():
    sys.exit(f"{_file.parents[1]} has no tools/port_locate.py: it is older than the Radical this repo needs "
             f"(port_helpers {API['port_helpers']}); update it")
_spec = importlib.util.spec_from_file_location("port_locate", _file)
port_locate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(port_locate)

LOCATOR = port_locate.Locator(REPO, API)
radical, radical_tools = LOCATOR.radical, LOCATOR.radical_tools
git_revision, exe_status = port_locate.git_revision, port_locate.exe_status


def sources():
    """Git revisions and Radical API versions used by a build or run."""
    return LOCATOR.sources("mrb-radical")
