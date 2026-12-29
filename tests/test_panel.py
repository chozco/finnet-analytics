"""The 190 months of the BCRA, only where they are: git does not have them."""

import json
import os
from pathlib import Path

import pytest

from finnet_analytics.contracts import InstitutionMarginSnapshot

FOLDER = os.environ.get("FINNET_PANEL_DIR")


@pytest.mark.skipif(not FOLDER, reason="FINNET_PANEL_DIR is not set")
def test_ac_011_every_month_of_the_panel_comes_back_equal():
    files = sorted(Path(FOLDER).glob("*.json"))
    assert len(files) == 190
    for file in files:
        data = file.read_bytes()
        assert json.loads(InstitutionMarginSnapshot.from_json(data).to_json()) == json.loads(data), file.name
