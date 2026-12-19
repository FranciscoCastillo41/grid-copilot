"""The golden fixture is the one the producer test (ingest/crates/hai-ingest/tests/contract.rs) writes
and checks byte for byte, so these tests read exactly what ingest produces."""

import shutil
from pathlib import Path

import pytest

CONTRACTS = Path(__file__).resolve().parents[2]
SPEC = CONTRACTS / "sensor_frame"
GOLDEN = CONTRACTS / "fixtures" / "sensor_frame" / "21.03"
DATASET_VERSION = "21.03"


@pytest.fixture
def golden_copy(tmp_path: Path) -> Path:
    """A writable copy of the golden 21.03 root, for tests that tamper with it."""
    root = tmp_path / DATASET_VERSION
    shutil.copytree(GOLDEN, root)
    return root
