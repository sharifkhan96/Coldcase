import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
CASES = os.path.join(ROOT, "cases")
with open(os.path.join(CASES, "MANIFEST.json"), encoding="utf-8") as fh:
    MANIFEST = json.load(fh)["cases"]

collect_ignore_glob = ["../cases/*"]
_done = {}


@pytest.fixture
def solve():
    """Investigate a teaching case once and share the result between tests."""
    from coldcase.engine import investigate

    def run(entry):
        if entry["dir"] not in _done:
            folder = os.path.join(CASES, entry["dir"])
            _done[entry["dir"]] = investigate(
                os.path.join(folder, entry["module"] + ".py"), [folder])
        return _done[entry["dir"]]
    return run
