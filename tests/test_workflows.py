"""시험 워크플로(tests.yml)와 수집 워크플로(collect.yml)의 모양."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WF_DIR = ROOT / ".github" / "workflows"


def load(name):
    return yaml.safe_load((WF_DIR / name).read_text(encoding="utf-8"))


def test_tests_workflow_shape():
    wf = load("tests.yml")
    assert set(wf[True]) == {"pull_request", "workflow_dispatch"}
    assert wf["permissions"] == {"contents": "read"}
    job = wf["jobs"]["pytest"]
    assert job["services"]["postgres"]["image"].startswith("postgres:")
    assert job["env"]["TEST_DATABASE_URL"].startswith("postgresql://")
    text = (WF_DIR / "tests.yml").read_text(encoding="utf-8")
    assert "secrets." not in text and "AIRKOREA_SERVICE_KEY" not in text  # 실제 키·Secret 안 씀
    runs = [s.get("run", "") for s in job["steps"]]
    assert "pip install -r requirements.txt" in runs and any("pytest" in r for r in runs)
