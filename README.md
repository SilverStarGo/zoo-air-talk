# 숨동네 - 측정소 동물들이 사는 동네

대기질 측정소마다 동물이 한 마리씩 살고, 그 동물들이 단톡방에서 공기 소식을 나누는 서비스입니다.
데이터가 멈추거나 비면 동물이 잠들거나 배고파해서, 지금 보는 값을 믿어도 되는지까지 한눈에 알 수 있습니다.

**바로 보기: https://zoo-air-talk.vercel.app** (휴대폰 홈 화면에 설치할 수 있습니다)

<img src="docs/screenshot_main.png" alt="왼쪽은 평소 화면으로 맑은 하늘 아래 세 동물이 만세를 함. 오른쪽은 발표용 데이터로 종로구의 측정을 멈춘 화면으로, 종로구만 밤하늘이 되고 곰이 잠듦" width="640">

왼쪽은 실제 데이터로 본 평소 화면이고, 오른쪽은 발표용 데이터로 종로구의 측정을 일부러 멈춘 화면입니다. 자세한 설명은 [3. 실행 화면](#3-실행-화면)에 있습니다.

> 처음 이름은 "측정소 단톡방"이었고, "숨톡"을 거쳐 지금 이름이 됐습니다. 저장소 이름(`zoo-air-talk`)과 일부 문서 이름은 그대로 둡니다.

## 1. 문제 정의

미세먼지 앱을 보고 마스크를 쓸지, 밖에 나갈지 정하는 사람이 많습니다. 그런데 두 가지 문제가 있습니다.

1. **숫자가 와닿지 않습니다.** 수치와 등급만으로는 지금 공기가 어떤지 느끼기 어렵습니다.
2. **값이 잘못돼도 알기 어렵습니다.** 데이터가 비어 있거나 몇 시간 전 값에 멈춰 있어도, 화면에는 평소처럼 숫자가 보일 수 있습니다.

이 프로젝트는 공공 API의 응답을 15분마다 기록합니다. 기록에서 세 가지 데이터 문제를 규칙과 통계로 찾고, 그 결과를 동물의 표정과 채팅으로 보여 줍니다.

| 점검 | 무엇을 보나 | 판정 기준 (설정 파일에서 바꿀 수 있음) |
|---|---|---|
| 갱신 정지 | 측정 시각이 올라가지 않음 | 마지막 측정 시각이 150분보다 오래됨, 또는 호출이 계속 실패 |
| 결측 | 호출은 성공(HTTP 200)인데 값이 빠짐 | 최근 3시간 기록 중 PM10·PM2.5·등급이 빈 비율이 50% 이상, 또는 결과 0건 |
| 응답 지연 | 평소보다 훨씬 느린 응답 | 최근 36번 응답의 평균 + 3×표준편차를 넘고, 1초 이상 |

**주요 기능**
- **동물 언덕:** 측정소의 상태에 따라 동물의 모습과 하늘이 바뀝니다. 서울 25개 구 가운데 5곳까지 골라 볼 수 있습니다.
- **단톡방:** 동물들이 공기 소식을 말하고, 데이터가 끊긴 친구를 찾습니다.
- **3시간 뒤 예상과 내일 예보:** 직접 계산한 PM2.5 예상과 에어코리아의 공식 예보를 함께 보여 줍니다.
- **24시간 그래프와 공기 순위:** 고른 동네의 변화와, 지금 서울에서 공기가 좋은 5곳을 보여 줍니다.
- **수집 성공률 공개:** 최근 24시간 동안 데이터를 얼마나 잘 받았는지 그대로 보여 줍니다.
- **아이폰 위젯:** 고른 동네의 공기 상태를 아이폰 홈 화면에서 보는 위젯을 구현했습니다.

**데이터가 오는 길**

```
Supabase 알람(15분마다) → GitHub Actions 수집 → 서울 중간 다리(Vercel) → 에어코리아 API
                                  ↓
                        Supabase DB(PostgreSQL) → Vercel 서버 함수 → 웹 화면(PWA)
```

## 2. 실행 방법

Python 3.11 이상에서 실행합니다.

```bash
pip install -r requirements-dev.txt
```

`requirements.txt`에는 수집과 Vercel 서버 함수에 필요한 것(requests, PyYAML, psycopg)만 있고, `requirements-dev.txt`에 내 PC용 Streamlit 화면·엑셀 보고서·시험 도구가 더해져 있습니다. GitHub Actions 수집과 Vercel은 `requirements.txt`만 설치합니다.

**실제 수집** (에어코리아 인증키 필요, 키는 환경변수로만 받습니다. 설정 파일에 키를 쓰면 실행을 막습니다.)

공공데이터포털은 같은 키를 두 모양으로 줍니다. **Decoding 키**(`%`가 없는 것)를 넣으세요. Encoding 키(`%2B`, `%3D` 같은 글자가 든 것)를 넣어도 프로그램이 Decoding 키로 되돌려 씁니다.

Windows (PowerShell):

```powershell
$env:AIRKOREA_SERVICE_KEY = "발급받은 키"
```

Mac·Linux (bash):

```bash
export AIRKOREA_SERVICE_KEY="발급받은 키"
```

먼저 한 번만 불러서 연결을 확인합니다. 세 측정소의 응답이 화면에 나오고, 키는 출력되지 않습니다.

```bash
python -m src.collector --once
```

> HTTP 403이 나면 키 형식부터 확인하세요. 앞뒤 공백 없이 키 전체를 넣었는지, 발급 직후라 아직 키가 활성화되지 않았는지도 함께 봅니다.

```bash
python -m src.main --once
```

```bash
python -m src.main
```

- `--once`는 한 바퀴만 돌리고, 옵션 없이 실행하면 15분마다(설정 `collect_interval_min`) 계속 돕니다.
- 기록은 `data/zoo.db`에 쌓이고, 자정이 지나면 전날의 "단톡방 상"을 올립니다.
- 하루 호출 수는 3곳 × 96번 = **288건**으로, 하루 한도 500건 안에 들어갑니다.
- 한도는 기능마다 따로 셉니다. 수집할 때 서울 전체 값(시도별 조회, 보통 한 시간에 1~2건, 늦게 올리는 구가 있으면 15분마다, 접속 실패 때 2번까지 더 불러 최대 하루 288건)과 내일 예보(예보통보 조회, 보통 하루 4건)도 받지만, 위의 측정소별 조회 한도를 쓰지 않습니다.
- 응답을 못 받은 일시적인 실패(타임아웃, 연결이 끊김)에만 3초 뒤 **1번 더** 부릅니다(설정 `api.retry_count`, `api.retry_wait_sec`). HTTP 403·500 같은 오류나 API 오류 코드는 다시 불러도 낫지 않으므로 다시 부르지 않습니다. 시도마다 `calls`에 한 줄씩(`attempt` = 1, 2) 남아서 호출 수를 그대로 셀 수 있습니다.
- 그래서 실제 호출 수는 288건 + 실패한 호출 수입니다. 서울 중간 다리를 쓰기 전 24시간(12-25 22:00~12-26 22:00)에는 500건을 불러 한도에 닿았고, 쓴 뒤에는 하루 약 300건이 되는 속도입니다(5절 "실제 수집 결과").
- 다시 부르는 횟수는 더 늘리지 않습니다. **최악의 경우 한도를 넘을 수 있습니다.** 에어코리아 서버가 하루 내내 응답하지 않으면 288 × 2 = 576건이 되어 500건을 넘습니다. 한도를 넘은 뒤 API가 돌려주는 한도 초과 오류 코드는 다시 부르지 않습니다. 같은 키로 PC 수집이나 접속 시험을 함께 돌리면 그 호출도 더해집니다.

**GitHub Actions에서 API 접속 시험** (수동 실행만, `.github/workflows/api-check.yml`)

<details>
<summary>펼쳐 보기: Secret 등록, 실행, 결과 읽는 법</summary>

해외에 있는 GitHub Actions 실행기에서도 `apis.data.go.kr`이 응답하는지 확인하는 시험입니다.
- **Secret 등록:** 저장소 Settings → Secrets and variables → Actions → New repository secret에서 이름을 `AIRKOREA_SERVICE_KEY`로, 값을 인증키로 넣습니다. Decoding 키를 권합니다. 비어 있으면 호출하지 않고 등록 안내와 함께 실패로 끝납니다.
- **실행:** Actions 탭 → "API 접속 시험" → Run workflow를 누릅니다. Run workflow 버튼은 워크플로 파일이 기본 브랜치(main)에 있어야 보이므로, 이 워크플로를 넣는 PR을 머지한 뒤에 실행할 수 있습니다.
- **호출 수:** 한 번 실행에 측정소 3곳 × 1번 = **호출 3건**을 씁니다. 자동 실행(schedule, push)은 없습니다. PC에서 15분 수집(하루 288건, 재시도 별도)을 같은 키로 돌리는 날에는 시험을 70번 넘게 돌리면 하루 한도 500건을 넘으니 주의하세요. 접속 시험은 다시 부르지 않고 한 번씩만 부릅니다.
- **결과:** 측정소마다 HTTP 상태, 결과 건수, 응답 시간, 실패 시 오류 종류가 한 줄씩 나오고, 실행기의 나라·지역과 IP 대역(앞 두 자리)이 한 줄 나옵니다. 맨 앞에는 "키 모양: 길이 88, % 없음, 따옴표 없음, 공백 없음 → Decoding 키 모양"처럼 Secret 값의 모양만 한 줄 나옵니다(키 내용은 한 글자도 나오지 않음). HTTP 403이 나면 이 줄로 따옴표·공백·일부만 복사 같은 등록 실수인지 먼저 가립니다. 수집 결과는 저장하지 않습니다(DB·artifact 없음).
- **키 가리기:** GitHub는 Secret 원문만 로그에서 가립니다. 그래서 워크플로가 맨 먼저 원문, Decoding 값, URL 인코딩 모양을 모두 `::add-mask::`로 등록합니다. 프로그램도 오류 문구, DB, 로그(예외 추적 포함)에서 이 모든 모양을 `***`로 바꿉니다.

</details>

**GitHub Actions 수집 + Supabase 저장** (`.github/workflows/collect.yml`, Supabase pg_cron이 15분마다 실행 + 수동 실행)

<details>
<summary>펼쳐 보기: Supabase 준비, 15분 알람 등록·확인·중지, 토큰 교체, 보안</summary>

수집을 내 PC 대신 GitHub Actions가 하고, 기록은 Supabase(PostgreSQL)에 쌓는 방식입니다. 환경변수 `DATABASE_URL`이 `postgresql://`로 시작하면 프로그램이 PostgreSQL을 쓰고, 없으면 지금처럼 `data/zoo.db`(SQLite)를 씁니다. 발표용 데이터(`data/demo.db`)는 늘 내 PC의 SQLite입니다.

준비 순서:
1. [Supabase](https://supabase.com)에서 새 프로젝트를 만듭니다. 지역(Region)은 **Northeast Asia (Seoul)** 를 고릅니다. DB 비밀번호는 비밀번호 관리 프로그램 같은 안전한 곳에 둡니다.
2. 프로젝트 위쪽의 **Connect**에서 **Session pooler** 주소(`postgresql://postgres.….pooler.supabase.com:5432/postgres` 꼴)를 복사하고, `[YOUR-PASSWORD]` 자리에 DB 비밀번호를 넣습니다. 비밀번호에 `@` `/` `:` `#` 같은 글자가 있으면 URL 인코딩(`@` → `%40`)해서 넣습니다.
   - **Direct connection**(`db.….supabase.co:5432`)은 쓰지 마세요. IPv6 전용인데 GitHub 실행기는 IPv6로 나가지 못해 접속이 안 됩니다.
3. GitHub 저장소 Settings → Secrets and variables → Actions → New repository secret에서 이름을 `SUPABASE_DB_URL`로, 값을 2의 주소로 등록합니다. `AIRKOREA_SERVICE_KEY`도 등록되어 있어야 합니다.
4. Actions 탭 → "수집" → Run workflow로 한 번 돌려 봅니다(호출 3건). 표는 처음 실행할 때 프로그램이 만듭니다.
5. Supabase의 Table Editor에서 `calls`, `records`, `messages`에 줄이 생겼는지 확인합니다. `calls.runner`에 실행기 회사·대역(예: `Microsoft AS8075 20.161.x.x US-Virginia`)이 남습니다.
6. 15분마다 자동으로 돌리려면 아래 "pg_cron으로 15분마다 실행"을 따라 Supabase에 알람을 등록합니다. 같은 키로 PC 수집을 함께 돌리면 하루 한도 500건을 넘으니 PC 수집은 멈춥니다.

**pg_cron으로 15분마다 실행**

GitHub의 `schedule`은 정해진 시각을 보장하지 않습니다. 사용량이 많으면 늦어지고, 일부는 버려질 수 있습니다([문서](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)). 이 저장소에서도 schedule 실행이 한 번도 생기지 않았습니다. 그래서 `collect.yml`의 실행 조건은 `workflow_dispatch` 하나만 두고, Supabase가 15분마다 GitHub API로 실행을 요청합니다. 수집은 그대로 GitHub Actions가 합니다.

```
pg_cron(7·22·37·52분 알람) → pg_net(HTTP 요청) → GitHub API(workflow_dispatch) → collect.yml → 에어코리아 → Supabase
```

- [pg_cron](https://supabase.com/docs/guides/cron): DB 안의 알람 시계입니다. 정해진 시각에 SQL을 실행합니다.
- [pg_net](https://supabase.com/docs/guides/database/extensions/pg_net): DB에서 HTTP 요청을 보냅니다. 요청은 나중에 따로 보내지고(비동기), 응답은 `net._http_response`에 6시간 동안 남습니다.
- [Vault](https://supabase.com/docs/guides/database/vault): DB 안의 암호화된 금고입니다. 토큰을 SQL에 그대로 쓰지 않고 이름으로 꺼냅니다.
- [Fine-grained token](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens): 저장소와 권한을 좁게 고른 GitHub 출입증입니다. [workflow_dispatch API](https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event)는 Actions 쓰기 권한이 필요합니다.

준비:
1. GitHub → Settings → Developer settings → Fine-grained tokens에서 토큰을 만듭니다. 저장소는 `zoo-air-talk`만 고르고, 권한은 Actions의 Read and write만 줍니다. 만료일을 정하고 달력에 적어 둡니다. **토큰은 채팅, 이슈, 커밋, 파일 어디에도 적지 않습니다.**
2. Supabase → Database → Extensions에서 `pg_cron`과 `pg_net`을 켭니다.
3. SQL Editor에서 토큰을 Vault에 넣습니다. 실행한 뒤 이 쿼리는 SQL Editor에서 지웁니다(토큰이 쿼리 기록에 남지 않게).

```sql
select vault.create_secret('여기에_토큰', 'github_actions_token');
```

등록 (UTC와 한국 시간의 차이는 정확히 9시간이라 분은 같습니다):

```sql
select cron.schedule(
  'collect-every-15min',
  '7,22,37,52 * * * *',
  $$
  select net.http_post(
    url := 'https://api.github.com/repos/SilverStarGo/zoo-air-talk/actions/workflows/collect.yml/dispatches',
    headers := jsonb_build_object(
      'Authorization', 'Bearer ' || (select decrypted_secret from vault.decrypted_secrets where name = 'github_actions_token'),
      'Accept', 'application/vnd.github+json',
      'Content-Type', 'application/json',
      'User-Agent', 'zoo-air-talk-cron'
    ),
    body := '{"ref":"main"}'::jsonb,
    timeout_milliseconds := 10000
  );
  $$
);
```

- `headers`를 직접 주면 pg_net의 기본 `Content-Type`이 사라지므로 직접 넣습니다. GitHub API는 `User-Agent`가 없으면 거절합니다.
- `timeout_milliseconds`의 기본값은 2초입니다. 2초를 넘기면 GitHub가 받았는지 알 수 없으므로 10초로 늘립니다.

확인 (다음 7·22·37·52분이 지난 뒤):

```sql
-- 알람이 울렸는지 (succeeded는 요청을 줄 세웠다는 뜻이고, GitHub가 받았다는 뜻은 아닙니다)
select status, return_message, start_time from cron.job_run_details order by start_time desc limit 5;

-- GitHub가 받았는지 (응답은 6시간만 남습니다)
select status_code, content, timed_out, error_msg, created from net._http_response order by created desc limit 5;
```

- 2xx는 성공입니다(문서는 200, 예전에는 204). 401은 토큰 오류나 만료입니다. 403·404는 토큰에서 고른 저장소와 Actions 권한을 확인합니다.
- Actions 탭에 "수집" 실행이 생기고, Supabase의 `calls` 표에 새 줄이 쌓이면 끝입니다. 1시간 동안 4번 연속 도는지 봅니다.

중지:

```sql
select cron.unschedule('collect-every-15min');
```

토큰 교체 (만료 전, 또는 토큰이 새어 나갔을 때):
1. GitHub에서 같은 조건(저장소 `zoo-air-talk`만, Actions의 Read and write만)으로 새 토큰을 만듭니다.
2. SQL Editor에서 Vault 값을 바꾸고, 실행한 뒤 이 쿼리를 지웁니다. 알람은 실행할 때마다 Vault에서 토큰을 새로 읽으므로 다시 등록하지 않아도 됩니다.

```sql
select vault.update_secret(
  (select id from vault.secrets where name = 'github_actions_token'),
  '여기에_토큰'
);
```

3. 다음 실행에서 `net._http_response`가 2xx인지 확인한 뒤, GitHub에서 예전 토큰을 삭제(Delete)합니다.

알아 둘 점: pg_net은 요청을 보내기 전까지 복호화한 토큰을 `net.http_request_queue`에 잠깐 적어 둡니다. 그동안 DB에 로그인할 수 있는 역할은 읽을 수 있으므로, 토큰 권한을 최소로 둡니다([문서](https://supabase.com/docs/guides/functions/schedule-functions)).

알아 둘 것:
- **비밀번호와 접속 문자열은 채팅, 이슈, 커밋, 파일 어디에도 적지 않습니다.** GitHub Secret과 내 PC의 환경변수에만 넣습니다. 프로그램은 로그·오류·DB에 남는 글에서 비밀번호와 인증키를 `***`로 가리고, 워크플로는 둘 다 `::add-mask::`로 등록합니다.
- **무료 플랜은 7일 동안 활동이 없으면 프로젝트가 일시 정지됩니다.** 15분 수집을 켜 두면 활동이 계속 생기지만, 수동 실행만 하는 동안에는 멈출 수 있습니다. 멈추면 Supabase 대시보드에서 다시 켭니다(Restore).
- **보안:** 프로그램은 모든 표에 행 수준 보안(RLS)을 켭니다(정책 없음). Supabase는 public 스키마의 표를 anon 키로 REST API에 공개하는데, RLS가 켜져 있으면 anon 키로는 아무것도 읽거나 쓸 수 없습니다. 우리 프로그램은 DB 비밀번호로 직접 붙으므로 영향을 받지 않습니다.
- **내 PC에서 Supabase 기록 보기:** 환경변수 `DATABASE_URL`에 같은 주소를 넣고 `streamlit run src/app.py`나 `python -m src.report`를 실행합니다. incident-report 스크립트는 아직 내 PC의 SQLite만 읽습니다.
- **하루 시상·변화 대사:** `--once`로 매번 새로 시작해도 마지막으로 돈 날짜, 시상한 날, 변화 대사 시각을 DB의 `meta` 표에 두므로, 날짜가 바뀐 뒤 첫 실행에서 한 번만 시상하고 변화 대사의 3시간 쉬는 시간도 지켜집니다.
- **시험 워크플로** (`.github/workflows/tests.yml`): pull request마다 PostgreSQL 컨테이너를 띄워 pytest 전체를 SQLite와 PostgreSQL 둘 다로 돌립니다. 실제 API와 Secret은 쓰지 않습니다. 내 PC에서 PostgreSQL로도 시험하려면 시험용 DB 주소를 `TEST_DATABASE_URL`에 넣습니다(시험마다 새 스키마를 만들고 지우며, 다른 표는 건드리지 않습니다).

</details>

**내 PC용 화면 (Streamlit)**

배포 화면보다 먼저 만든 화면이라 모양이 다릅니다. 고장을 일부러 만드는 발표용 버튼은 이 화면에만 있습니다.

```bash
streamlit run src/app.py
```

이 화면은 DB만 읽고 API를 부르지 않습니다. 그래서 인터넷이 없어도 저장된 기록으로 볼 수 있습니다.

위쪽 동물 카드 3장은 바탕화면 위젯과 같은 픽셀 그림(`src/sprites.py`)으로 그리고, 상태마다 같은 움직임으로 움직입니다. 움직임은 CSS로만 돌고(JavaScript 없음), 컴퓨터에서 '움직임 줄이기'를 켜 두면 멈춘 그림으로 보입니다. 측정값, 측정 시각, 상태 메시지, 출처는 그림과 따로 그대로 보여 줍니다. 단톡방에서 동물이 말한 줄에는 이모지 대신 그 동물의 작은 픽셀 그림이 붙고, 알림과 상 발표는 그대로입니다. 발표용 데이터 화면도 같은 그림을 씁니다.

**배포 화면: Vercel + PWA** (휴대폰 홈 화면에 설치할 수 있는 웹 화면, Supabase를 읽기만 함)

```
휴대폰·PC 브라우저 → public/ (HTML 한 장 + PWA) → /api/state (Vercel 서버 함수, 서울 icn1) → Supabase (읽기 전용 계정)
```

- `api/state.py`: Vercel 서버 함수입니다. 동물 카드와 단톡방 JSON을 돌려주며, 내용은 `src/web_api.py`가 Streamlit 화면과 같은 계산 함수(`animal_cards`, `chat_rows`)로 만듭니다. Vercel이 60초 동안 같은 답을 돌려주므로 DB를 자주 부르지 않습니다.
- `api/airkorea.py`: 수집용 중간 다리입니다. 해외에 있는 GitHub 실행기에서 에어코리아 접속이 자주 끊겨, 서울에 있는 이 함수가 대신 물어봅니다. 인증키는 수집할 때마다 헤더로 받아 쓰고 저장하지 않으며, 정해 둔 기능 3개만 부릅니다. `collect.yml`의 `AIRKOREA_RELAY_URL` 줄을 지우면 예전처럼 직접 부릅니다. 내 PC에서 수집할 때는 거치지 않습니다.
- `public/`: 화면(`index.html`, `app.js`, `style.css`), 동물 그림(`animals.js`), 그래프(`chart.js`)와 PWA 설정(`manifest.webmanifest`, `sw.js`, 아이콘)입니다. 화면은 1분마다 새로 읽습니다. 동물들은 이어진 언덕에 함께 있고, 하늘은 측정소마다 그 상태대로 따로 바뀝니다. "편집"으로 동물을 빼고(1마리는 남음), "동네 추가"로 서울의 다른 구에 사는 동물을 언덕에 더할 수 있습니다(모두 5곳까지). 더한 동물의 표정은 마지막 값 하나로 정하고, 3시간 뒤 예상, 그래프와 단톡방 대사도 나옵니다. 대사는 저장하지 않고 쌓아 둔 시각별 값에서 볼 때마다 만들며, 시각은 측정 시각입니다. 다른 구의 값은 이미 받는 응답을 저장한 것이라 호출이 늘지 않고, 고른 내용은 그 기기에만 저장됩니다. 그 아래에는 3시간 뒤 PM2.5 예상(`src/predict.py`, 직접 계산한 참고용 값), 내일 서울 초미세먼지 공식 예보(`src/forecast.py`가 하루 네 번 발표에 맞춰 받음, 원문을 펼쳐 볼 수 있음), 최근 24시간 PM2.5 그래프(값이 없는 시간은 선을 끊고, 같은 값을 표로도 볼 수 있음. 동물을 누르면 누른 동물의 선만 보이고, 다시 누르면 빠짐)와 단톡방이 있고, 그래프 아래에는 기본 3곳의 최근 24시간 수집 성공률(다시 불러서 성공한 것 포함)과 모든 측정소가 실패한 회차 수를 보여 줍니다. 서비스 워커는 화면 파일만 저장해 두고 데이터(`/api/`)는 저장하지 않습니다.
- `vercel.json`: 함수 지역을 서울(`icn1`)로 둡니다. DB가 서울에 있어서 기본 지역(미국)보다 빠릅니다.
- DB 연결은 `Store.postgres_readonly`로 엽니다. 표를 만들지 않고 모든 트랜잭션을 읽기 전용으로 엽니다.

내 PC에서 미리 보기 (Vercel과 같은 코드, DB는 `data/zoo.db` 또는 `DATABASE_URL`):

```bash
python -m src.web_preview
```

`http://127.0.0.1:8000`을 엽니다.

배포 준비:

<details>
<summary>펼쳐 보기: 읽기 전용 계정, Vercel 설정, 되돌리는 법</summary>

1. Supabase SQL Editor에서 **읽기 전용 계정** `zoo_reader`를 만듭니다. 비밀번호는 영문과 숫자로만 직접 정해 `여기에_비밀번호` 자리에 넣고, 실행한 뒤 쿼리를 지웁니다. 화면에 필요한 여섯 표(`records`, `states`, `messages`, `forecasts`, `city`, `districts`)와 `calls`의 네 칸(수집 성공률 계산용)만 읽을 수 있고, `findings`·`meta`는 읽지 못합니다. 모든 표에 RLS가 켜져 있으므로 이 계정에만 읽기 정책을 붙입니다. anon 키는 계속 막혀 있습니다.

```sql
create role zoo_reader with login password '여기에_비밀번호';
grant usage on schema public to zoo_reader;
grant select on public.records, public.states, public.messages to zoo_reader;
create policy zoo_reader_read on public.records for select to zoo_reader using (true);
create policy zoo_reader_read on public.states for select to zoo_reader using (true);
create policy zoo_reader_read on public.messages for select to zoo_reader using (true);
grant select (station, called_at, attempt, error) on public.calls to zoo_reader;
create policy zoo_reader_read on public.calls for select to zoo_reader using (true);
grant select on public.forecasts to zoo_reader;
create policy zoo_reader_read on public.forecasts for select to zoo_reader using (true);
grant select on public.city to zoo_reader;
create policy zoo_reader_read on public.city for select to zoo_reader using (true);
grant select on public.districts to zoo_reader;
create policy zoo_reader_read on public.districts for select to zoo_reader using (true);
```

   이미 `zoo_reader`를 만들었다면 아직 실행하지 않은 줄만 실행합니다. `calls` 권한이 없으면 화면에서 수집 성공률 칸만, `forecasts` 권한이 없으면 내일 예보 칸만, `city` 권한이 없으면 3시간 뒤 예상 칸만 숨고 나머지는 그대로 나옵니다. `districts` 권한이 없으면 다른 구를 추가할 수 없습니다. `forecasts`, `city`, `districts` 표는 수집이 한 번 돌아야 생깁니다.

2. Supabase 위쪽 **Connect**에서 **Transaction pooler**(포트 `6543`) 주소를 복사합니다. 사용자 이름 `postgres.<프로젝트ref>`를 `zoo_reader.<프로젝트ref>`로 바꾸고, `[YOUR-PASSWORD]` 자리에 1의 비밀번호를 넣습니다. 서버 함수는 요청마다 잠깐 붙었다 끊으므로 Transaction pooler가 맞습니다. Connect 화면(Direct → Connection string)에 Transaction pooler가 없으면 Session pooler 주소를 복사해 포트만 `5432`에서 `6543`으로 바꿉니다(같은 주소에서 포트로 방식을 나눔).
3. Vercel → **Add New → Project** → `zoo-air-talk`를 Import합니다. Framework Preset은 **Other**, Root Directory는 `./` 그대로 둡니다. `vercel.json`의 `"framework": null`이 Other로 고정하므로, 화면에서 `Python`으로 잡혀 보여도 이 값이 앞섭니다. (Python 프리셋으로 배포하면 `src/app.py`·`src/main.py`에서 시작점을 찾다가 `PYTHON_ENTRYPOINT_NOT_FOUND`로 실패합니다.)
4. **Environment Variables**에 이름 `SUPABASE_READ_URL`, 값 2의 주소를 넣고 **Deploy**를 누릅니다.
5. 배포 주소 뒤에 `/api/state`를 붙여 열어 JSON이 나오는지 보고, 주소를 휴대폰으로 열어 **홈 화면에 추가**합니다.

- 주소와 비밀번호는 채팅, 이슈, 커밋, 파일 어디에도 적지 않습니다. Vercel 환경변수에만 넣습니다. 접속 오류 메시지의 비밀번호는 가려지고, 화면에는 "데이터를 불러오지 못했어요"만 보입니다.
- `main`에 병합할 때마다 Vercel이 새로 배포합니다. 읽기 계정을 없애려면 일곱 표의 정책을 지우고(`drop policy zoo_reader_read on public.records;`를 `states`, `messages`, `calls`, `forecasts`, `city`, `districts`에도), 권한을 거둔 뒤(`revoke select on public.records, public.states, public.messages, public.forecasts, public.city, public.districts from zoo_reader;`, `revoke select (station, called_at, attempt, error) on public.calls from zoo_reader;`, `revoke usage on schema public from zoo_reader;`) `drop role zoo_reader;`를 실행합니다.

</details>

**발표용 데이터** (실제 기록과 다른 `data/demo.db`에만 씁니다. API를 부르지 않습니다.)

```bash
python -m src.demo replay
```

```bash
python -m src.demo fault freeze 종로구
```

- `replay`: 고장이 섞인 하루 치(10분 × 144번)를 한 번에 재생합니다.
- `fault`: `latency`(응답 지연), `drop`(값 지우기), `freeze`(측정 시각 멈추기) 중 하나를 고르고 측정소를 정합니다.
- 내 PC용 화면(Streamlit)의 사이드바에서 "발표용 데이터"를 고르면 같은 버튼을 쓸 수 있습니다.

**바탕화면 위젯** (Windows 등, Python 기본 tkinter만 씀)

```bash
python -m src.widget
```

- 바탕화면 오른쪽 아래에 작은 창이 항상 위에 떠 있습니다. 끌어서 옮길 수 있고, ✕로 닫습니다.
- 측정소마다 한 줄씩 동물, 지금 모습(뛰어놂·잠듦·배고픔·마스크·느릿느릿), 마지막 측정 시각, PM2.5를 보여 줍니다.
- 동물은 몸통 전체를 16×18칸 픽셀 그림(`src/sprites.py`)으로 그리고, 상태마다 움직입니다. 뛰어놂은 콩콩 뛰며 ♪, 느릿느릿은 반쯤 감은 눈으로 옆걸음, 마스크는 좌우로 흔들며 "콜록", 배고픔은 꾸벅 내려가며 "꼬르륵", 잠듦은 감은 눈에 "Zzz"입니다. 움직임은 1분 새로 읽기와 따로, 동물마다 자기 상태의 간격(0.16~1초)으로 다시 그립니다.
- 화면(`src/app.py`)과 같은 계산을 써서, 웹 화면과 같은 상태·숫자가 나옵니다.
- 수집하지 않고 배포 화면의 `/api/state`를 1분마다 읽습니다. 그래서 비밀값 없이 어느 PC에서나 배포 화면과 같은 값이 나옵니다. 인터넷이 끊기면 "잠시 후 다시"를 보여 줍니다.
- `python -m src.widget --local`은 내 PC의 `data/zoo.db`를 읽기 전용으로 읽습니다. 수집기(`python -m src.main`)를 따로 켜 두어야 값이 바뀝니다. DB가 없으면 "아직 기록 없음", 수집기가 쓰는 중이라 잠겨 있으면 "잠시 후 다시"를 보여 줍니다.

**엑셀 보고서**

```bash
python -m src.report --date 2026-12-21
```

- `--demo`를 붙이면 발표용 DB를 읽고, 날짜를 빼면 어제 보고서를 만듭니다.
- 보고서는 `data/report_날짜.xlsx`로 저장되고, 시트는 "요약", "이상 목록", "수상" 세 개입니다.

## 3. 실행 화면

### 배포 화면 (실제 데이터)

https://zoo-air-talk.vercel.app 에서 볼 수 있고, 휴대폰 홈 화면에 설치할 수 있습니다.

<img src="docs/screenshot_web.png" alt="휴대폰 크기로 본 배포 화면. 맑은 하늘 아래 세 동물이 만세를 하고, 오른쪽 위에 물음표와 트로피 버튼, 아래에 3시간 뒤 예상, 내일 예보, 24시간 그래프, 연보라색 단톡방이 있음" width="320">

2026-12-28 09:00의 실제 데이터로 찍은 화면입니다. 세 측정소 모두 통합대기환경 등급이 2(보통)라 하늘이 맑고 동물들이 만세를 합니다. 그 아래로 동네를 더하고 빼는 버튼, 직접 계산한 3시간 뒤 예상(9시 측정값으로 계산한 12시 값), 에어코리아의 내일 예보, 최근 24시간 그래프와 수집 성공률, 단톡방이 나옵니다. 그래프에서 선이 끊긴 곳은 값이 없던 시간입니다. (출처: 한국환경공단 에어코리아)

<img src="docs/screenshot_ranking.png" alt="송파구 호랑이를 언덕에 더하고 트로피 버튼을 눌러 지금 공기 순위를 펼친 모습. 1~3위에 메달이 붙고, 값이 빈 성북구 돼지는 우는 얼굴임" width="320">

오른쪽 위 트로피 버튼은 화면을 내려도 고정되어 있습니다. 누르면 "지금 공기 순위"가 펴지고, "순위 닫기"를 누르면 접힙니다. 서울 25개 구의 같은 시각 PM2.5를 견주어 5위까지 보여 주고(PM2.5가 같으면 PM10이 낮은 순), 값이 비었거나 끊긴 곳은 "지금 조용한 곳"에 우는 얼굴로 적습니다. 그 왼쪽의 물음표 버튼을 누르면 동물 표정의 뜻과 추가한 동네가 무엇이 다른지(하루 호출 한도) 볼 수 있습니다.

### 고장을 만든 화면 (발표용 데이터)

<img src="docs/screenshot_freeze.png" alt="발표용 데이터에서 종로구의 측정 시각을 멈춘 화면. 종로구만 밤하늘이 되고 곰이 잠들었으며, 단톡방에서 토끼가 곰을 찾고 메시지에 안 읽은 수 1이 붙음" width="320">

실제로 난 고장이 아니라, 발표용 데이터에서 종로구의 측정 시각을 일부러 멈추고(`python -m src.demo fault freeze 종로구`) 배포 화면과 같은 화면으로 내 PC에서 찍은 것입니다. 맨 위의 노란 안내 줄은 사진에만 넣은 표시입니다. 발표용 데이터에는 서울 전체 값과 예보가 없어 3시간 뒤 예상, 내일 예보, 순위는 나오지 않습니다.
- 종로구의 하늘만 밤이 되고 곰이 잠듭니다(갱신 정지). 그래프에서도 종로구 선이 23시에서 끊기고, 단톡방에 "종로구 측정소의 새 데이터가 2시간째 없습니다" 알림이 뜹니다.
- 토끼가 곰을 찾습니다.
- 곰이 잠든 뒤 올라온 메시지에는 안 읽은 수 **1**이 붙습니다. 곰이 깨어나면 모두 읽음으로 바뀝니다.
- 값은 지우지 않고 마지막 측정값을 "23:00 멈춤"과 함께 그대로 보여 줍니다.

## 4. 상태별 표현

여러 상태가 겹치면 우선순위가 높은 것 하나만 보여 줍니다. 값을 믿을 수 없을 때는 공기보다 데이터 문제를 먼저 알리기 위해서입니다.

| 우선순위 | 상태 | 동물 모습 | 단톡방 |
|---|---|---|---|
| 1 | 갱신 정지 (호출 계속 실패 포함) | 💤 잠듦 | 말이 없고, 다른 동물이 걱정하며 찾음. 잠든 뒤 메시지는 안 읽음으로 남음 |
| 2 | 결측 | 🍚 배고픔 | "오늘 내 밥(데이터) 어디 갔어?" |
| 3 | 공기 나쁨 (통합대기환경 등급 3·4) | 😷 마스크 | "콜록, 여기 공기 별로야" |
| 4 | 응답 지연 | 🐢 느릿느릿 | 느리다는 대사 |
| 5 | 공기 좋음·보통 (등급 1·2) | 🏃 뛰어놂 | "오늘 산책 각이다" |

- 동물: 종로구 🐻 곰(느긋함), 강남구 🐰 토끼(걱정 많음), 영등포구 🦊 여우(장난기 많음). `config.example.yaml`에서 바꿀 수 있습니다.
- 대사는 `dialogue.yaml`에 있습니다. 초미세먼지가 3시간 사이 5㎍/㎥ 넘게 바뀌면 "공기가 좀 맑아졌네" 같은 변화 대사가 올라옵니다. 같은 동물은 3시간에 한 번만 말합니다.
- **AI 대사:** 기본 3곳의 동물이 새로 말할 때, 정해 둔 대사를 AI(Groq의 `openai/gpt-oss-120b`)가 같은 뜻의 새로운 말로 바꿉니다(`src/ai_dialogue.py`). 상태 판단은 규칙이 그대로 하고, AI에는 동물과 구 이름, 상태, 원래 대사, 최근 대화만 보냅니다. 환경변수 `GROQ_API_KEY`가 없거나, 하루 60번(무료 한도 100번)을 넘거나, 호출이 실패하거나, 숫자나 상태와 반대되는 말이 섞이면 원래 대사를 씁니다. 잠든 친구를 찾는 말과 추가한 동네의 말은 바꾸지 않습니다.
- **수집이 아예 멈추면** (마지막 호출이 45분, 3회차보다 오래되면) 웹 화면과 위젯에 "수집이 멈췄어요" 안내를 띄웁니다. 잠드는 판정은 수집할 때만 하므로, 이 안내가 없으면 동물이 마지막 모습으로 남아 정상처럼 보입니다. 호출이 실패하는 것은 수집이 도는 것이라 이 안내에 해당하지 않습니다.
- 세 마리가 모두 잠들면 "지금은 모든 측정소의 소식이 없습니다" 알림을 한 번만 띄웁니다.
- 자정에는 전날 기록으로 상을 줍니다. 동점이면 함께 받고, 해당하는 곳이 없으면 그 상은 주지 않습니다. 배포 화면에는 상 대신 "지금 공기 순위"가 나오고, 상은 Streamlit 화면의 단톡방에서 볼 수 있습니다.
  - 🏆 최고의 공기상: 초미세먼지 평균이 가장 낮은 곳. 직접 계산한 값이고, 기록이 18건 이상인 곳만 대상입니다.
  - 🏆 잠꾸러기상: 갱신 정지 시간이 가장 긴 곳
  - 🏆 느림보상: 평균 응답 시간이 가장 긴 곳. 측정소의 성능이 아니라 API 응답 시간입니다.

## 5. 테스트 결과

```bash
python -m pytest -q
```

내 PC 결과는 `719 passed, 50 skipped`입니다(skipped는 `TEST_DATABASE_URL`이 없을 때 건너뛰는 PostgreSQL 시험이고, pull request의 "시험" 워크플로에서는 PostgreSQL 컨테이너로 함께 돕니다). 실제 API는 부르지 않고, `samples/`의 가짜 응답과 테스트 안에서 만든 데이터로 시험합니다.

| 기획서 7-1 시험 | 파일 | 결과 |
|---|---|---|
| 고장 시험 (지연·값 삭제·측정 시각 고정) | `test_demo.py`, `test_stale.py`, `test_missing.py`, `test_latency.py` | 고장 버튼 3종 모두 찾음 (3/3). 하루 재생에 섞은 고장 3종도 모두 찾음 (3/3), 놓친 것 0 |
| 오탐 확인 | `test_demo.py::test_replay_without_faults_is_calm` | 고장 없는 하루 재생(435번 호출)에서 이상 판정 0건 |
| 우선순위 시험 | `test_state.py` | 통과 |
| 모두 잠든 경우 | `test_main.py` | 알림 한 번만 뜸 |
| 읽음 표시 | `test_read_count.py` | 통과 (9개) |
| 변화 대사 | `test_change_dialogue.py` | 통과. 갱신 정지·결측일 때는 안 올라옴 |
| 시상 (정답을 아는 하루, 동점, 해당 없음) | `test_summary.py` | 통과 |
| 중복 저장 | `test_store.py` | 같은 응답을 두 번 저장해도 기록 수 그대로 |
| 보고서 검증 | `test_report.py` | 기록의 건수·평균이 엑셀 칸 값과 같음 |
| 픽셀 그림·움직임 | `test_sprites.py`, `test_pixel_web.py` | 위젯과 Streamlit 화면이 같은 그림·움직임. 잠들면 눈 감음, 마스크는 공기 나쁨일 때만 |
| 바탕화면 위젯 | `test_widget.py` | 배포 화면과 같은 값, 인터넷 끊김·DB 없음·잠김일 때 안내 표시, 읽기만 함 |
| Vercel 화면·PWA | `test_web_api.py` | Streamlit과 같은 카드·단톡방 값, 읽기 전용 연결에서 쓰기는 막힘, 오류 때 503과 비밀값 없는 안내, 서비스 워커는 데이터를 저장하지 않음 |
| 서울 중간 다리 | `test_relay.py` | 통과. 다리를 거쳐도 같은 값, 접속 실패만 다시 부름, 인증키가 주소와 기록에 남지 않음, 정해 둔 기능만 부름 |
| 내일 공식 예보 | `test_forecast.py` | 통과. 새 발표가 있을 때만 부름, 예보가 실패해도 수집은 계속됨 |
| 3시간 뒤 예상 | `test_predict.py` | 통과. 계산식 값 확인, 빈 값을 앞뒤 값이나 서울 평균으로 채움, 서울 값을 받은 시각에는 다시 부르지 않음, 다른 구의 하루 기록은 처음 한 번만 채움 |
| 플러그인 훅·장애 집계 | `test_plugin_hooks.py`, `test_plugin_incidents.py` | `.env`·`*.db`·인증키·실패한 테스트가 있으면 커밋을 막음 |

> 위 수치는 가짜 데이터로 얻은 결과입니다.

### 실제 수집 결과

2026-12-23 10:57부터 12-24 11:52까지 82회차의 실제 호출 기록(`calls` 표)을 직접 계산한 값입니다. 하루 남짓의 기록이라 경향으로만 봅니다.

| 항목 | 결과 |
|---|---|
| 첫 번째 시도 성공 | 246건 중 75건 (30.5%) |
| 두 번째 시도 성공 | 169건 중 103건 (60.9%) |
| 다시 부르기까지 합친 최종 성공 | 246건 중 178건 (72.4%) |
| 세 측정소가 모두 실패한 회차 | 82회 중 14회 (17.1%) |

- **실패 종류:** 상대 쪽에서 연결을 끊음 51%, 접속 시간 초과 33%, 응답 시간 초과 16%. 셋 다 평균 10초쯤 걸려 실패했습니다.
- **대기 시간(10초)을 늘리지 않은 이유:** 성공한 호출의 98%가 3초 안에 끝나, 더 기다려도 나아질 근거가 없었습니다.
- **화면에 공개:** 줄이기 어려운 실패라서, 최근 24시간 수집 성공률을 배포 화면에 그대로 보여 줍니다.
- 서울 중간 다리(`api/airkorea.py`)를 쓰기 전, 해외에 있는 GitHub 실행기에서 직접 부른 결과입니다. 측정소나 에어코리아의 성능을 뜻하지 않습니다.

**서울 중간 다리를 쓴 뒤 (2026-12-26 22:07 ~ 12-27 08:37)**

| 항목 | 다리 전 (24시간) | 다리 후 (43회차) |
|---|---|---|
| 첫 번째 시도 성공 | 288건 중 76건 (26.4%) | 129건 중 123건 (95.3%) |
| 다시 부르기까지 합친 최종 성공 | 288건 중 188건 (65.3%) | 129건 중 129건 (100%) |
| 다시 부른 횟수 | 212건 | 6건 |

- 다리 전은 12-25 22:00부터 12-26 22:00까지입니다. 다리 후는 11시간쯤의 기록입니다.
- **다리를 쓴 뒤 24시간(12-27 22:50 기준)으로 보면 최종 성공은 288건 중 282건(98%)이고, 모두 실패한 회차는 96회 중 0회입니다.** 배포 화면의 수집 성공률에서 읽은 값입니다.
- 실제 결측·갱신 정지의 빈도는 기록이 더 쌓이면 적겠습니다.

### 3시간 뒤 예상 시험 결과

지난 기록으로 채점했습니다. 합격 기준은 결과를 보기 전에 정했습니다. "3시간 뒤에도 지금과 같다"고 볼 때보다 평균 오차가 **5% 이상 작고, 세 측정소 모두 나아야** 합격입니다.

| 시험 | 재료 | 결과 |
|---|---|---|
| 1차 | 측정소 3곳의 3개월 기록 | 불합격 (오차가 2.3% 커짐) |
| 2차 | 1차 + 날씨와 대기 모델 | 불합격 (1.2% 작아졌지만 기준에 못 미침) |
| 3차 | 1년 치 기록 + **서울 전체 측정소** + 날씨와 대기 모델, 머신러닝 | 합격 (18.9% 작아짐) |

3차에서 가장 도움이 된 재료는 서울 전체 측정소였습니다. 그래서 화면에는 날씨와 머신러닝 없이 **측정소 기록과 서울 평균만 쓰는 간단한 계산식**을 넣었습니다. 수집에 새 라이브러리가 필요 없고, 이것만으로도 합격하기 때문입니다.

| 화면에 넣은 계산식의 채점 | 지금과 같다 | 계산식 | 차이 |
|---|---|---|---|
| 2024년 | 4.35 | 3.93 | 9.7% 작음 |
| 2026년 1~11월 | 4.56 | 4.07 | 10.7% 작음 |

- 단위는 ㎍/㎥이고, 달마다 직전 1년 치 기록으로 식을 다시 만들어 채점했습니다. 위 표는 기본 3곳의 기록으로 만든 식의 결과입니다.
- 실제 서비스에서 얼마나 맞았는지는 아직 재지 않았습니다.

**다른 구로 넓히기 (2026-12-27):** 다른 22개 구에도 맞는지 2026년 1~11월 기록으로 채점하고, 화면의 식을 25개 구의 기록(2025-12~2026-11)으로 다시 만들었습니다.

| 식 | 기본 3곳 | 다른 22곳 | 5% 기준에 못 미친 구 |
|---|---|---|---|
| 기본 3곳의 기록으로 만든 식 | 10.8% 작음 | 9.4% 작음 | 서대문구, 강북구, 금천구, 구로구 |
| **25개 구의 기록으로 만든 식 (화면에 넣음)** | 10.8% 작음 | 10.1% 작음 | 금천구(4.6%), 구로구(2.9%) |

- 구로구와 금천구는 그 구의 기록만으로 식을 따로 만들어도 기준에 못 미쳐(2.8%, 4.1%), 칸을 노란색으로 칠하고 이유를 적습니다.
- **값이 비었을 때:** 앞뒤 값이나 서울 평균의 변화로 채워 계산합니다. 같은 기록에 빈 값을 일부러 만들어 채점하니(구로구·금천구 제외) 평균 오차가 빈 값이 없을 때 4.13, 중간 1~2시간이 빌 때 4.13~4.14, 최근 1~6시간이 빌 때 4.19~4.42였습니다.
- **측정소의 값이 오래 비었을 때:** 서울 평균으로 계산하고, 칸을 하늘색으로 칠해 이유를 적습니다. 25개 구의 평균 오차는 4.42로, 자기 값이 지금과 같다고 볼 때(4.65)보다 작았습니다.
- 다른 구의 시각별 값은 서울 전체 조회에서 받아 `records`에 쌓습니다. 지난 하루 기록이 하나도 없는 구만 측정소별 조회를 한 번 불러 채웁니다(처음 한 번, 모두 22건).

## 6. 데이터 출처

- **출처: 한국환경공단 에어코리아**, 공공데이터포털 "한국환경공단_에어코리아_대기오염정보" 중 세 가지 조회
  - 측정소별 실시간 측정정보 (`getMsrstnAcctoRltmMesureDnsty`): 동물 카드, 그래프, 단톡방
  - 시도별 실시간 측정정보 (`getCtprvnRltmMesureDnsty`): 다른 22개 구의 값, 공기 순위, 3시간 뒤 예상에 쓰는 서울 평균
  - 대기질 예보통보 (`getMinuDustFrcstDspth`): 내일 서울 초미세먼지 예보. 글을 고치지 않고 그대로 보여 줍니다.
- 다음 개선 시험에는 에어코리아의 최종확정 측정자료(전국, 2025·2026년은 확정 전이라 바뀔 수 있음)도 썼습니다.
- 이용 조건은 공공저작물 제3유형(출처표시, 변경금지)입니다.
  - 측정값은 바꾸지 않고 그대로 표시합니다.
  - 하루 평균 같은 통계에는 "직접 계산한 값"이라고 표시합니다.
  - 원본 API 데이터와 DB 파일은 저장소에 올리지 않습니다.
- 3시간 뒤 예상 식을 만들고 시험할 때는 서울 열린데이터광장의 시간별 대기오염 측정 기록(OA-23044, 최종 확정 자료 아님)을 썼고, 2차와 3차 시험에는 Open-Meteo의 날씨와 대기 모델 자료도 썼습니다. 이 자료들은 저장소에 올리지 않습니다.
- 건강에 관한 판단은 공식 안내(에어코리아 등)를 확인하세요. 이 서비스의 동물 표정은 참고용입니다.

## 7. 한계

- **판정 기준은 실제 데이터로 아직 검증하지 않았습니다.** 개발과 시험은 가짜 데이터로 했고, 실제 수집 기록은 2026-12-23부터 닷새째입니다(12-27 기준). 실제 API에서 판정 기준(150분, 50%, 3σ)이 맞는지는 기록을 쌓아 확인하고 조정해야 합니다.
- **새 값 공개 시각은 추정입니다.** 매시 15분쯤 새 값이 올라온다고 가정했고, 공식 기준이 아닙니다.
- **응답 시간은 부른 곳 기준입니다.** 서울 중간 다리를 쓰기 전에는 해외 실행기에서, 그 뒤에는 서울 서버에서 잰 시간입니다. 네트워크 상태가 섞여 있으므로, 느림보상은 측정소나 기관의 성능을 뜻하지 않습니다.
- **접속이 실패할 때가 있습니다.** GitHub Actions에서 에어코리아를 직접 부를 때 실패가 잦아(최종 성공 72.4%, 5절) 서울 중간 다리를 거치게 했고, 그 뒤 24시간의 최종 성공률은 98%입니다. 접속에 실패하면 3초 뒤 1번 더 부르고, 그래도 실패하면 그 회차는 비어 있습니다. 국내에서 같은 시간에 부른 비교 기록이 없어 원인이 해외 접속이라고 확정할 수는 없습니다. 실패가 이어지면 갱신 정지로 보이며, 실제 갱신 정지와 따로 구분하는 기능은 아직 없습니다. 빠진 측정값은 하루 안에 다시 성공하면 채워집니다.
- **수집이 하루 넘게 멈추면 그사이의 상은 올라가지 않습니다.** 상은 날짜가 바뀐 뒤 첫 수집 때 바로 전날 것만 줍니다. 엑셀 보고서는 언제든 만들 수 있습니다.
- **응답 지연 표현이 기획과 다릅니다.** 기획서의 "입력 중..." 애니메이션 대신 느릿느릿 움직이는 그림과 대사로 표현했습니다.
- **발표용 데이터는 만든 데이터입니다.** 측정값과 고장을 직접 만들었고, 화면에 "발표용 데이터입니다"라고 표시합니다. 발표용 시각은 실제 시각과 다를 수 있습니다.
- **변경금지 조건 해석:** 값을 캐릭터와 대사로 표현하는 것이 "변경"에 해당하는지 문의했고, 아직 답을 기다리는 중입니다.
- **3시간 뒤 예상은 참고용입니다.** 평균 4㎍/㎥쯤 틀리고, 공기가 갑자기 나빠지는 순간은 대부분 맞히지 못해서 경고에는 쓰지 않습니다. 서울 전체 값을 2시간 넘게 받지 못하면 "예상 쉬는 중"으로 보입니다.
- **내일 예보는 서울 전체의 등급입니다.** 측정소마다 다를 수 있습니다.
- 자세히 살피는 곳은 측정소 3곳(서울 종로구·강남구·영등포구)뿐입니다. 측정소별 조회의 하루 한도 때문입니다. 서울의 다른 22개 구는 한 시간에 한 번 받은 값으로 표정, 그래프, 대화, 3시간 뒤 예상을 만들며, 응답 지연은 알 수 없습니다.

## 8. 다음에 할 일

- **3시간 뒤 예상에 주변 지역 더하기:** 지난 기록으로 시험해 보니, 지금 식에 인천·경기·충남의 값을 더하면 평균 오차가 2024년 6.6%, 2025년 5.9%, 2026년 1~6월 8.1% 더 작아졌습니다. 구로구와 금천구도 기준(5% 이상)을 넘었습니다. 이 지역의 값을 새로 받아야 하고, 값이 늦거나 빌 때의 시험이 남아 아직 넣지 않았습니다.
- **판정 기준 확인하기:** 실제 기록이 더 쌓이면 갱신 정지·결측·응답 지연의 기준이 맞는지 확인하고 조정합니다.

## 개발용 플러그인 zoo-air-talk-kit

- 이 저장소에는 개발과 운영에 쓰는 나만의 Claude Code 플러그인 `zoo-air-talk-kit`이 [`plugin/`](plugin/README.md) 폴더에 들어 있습니다.
- 입구 스킬 `zoo-mode`가 요청을 버그·기능·데이터 확인으로 나누고 순서(계획 → 맡기기 → 확인)를 정합니다.
- 담당 에이전트 세 명(`collector-dev`, `checks-dev`, `ui-dev`)이 맡은 모듈만 고치고 `pytest` 결과를 증거로 보고합니다.
- `station-check`는 측정소 3곳 상태를, `incident-report`는 하루 장애를 확인합니다.
- 훅 두 개가 커밋 전에 비밀 정보(`.env`, `*.db`, 인증키)와 `pytest` 실패를 막습니다.

설치는 Claude Code에서 아래 두 명령으로 합니다. 자세한 내용은 [`plugin/README.md`](plugin/README.md)에 있습니다.

```
/plugin marketplace add SilverStarGo/zoo-air-talk
```

```
/plugin install zoo-air-talk-kit@zoo-air-talk
```

## 만든 방법

- AI를 서비스 기능으로 넣지 않고, 개발 과정에 활용했습니다.
- 메인 세션 하나가 작업 지시, 계획, 결과 합치기, 통합 테스트를 맡았습니다.
- 서브에이전트 세 개가 수집·저장, 점검 규칙, 상태·대사·화면·통계를 나눠 만들었습니다.
- 모듈 사이의 약속은 [`docs/약속.md`](docs/약속.md)에, 작업 목록은 [`BACKLOG.md`](BACKLOG.md)에 있습니다.
- 기획서는 [`docs/기획서_최종_숨동네.md`](docs/기획서_최종_숨동네.md)입니다.
