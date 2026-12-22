import json
from pathlib import Path

import pytest

from src.config import load_config

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"


@pytest.fixture
def cfg():
    return load_config(ROOT / "config.example.yaml")


@pytest.fixture
def load_sample():
    def _load(name: str) -> dict:
        return json.loads((SAMPLES / name).read_text(encoding="utf-8"))

    return _load
