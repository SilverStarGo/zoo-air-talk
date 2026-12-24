# BACKLOG

할 일 목록입니다. 한 줄이 작업 하나이고, 위에서부터 처리하고, 끝나면 `[x]`로 바꿉니다.
기준 문서: `docs/기획서_v4_측정소단톡방.md` (커밋 3905c87). 표기 "기획서 3-3"은 그 문서의 절 번호입니다.
담당: 메인(Opus) / S1·S2·S3 = 서브에이전트 1~3(Sonnet), 기획서 5-5 구성 표 기준.
모든 작업은 실제 API 대신 `samples/`의 가짜 데이터로 개발하고 시험합니다.

## 0. 준비 (메인)
- [x] 모듈 사이의 약속 문서와 공통 가짜 데이터 만들기 (출처: 기획서 5-5 진행 순서 3·4, 완료 조건: `docs/약속.md` 작성, `samples/`의 가짜 응답 3곳 분량, `tests/test_samples.py` 통과)

## 1. config (메인)
- [x] 설정 파일 읽기: 측정소·주기·기준값, 인증키는 환경변수에서만 읽기 (출처: 기획서 5-2·5-3, 완료 조건: `tests/test_config.py` 통과)

## 2. collector, store (S1)
- [x] 수집기: 측정소별 실시간 측정정보 호출, 응답 시간·상태 코드·오류 기록, 숫자 글자→숫자, "24:00" 변환 (출처: 기획서 3-2·3-5, 완료 조건: `tests/test_collector.py` 통과)
- [x] 저장소: 5개 테이블 만들기, 같은 측정소·같은 측정 시각은 한 번만 저장하고 나중에 채워진 값으로 바꾸기 (출처: 기획서 3-5·5-4, 완료 조건: `tests/test_store.py` 통과, 중복 저장 시험 포함)

## 3. checks (S2, 규칙마다 파일 하나)
- [x] 갱신 정지: 측정 시각이 정상 갱신 주기보다 오래 안 바뀜, 호출 연속 실패 포함 (출처: 기획서 3-1·3-3, 완료 조건: `tests/test_stale.py` 통과)
- [x] 결측: 필수 필드 빈 비율이 기준 초과, 결과 0건 포함 (출처: 기획서 3-3, 완료 조건: `tests/test_missing.py` 통과)
- [x] 응답 지연: 최근 평균·표준편차 대비 크게 벗어남 (출처: 기획서 3-3, 완료 조건: `tests/test_latency.py` 통과)

## 4. state, dialogue (S3)
- [x] 상태 결정: 우선순위(갱신 정지 → 결측 → 공기 나쁨 → 응답 지연 → 공기 좋음·보통), khaiGrade 1·2/3·4 구분, 세 곳 모두 잠듦 알림 (출처: 기획서 3-1, 완료 조건: `tests/test_state.py` 통과, 우선순위 시험·모두 잠든 경우 시험 포함)
- [x] 대사와 상태 메시지: `dialogue.yaml`에서 상태·성격별 대사 고르기 (출처: 기획서 3-1·5-3, 완료 조건: `tests/test_dialogue.py` 통과)
- [x] 변화 대사: 3시간 전보다 pm25가 기준(처음 5)보다 크게 바뀌면 대사, 같은 방향은 3시간에 한 번, 갱신 정지·결측이면 안 올림 (출처: 기획서 3-1, 완료 조건: `tests/test_change_dialogue.py` 통과)

## 5. main (메인)
- [x] 한 바퀴 실행: 수집 → 점검 → 상태 결정 → 대사 저장, 10분 반복, 날짜가 바뀌면 시상 (출처: 기획서 3-2·5-2, 완료 조건: `tests/test_main.py` 통과)

## 6. app (S3)
- [x] 화면: 위쪽 동물 3마리(측정값·측정 시각·출처 표시), 아래쪽 단톡방, DB만 읽기 (출처: 기획서 3-1·3-4·5-3, 완료 조건: `tests/test_app.py` 통과)
- [x] 읽음 표시: 잠든 뒤의 메시지만 안 읽음, 깨어나면 모두 읽음 (출처: 기획서 3-1, 완료 조건: `tests/test_read_count.py` 통과)

## 7. demo (메인)
- [x] 고장 버튼 3개(지연·값 삭제·측정 시각 고정)와 하루 치 빠르게 재생, 발표용 DB 따로 쓰기 (출처: 기획서 3-4·5-3·7-1, 완료 조건: `tests/test_demo.py` 통과, 고장 시험 포함)

## 8. summary (S2)
- [x] 하루 통계와 단톡방 상 3종, 동점은 함께, 해당 없음은 안 줌 (출처: 기획서 3-1·5-3, 완료 조건: `tests/test_summary.py` 통과, 시상 시험 포함)

## 9. report (S2)
- [x] 엑셀 보고서: 측정소별 정상 비율·평균 응답 시간·이상 건수, summary와 같은 숫자, 출처 표기 (출처: 기획서 4 시나리오 C·7-1, 완료 조건: `tests/test_report.py` 통과)

## 10. README (메인)
- [x] README: 문제 정의, 실행 방법, 실행 화면, 상태별 표현, 테스트 결과, 데이터 출처, 한계 (출처: 기획서 6-3, 완료 조건: 항목 7개 모두 포함, 전체 `pytest` 통과)

## 11. 바탕화면 위젯 (메인, ui-dev 범위)
- [x] 위젯: 측정소 3곳 한 줄씩(동물·모습·측정 시각·PM2.5), 항상 위·끌어 옮기기·닫기, DB 읽기 전용 1분마다, DB 없음·잠김 안내, app.animal_cards() 재사용, tkinter만 (출처: 사용자 요청 2026-12-22, 완료 조건: `tests/test_widget.py` 통과, 전체 `pytest` 통과)
- [x] 위젯 동물 그림: 몸통 전체 픽셀 그림(16×18) + 상태별 움직임, 그림 데이터는 `src/sprites.py`에 따로 (출처: 사용자 요청 2026-12-22, 픽셀 그림 방식으로 결정, 완료 조건: `tests/test_sprites.py`, `tests/test_widget.py` 통과)
- [x] Streamlit 화면도 같은 스프라이트로 그리기: 카드 3장은 움직이는 그림, 단톡방은 작은 그림 1장, `src/pixel_web.py` (출처: 사용자 요청 2026-12-22, 완료 조건: `tests/test_pixel_web.py` 통과, 화면은 PC에서 확인)
- [x] GitHub Actions API 접속 시험 워크플로(수동 실행만, 호출 3건) + 키 가리기 보강(모든 모양, 로그 traceback) (출처: 사용자 요청 2026-12-22, 구조 전환 검토의 첫 시험, 완료 조건: `tests/test_actions_api_check.py` 통과, 실제 실행은 머지 뒤 사용자가)
- [x] 수집을 GitHub Actions + Supabase(PostgreSQL)로 옮길 준비: 저장소 두 DB 지원·RLS, 시상·변화 대사 기록을 DB에, calls.runner, collect.yml(수동만), tests.yml (출처: 사용자 요청 2026-12-23, 완료 조건: SQLite·PostgreSQL 시험 통과, 실제 Supabase 연결과 schedule 켜기는 사용자가)
- [x] 바탕화면 위젯이 배포 화면의 `/api/state` 읽기, `--local`이면 예전처럼 내 PC의 DB (출처: 2026-12-23 작업 중 발견, 완료 조건: `tests/test_widget.py` 통과)
- [ ] incident-report도 Supabase에서 읽기 (출처: 2026-12-23 작업 중 발견, 지금은 로컬 SQLite만 읽음)
- [x] 수집 간격 15분(하루 288건) + 타임아웃·연결 오류만 1번 더 부르기(시도마다 calls에 attempt) (출처: 사용자 요청 2026-12-23, collect.yml 첫 실행에서 ReadTimeout·RemoteDisconnected, 완료 조건: `tests/test_retry.py`, `tests/test_interval_15.py` 통과)
