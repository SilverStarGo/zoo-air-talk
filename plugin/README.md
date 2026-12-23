# zoo-air-talk-kit

측정소 단톡방(zoo-air-talk)을 개발하고 운영할 때 쓰는 나만의 Claude Code 플러그인입니다.
지금까지 메시지로 하던 오케스트레이션(계획 → 맡기기 → 확인)을 스킬·에이전트·훅으로 묶었습니다.
기준 문서는 저장소의 `docs/기획서_v4_측정소단톡방.md` "5-6. 나만의 플러그인"입니다.

공개 스킬 모음 [pstack](https://github.com/michael-denyer/pstack-claude)은 설치하지 않고 참고만 했습니다. 가져온 원칙은 다음과 같습니다.
- 입구 스킬이 일의 순서를 정합니다.
- 계획 → 맡기기 → 확인 순서로 일합니다.
- 오류는 먼저 다시 일으켜 봅니다.
- 실패·통과 증거 없이 "끝났다"고 하지 않습니다.

## 설치

Claude Code에서 저장소를 마켓플레이스로 추가하고 플러그인을 설치합니다. 마켓플레이스 이름은 `zoo-air-talk`입니다.

```
/plugin marketplace add SilverStarGo/zoo-air-talk
```

```
/plugin install zoo-air-talk-kit@zoo-air-talk
```

Claude Code 2.1.275 이상에서는 한 줄로도 됩니다.

```
/plugin install zoo-air-talk-kit --marketplace SilverStarGo/zoo-air-talk
```

**로컬 복제본으로 추가** (푸시하기 전에 시험할 때): 저장소 폴더 경로를 마켓플레이스로 추가합니다.

```
/plugin marketplace add C:\Users\내이름\zoo-air-talk
```

```
/plugin marketplace add ./
```

- 첫 번째는 Windows 예시이고, 두 번째는 저장소 맨 위에서 실행할 때입니다.
- 설치하지 않고 한 번만 써 보려면 `claude --plugin-dir ./plugin`으로 Claude Code를 시작합니다.
- 고친 뒤에는 `/plugin marketplace update zoo-air-talk`로 다시 읽습니다.

**공식 Notion 플러그인은 따로 설치합니다.** `incident-report` 스킬이 Notion에 장애 기록을 적을 때 씁니다. 이 플러그인에는 MCP 서버를 넣지 않았습니다. `/plugin` 화면이나 Claude의 커넥터 설정에서 공식 Notion 플러그인(커넥터)을 찾아 설치하고, Notion 계정을 연결해 주세요. Notion 쓰기는 Notion이 연결된 PC 세션에서만 합니다.

**훅에 필요한 것:** Python 3.10 이상과 git이 `PATH`에 있어야 합니다. 훅 명령은 `python`을 먼저 찾고, 없으면 `python3`를 씁니다. Windows에서는 훅 명령이 bash 문법이라 Git for Windows(Git Bash)가 있어야 합니다.

## 구성

| 종류 | 이름 | 파일 | 하는 일 |
|---|---|---|---|
| 스킬 | `zoo-mode` | `skills/zoo-mode/SKILL.md` | 입구 스킬. 요청이 버그, 기능, 데이터 확인 중 무엇인지 나누고 순서를 따르게 함 |
| 스킬 | `station-check` | `skills/station-check/SKILL.md` | `python -m src.collector --once`로 측정소 3곳을 한 번씩 불러 요약. 호출 3건을 쓴다고 먼저 알리고, 키 값은 출력하지 않음 |
| 스킬 | `incident-report` | `skills/incident-report/SKILL.md`, `scripts/count_incidents.py` | 수집 DB를 읽기 전용으로 열어 하루 장애를 세고, 사람이 승인하면 Notion '장애 기록'에 적음 |
| 에이전트 (Sonnet) | `collector-dev` | `agents/collector-dev.md` | `src/collector.py`, `src/store.py` 담당 |
| 에이전트 (Sonnet) | `checks-dev` | `agents/checks-dev.md` | `src/checks/`, `src/summary.py`, `src/report.py` 담당 |
| 에이전트 (Sonnet) | `ui-dev` | `agents/ui-dev.md` | `src/state.py`, `src/dialogue.py`, `dialogue.yaml`, `src/app.py` 담당 |
| 훅 | 비밀 정보 차단 | `hooks/block_secrets.py` | `git commit` 전에 커밋될 파일과 변경을 검사해 막음 |
| 훅 | 커밋 전 pytest | `hooks/pytest_before_commit.py` | `git commit` 전에 `python -m pytest -q`를 돌려 실패하면 막음 |

### zoo-mode의 순서
- **버그:** 다시 일으키기 → 원인 찾기 → 담당 에이전트에게 맡기기 → 실패하던 시험 다시 돌리기 → 실패·통과 증거와 함께 보고
- **기능:** Plan 모드로 계획(사람이 승인) → `docs/약속.md` 확인 → `BACKLOG.md`에 한 줄 → 담당 에이전트에게 맡기기 → `pytest` → 증거와 함께 보고
- **데이터 확인:** 수집 DB를 읽기만 해서 숫자로 보고. 기준값 변경은 사람이 정함
- 푸시와 머지는 사람이 합니다.

### 에이전트
- 세 에이전트 모두 `model: sonnet`이고, 맡은 파일만 고칩니다.
- `docs/약속.md`를 따르고, 실제 API는 부르지 않습니다.
- 커밋·푸시는 하지 않습니다.
- 보고할 때는 실행한 `pytest` 명령과 결과 줄을 증거로 붙입니다.

### incident-report
아래 명령은 DB를 sqlite `mode=ro`로 열어 읽기만 합니다. DB 파일이 없으면 만들지 않고 종료 코드 1로 끝납니다.

```
python plugin/skills/incident-report/scripts/count_incidents.py --date 2026-12-22
```

- 결과는 날짜·측정소·종류별 횟수, 그날 호출 수, 처음·마지막 시각, 근거입니다. 근거의 인증키는 가립니다.
- 종류는 두 곳에서 셉니다.
  - `calls` 테이블: 타임아웃, 연결 오류, HTTP 오류, API 오류 코드, 기타 오류
  - `findings` 테이블: 결측, 갱신 정지, 응답 지연. 수집 바퀴마다(기본 15분) 판정하므로 횟수는 판정 횟수입니다.
- Notion '장애 기록'(data source `collection://43ef56f5-fc2b-8149-ab6b-000beabfa8cf`)에는 사람이 승인한 줄만 적습니다.
  - 같은 날짜·측정소·종류의 행이 있으면 새로 만들지 않고 고칩니다.
  - 원인·조치는 사람이 말한 것만 적습니다.

### 훅
- 두 훅 모두 `PreToolUse`의 `Bash`에서 돌고, 명령이 `git commit`일 때만 움직입니다. 막을 때는 종료 코드 2와 이유를 냅니다.
- **비밀 정보 차단**이 막는 것:
  - 커밋될 파일 중 `.env`, `.env.*`, `*.env`(`.env.example` 같은 예시 파일은 허용), `*.db`, `*.sqlite`, `*.key`, `*.pem`
  - 새로 들어간 줄의 `serviceKey=` 뒤 긴 값이나 인증키처럼 보이는 긴 글자
  - `git commit -a`면 아직 staged가 아닌 변경도 봅니다.
  - 찾은 값은 출력하지 않고, 파일 이름과 줄 번호만 알려 줍니다.
- **커밋 전 pytest:**
  - 저장소에 `pytest.ini`(또는 `pyproject.toml`, `setup.cfg`)와 `tests/` 폴더가 있을 때만 돕니다.
  - `.venv/Scripts/python.exe`(Windows)나 `.venv/bin/python`이 있으면 그 Python을 씁니다.

## 시험과 검사
저장소 맨 위에서 아래 명령을 실행합니다.

```bash
python -m pytest -q tests/test_plugin_incidents.py tests/test_plugin_hooks.py
```

```bash
claude plugin validate plugin
```

```bash
claude plugin validate .
```

- 첫 번째 명령은 플러그인 시험만 돌립니다(가짜 DB, 가짜 훅 입력 JSON, 임시 git 저장소).
- 두 번째는 플러그인을, 세 번째는 마켓플레이스를 검사합니다.
