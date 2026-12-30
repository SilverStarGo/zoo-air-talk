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
    assert "pip install -r requirements-dev.txt" in runs and any("pytest" in r for r in runs)


# ---- collect.yml ----
import ast  # noqa: E402
import os  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402

import pytest  # noqa: E402

from src import secret_forms  # noqa: E402

KEY = "FAKEkey+abc/def=="
URL = "postgresql://postgres.abcd:p%40ss%2Fw0rd%21Zq@aws-0-ap-northeast-2.pooler.supabase.com:5432/postgres"
PW = "p@ss/w0rd!Zq"


def collect_steps():
    return load("collect.yml")["jobs"]["collect"]["steps"]


def test_collect_trigger_and_safe():
    wf = load("collect.yml")
    assert list(wf[True]) == ["workflow_dispatch"]  # pg_cron이 API로 부름. schedule·push·pull_request로는 돌지 않음
    assert wf["permissions"] == {"contents": "read"}
    assert wf["concurrency"] == {"group": "collect", "cancel-in-progress": False}
    env = wf["jobs"]["collect"]["env"]
    assert env == {"AIRKOREA_SERVICE_KEY": "${{ secrets.AIRKOREA_SERVICE_KEY }}",
                   "DATABASE_URL": "${{ secrets.SUPABASE_DB_URL }}",
                   "GROQ_API_KEY": "${{ secrets.GROQ_API_KEY }}",
                   "AIRKOREA_RELAY_URL": "https://zoo-air-talk.vercel.app/api/airkorea"}
    text = (WF_DIR / "collect.yml").read_text(encoding="utf-8")
    assert "upload-artifact" not in text and "git push" not in text


def test_collect_masks_before_anything_runs():
    names = [s.get("name") or s.get("uses") for s in collect_steps()]
    assert names[0].startswith("actions/checkout@v7")
    assert names[1] == "비밀 확인과 가리기"
    assert collect_steps()[1]["run"] == "python3 -m src.secret_forms github-mask"
    assert collect_steps()[-1]["run"] == "python -m src.main --once"
    assert any("ZOO_RUNNER" in (s.get("name") or "") for s in collect_steps())


def test_secret_forms_is_stdlib_only():
    tree = ast.parse(Path(secret_forms.__file__).read_text(encoding="utf-8"))
    mods = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    mods |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert mods <= {"__future__", "os", "re", "sys", "typing", "urllib"}


def test_mask_lines_cover_key_and_db_password():
    masks, errors = secret_forms.github_mask_lines({"AIRKOREA_SERVICE_KEY": KEY, "DATABASE_URL": URL})
    assert errors == []
    values = {m[len("::add-mask::"):] for m in masks}
    assert {KEY, PW, "p%40ss%2Fw0rd%21Zq", "p%40ss%2fw0rd%21Zq", URL} <= values
    assert all(m.startswith("::add-mask::") for m in masks)


@pytest.mark.parametrize("env,expect", [
    ({"AIRKOREA_SERVICE_KEY": "", "DATABASE_URL": URL}, "AIRKOREA_SERVICE_KEY Secret이 비어"),
    ({"AIRKOREA_SERVICE_KEY": KEY, "DATABASE_URL": ""}, "SUPABASE_DB_URL Secret이 비어"),
    ({"AIRKOREA_SERVICE_KEY": KEY, "DATABASE_URL": "https://x.supabase.co"}, "postgresql://로 시작하지"),
    ({"AIRKOREA_SERVICE_KEY": KEY, "DATABASE_URL": "postgresql://postgres@h:5432/postgres"}, "비밀번호가 없습니다"),
])
def test_mask_errors(env, expect):
    _, errors = secret_forms.github_mask_lines(env)
    assert errors and expect in errors[0] and all(e.startswith("::error::") for e in errors)


def run_mask(env_extra):
    env = {k: v for k, v in os.environ.items() if k not in ("AIRKOREA_SERVICE_KEY", "DATABASE_URL", "GITHUB_ACTIONS")}
    env.update(env_extra, PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, "-m", "src.secret_forms", "github-mask"], cwd=ROOT, env=env,
                          capture_output=True, encoding="utf-8", errors="replace", timeout=30)


def test_mask_command_in_actions():
    r = run_mask({"GITHUB_ACTIONS": "true", "AIRKOREA_SERVICE_KEY": KEY, "DATABASE_URL": URL})
    assert r.returncode == 0, r.stderr
    *masks, shape = r.stdout.splitlines()
    assert masks and all(m.startswith("::add-mask::") for m in masks)
    assert shape.startswith("키 모양: ") and KEY not in shape and PW not in shape


def test_mask_command_fails_without_secrets():
    r = run_mask({"GITHUB_ACTIONS": "true", "AIRKOREA_SERVICE_KEY": "", "DATABASE_URL": ""})
    assert r.returncode == 1 and r.stdout.count("::error::") == 2


def test_mask_command_refuses_outside_actions():
    r = run_mask({"AIRKOREA_SERVICE_KEY": KEY, "DATABASE_URL": URL})
    assert r.returncode == 2 and KEY not in r.stdout + r.stderr and PW not in r.stdout + r.stderr


def runner_script():
    step = next(s for s in collect_steps() if "ZOO_RUNNER" in (s.get("name") or ""))
    return step["run"].split("<<'PY'", 1)[1].split("\nPY", 1)[0].split("\n", 1)[1]


@pytest.mark.parametrize("info,want", [
    ({"ip": "20.161.5.7", "org": "AS8075 Microsoft Corporation", "country": "US", "region": "Virginia"},
     "Microsoft AS8075 20.161.x.x US-Virginia"),
    ({"ip": "44.230.1.2", "org": "AS16509 Amazon.com, Inc.", "country": "US", "region": "Oregon"},
     "Amazon.com AS16509 44.230.x.x US-Oregon"),
])
def test_runner_step_writes_zoo_runner(tmp_path, info, want):
    import json
    (tmp_path / "runner.json").write_text(json.dumps(info), encoding="utf-8")
    genv = tmp_path / "github_env"
    env = dict(os.environ, GITHUB_ENV=str(genv), PYTHONIOENCODING="utf-8")
    script = tmp_path / "runner_step.py"
    script.write_bytes(runner_script().encode("utf-8"))  # 한글이 든 글은 명령줄 대신 UTF-8 파일로
    r = subprocess.run([sys.executable, str(script)], cwd=tmp_path, env=env, capture_output=True,
                       encoding="utf-8", errors="replace", timeout=30)
    assert r.returncode == 0, r.stderr
    assert genv.read_text(encoding="utf-8") == f"ZOO_RUNNER={want}\n"
