# Agents.md

이 문서는 **넷플릭스 한국 순위 크롤링 및 Slack 선호도 기반 추천 파이썬 봇** 프로젝트에서 AI 코딩 에이전트가 일관된 아키텍처와 규칙을 따라 개발할 수 있도록 안내하는 지침서입니다.

---

## 1. 프로젝트 개요

- **목표**: FlixPatrol에서 매일 넷플릭스 대한민국 Top 10 순위를 크롤링하고 DuckDB에 저장한 뒤, Slack으로 일일 순위 및 개인화 추천 목록을 전송하며 Slack 내 사용자 선호도 피드백을 수집·반영하는 파이썬 봇을 개발합니다.
- **크롤링 대상 URL 패턴**:
  - `https://flixpatrol.com/top10/netflix/south-korea/{YYYY-MM-DD}/`
  - 예시: `https://flixpatrol.com/top10/netflix/south-korea/2026-11-18/`
  - 마지막 경로(`{YYYY-MM-DD}`)는 실행 시점의 기준 일자(기본값: `Asia/Seoul` 기준 전일 또는 지정 날짜)에 따라 동적으로 생성합니다.

---

## 2. 단계별 개발 로드맵

기능을 한 번에 과도하게 구현하지 말고, 아래 단계에 맞춰 점진적이고 확장 가능하게 개발합니다.

1. **Phase 1 — 크롤러 & DuckDB 저장소**
   - FlixPatrol 일자별 URL 생성, HTML 요청/파싱(Top 10 영화·TV 쇼 등 카테고리별 순위 및 작품 정보 추출).
   - DuckDB 스키마 초기화 및 멱등성(Idempotency)이 보장되는 저장(Upsert) 로직 구현.
   - CLI로 특정 날짜(`--date YYYY-MM-DD`)를 지정해 수동 크롤링 가능하도록 구성.
2. **Phase 2 — Slack 일일 알림 및 스케줄링**
   - Slack Block Kit으로 당일 Top 10 순위 메시지 구성 및 지정 채널 전송.
   - 하루 1회 정기 실행 구성(Cron / Windows Task Scheduler / GitHub Actions / APScheduler 중 선택 가능하도록 진입점 분리).
3. **Phase 3 — Slack 인터랙션 기반 선호도 수집**
   - Slack 메시지에 작품별 선호도 표시 버튼(예: 👍 좋아요, 👎 별로예요, 👀 이미 봄 / 관심) 추가.
   - `slack-bolt`(Socket Mode 우선 권장) 이벤트 핸들러로 사용자 클릭 이벤트를 수신하여 DuckDB에 저장.
4. **Phase 4 — 선호도 기반 추천 엔진 연동**
   - DuckDB에 축적된 선호도 이력과 작품 메타데이터(장르, 카테고리, 반복 진입/순위 추이 등)를 활용해 추천 점수 계산.
   - 일일 Slack 리포트 전송 시 **오늘의 Top 10 목록 + 개인화 추천 목록**을 함께 발송.

---

## 3. 권장 기술 스택

| 영역 | 권장 라이브러리 / 도구 | 비고 |
| --- | --- | --- |
| 언어 / 실행환경 | Python 3.11+, `venv` | 타입 힌트 필수, `.venv` 가상환경 내 실행 필수, `pyproject.toml` 기반 관리 |
| 크롤링 | `httpx`, `beautifulsoup4`, `lxml` | 타임아웃·재시도·User-Agent 헤더 설정 |
| 데이터베이스 | `duckdb` | 로컬 파일(`data/netflix_bot.duckdb`), 테스트 시 `:memory:` 사용 |
| Slack 연동 | `slack-bolt`, `slack-sdk` | Block Kit UI + Socket Mode 인터랙션 처리 |
| 설정 관리 | `pydantic-settings`, `python-dotenv` | `.env` 로드, `.env.example` 최신화 유지 |
| 로깅 | `logging` (표준 라이브러리) | 중앙 로깅 설정(`logging_config.py`), 주요 로직 및 에러 로깅 필수 |
| 테스트 / 린트 | `pytest`, `ruff` | `.venv` 가상환경 내에서 단위 테스트 및 코드 포맷팅/정적 검사 실행 |

---

## 4. 권장 디렉토리 구조

```text
python_bot/
├── Agents.md
├── pyproject.toml
├── .env.example
├── .gitignore
├── .venv/                        # Python venv 가상환경 (Git 추적 제외)
├── data/                         # DuckDB 파일 저장 (Git 추적 제외)
├── logs/                         # 실행 로그 저장 (선택, Git 추적 제외)
├── src/
│   └── netflix_bot/
│       ├── __init__.py
│       ├── config.py             # 환경변수, 타임존(Asia/Seoul), URL 템플릿
│       ├── logging_config.py     # 중앙 로깅 초기화 및 포맷/핸들러 설정
│       ├── main.py               # CLI 진입점 (crawl / notify / bot)
│       ├── crawler/
│       │   ├── __init__.py
│       │   ├── flixpatrol.py     # 날짜별 URL 생성, HTTP 요청, HTML 파싱
│       │   └── models.py         # 크롤링 결과 데이터 모델 (dataclass/Pydantic)
│       ├── db/
│       │   ├── __init__.py
│       │   ├── connection.py     # DuckDB 연결 및 테이블 초기화
│       │   └── repository.py     # 순위·작품·선호도 CRUD 및 조회 쿼리
│       ├── slack/
│       │   ├── __init__.py
│       │   ├── blocks.py         # Block Kit 메시지 및 선호도 버튼 빌더
│       │   ├── notifier.py       # 일일 순위/추천 발송
│       │   └── handlers.py       # 버튼 클릭 등 선호도 인터랙션 핸들러
│       └── recommender/
│           ├── __init__.py
│           └── engine.py         # DuckDB 선호도 기반 추천 로직
└── tests/
    ├── fixtures/                 # FlixPatrol HTML 샘플 스냅샷
    ├── test_crawler.py
    ├── test_repository.py
    ├── test_slack_blocks.py
    └── test_recommender.py
```

---

## 5. DuckDB 데이터 모델 가이드

데이터베이스 스키마는 추후 추천 로직 확장을 고려해 아래 3개 테이블을 기본으로 설계합니다.

1. **`contents`** (작품 마스터)
   - `content_id` (VARCHAR, PK): FlixPatrol 작품 slug 또는 정규화된 고유 키
   - `title` (VARCHAR, NOT NULL): 작품명
   - `category` (VARCHAR, NOT NULL): `movies` / `tv_shows` 등
   - `flixpatrol_url` (VARCHAR): 작품 상세 페이지 URL
   - `genres` (VARCHAR): 장르 정보 (쉼표 구분 또는 JSON/LIST, 추천 확장용)
   - `created_at`, `updated_at` (TIMESTAMP)

2. **`daily_rankings`** (일별 순위 스냅샷)
   - `rank_date` (DATE, NOT NULL): 기준 날짜 (`YYYY-MM-DD`)
   - `category` (VARCHAR, NOT NULL): 순위 카테고리 (`overall`, `movies`, `tv_shows` 등)
   - `rank` (INTEGER, NOT NULL): 1~10 순위
   - `content_id` (VARCHAR, NOT NULL): `contents.content_id` 참조
   - `title` (VARCHAR, NOT NULL): 수집 시점 작품명
   - `points` (INTEGER, NULLABLE): FlixPatrol 점수(있는 경우)
   - `crawled_at` (TIMESTAMP, NOT NULL): 수집 시각
   - **제약 조건**: `(rank_date, category, rank)` 기준 고유 키(PK 또는 UNIQUE)를 두어 같은 날짜를 재실행해도 중복 데이터가 생기지 않도록 Upsert 처리합니다.

3. **`user_preferences`** (Slack 사용자 선호도)
   - `user_id` (VARCHAR, NOT NULL): Slack 사용자 ID
   - `content_id` (VARCHAR, NOT NULL): `contents.content_id` 참조
   - `preference` (VARCHAR, NOT NULL): `like`, `dislike`, `watched`, `interested` 등
   - `score` (DOUBLE, NOT NULL): 추천 계산용 수치 가중치 (예: like `+1.0`, interested `+0.5`, dislike `-1.0`, watched `0.0`)
   - `source_date` (DATE): 선호도를 입력한 리포트 기준일
   - `updated_at` (TIMESTAMP, NOT NULL)
   - **제약 조건**: `(user_id, content_id)` 기준 Upsert하여 사용자가 선호도를 변경하면 최신 상태로 갱신합니다.

---

## 6. 크롤링 구현 지침

- **URL 날짜 처리**:
  - 기본 템플릿: `https://flixpatrol.com/top10/netflix/south-korea/{target_date:%Y-%m-%d}/`
  - 기준 타임존은 `Asia/Seoul` (KST)을 사용합니다.
  - FlixPatrol의 일간 차트는 보통 전일 집계 데이터로 게시되므로, 기본 수집 날짜를 `어제(KST)`로 설정하되 설정값/CLI 옵션(`--date`)으로 당일 또는 과거 임의 날짜를 지정할 수 있게 합니다.
- **안정성 및 예의(Politeness)**:
  - 명시적인 `User-Agent` 헤더와 요청 타임아웃(예: 10~15초), 지수 백오프 재시도를 적용합니다.
  - HTTP 404/403/429 또는 HTML 구조 변경으로 파싱 결과가 비어 있을 경우 조용히 실패하지 말고 명확한 예외와 구조화된 로그를 남깁니다.
  - 불필요한 반복 요청을 피하고, 동일 날짜 데이터 재수집 시 캐싱 또는 멱등 Upsert를 보장합니다.

---

## 7. Slack 연동 및 추천 지침

- **환경 변수 (`.env`)**:
  - `SLACK_BOT_TOKEN` (`xoxb-...`)
  - `SLACK_APP_TOKEN` (`xapp-...`, Socket Mode 사용 시)
  - `SLACK_SIGNING_SECRET`
  - `SLACK_CHANNEL_ID`
  - `DUCKDB_PATH` (기본값: `data/netflix_bot.duckdb`)
  - `TIMEZONE` (기본값: `Asia/Seoul`)
  - `LOG_LEVEL` (기본값: `INFO`)
- **인터랙션 설계**:
  - Slack Block Kit 버튼의 `action_id`와 `value`에 `content_id`, `preference`, `rank_date` 정보를 JSON 등 명확한 형식으로 담아 핸들러가 즉시 DuckDB에 반영할 수 있도록 합니다.
  - 선호도 클릭 시 사용자에게 저장 완료 피드백(ephemeral 메시지 또는 버튼 상태 업데이트)을 제공합니다.
- **추천 설계**:
  - 초기 버전(Cold Start 대응): 이미 `dislike` 또는 `watched` 표시한 작품은 제외하고, `like`/`interested`한 작품과 동일한 카테고리·장르·상위권 유지 일수 등을 가중합하여 추천 목록을 생성합니다.
  - 추천 사유(예: "선호하신 장르/카테고리 일치", "최근 3일 연속 상위권")를 Slack 메시지에 간단히 함께 표시합니다.

---

## 8. 가상환경(`venv`) 및 로깅 지침

### 8.1 Python 가상환경(`venv`) 실행 원칙
- 프로젝트의 모든 Python 실행, 의존성 설치, CLI 실행, 테스트 및 린트는 반드시 프로젝트 루트의 `.venv` 가상환경 내에서 수행합니다. 전역 Python 환경에 직접 패키지를 설치하지 않습니다.
- 가상환경 생성 및 활성화/실행 방법:
  - 생성: `python -m venv .venv`
  - Windows (PowerShell): `.venv\Scripts\Activate.ps1` 활성화 후 실행, 또는 비활성화 상태에서는 `.venv\Scripts\python.exe`를 직접 호출합니다.
  - macOS / Linux: `source .venv/bin/activate` 활성화 후 실행, 또는 `.venv/bin/python`을 직접 호출합니다.
  - 패키지 설치: `.venv\Scripts\python.exe -m pip install -e ".[dev]"` (Unix: `.venv/bin/python -m pip install -e ".[dev]"`)
  - 테스트 / 린트 실행: `.venv\Scripts\python.exe -m pytest`, `.venv\Scripts\python.exe -m ruff check .`
- `.venv/` 디렉토리는 반드시 `.gitignore`에 포함하여 Git에 커밋되지 않도록 합니다.

### 8.2 로깅(Logging) 필수 지침
- 운영 및 디버깅용 출력에는 `print()` 대신 Python 표준 `logging` 모듈을 사용하며, 각 모듈은 `logger = logging.getLogger(__name__)` 형태로 로거를 선언합니다.
- 중앙 로깅 설정(`src/netflix_bot/logging_config.py`)을 통해 타임스탬프, 로그 레벨, 모듈명, 메시지가 포함된 일관된 포맷을 적용하고 `LOG_LEVEL` 환경변수(기본값: `INFO`)로 레벨을 제어합니다.
- **주요 로직 로깅 (`INFO` / `DEBUG`)**:
  - 크롤링 시작·종료, 요청 대상 URL 및 기준 날짜(`rank_date`), 카테고리별 파싱 건수
  - DuckDB 연결·스키마 초기화, Upsert/저장된 레코드 건수
  - Slack 일일 알림 발송 시작·성공(채널, 기준 날짜), 사용자 선호도 인터랙션 수신 및 DB 반영 결과
  - 추천 엔진 실행 및 생성된 추천 작품 수·주요 필터링 결과
- **경고 및 에러 로깅 (`WARNING` / `ERROR`)**:
  - 재시도 발생, 선택 필드 누락, 예상과 다른 HTML 일부 구조 등 복구 가능한 이상 상황은 `logger.warning(...)`으로 기록합니다.
  - HTTP 요청 실패(4xx/5xx/타임아웃), HTML 파싱 실패 또는 결과 0건, DuckDB 쿼리/트랜잭션 오류, Slack API 호출 실패 등 모든 예외 및 에러 지점에는 반드시 `logger.error(...)` 또는 스택 트레이스가 포함되는 `logger.exception(...)`으로 로깅한 뒤 예외를 적절히 전파·처리합니다.
  - 예외를 조용히 삼키는(`except Exception: pass`) 코드는 금지합니다.
- **민감정보 보호**: Slack 토큰(`SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`), `SLACK_SIGNING_SECRET` 등 비밀정보는 어떤 로그 레벨에서도 절대 출력하지 않습니다.

---

## 9. 에이전트 작업 규칙

1. **가상환경(`venv`) 준수**:
   - Python 스크립트 실행, 패키지 설치, 테스트(`pytest`), 린트(`ruff`) 등 모든 Python 관련 작업은 반드시 `.venv` 가상환경을 사용합니다.
2. **로깅 의무화**:
   - 새로 작성하거나 수정하는 모든 주요 비즈니스 로직과 예외/에러 처리 경로에는 반드시 적절한 레벨(`INFO`/`WARNING`/`ERROR`/`exception`)의 로깅을 포함합니다.
3. **언어 규칙**:
   - 코드, 변수명, 함수명, 모듈명은 영어로 작성합니다.
   - 사용자 대면 Slack 메시지, 문서, 필요한 설명 주석은 한국어로 작성합니다.
4. **보안 및 비밀정보 관리**:
   - Slack 토큰 등 민감 정보는 절대 코드에 하드코딩하거나 로그에 남기지 않으며, `.venv/`, `.env`, `data/*.duckdb`, `logs/`는 반드시 `.gitignore`에 포함합니다.
5. **테스트 원칙**:
   - 단위 테스트에서는 실제 FlixPatrol 사이트나 Slack API로 네트워크 요청을 보내지 않습니다.
   - 크롤러 테스트는 `tests/fixtures/`의 저장된 HTML 스냅샷을 사용하고, DB 테스트는 DuckDB `:memory:` 모드를 사용합니다.
6. **검증 체크리스트**:
   - 코드 변경 후 `.venv` 가상환경 내에서 `pytest`와 `ruff check .`을 실행해 테스트 및 린트 통과 여부를 확인합니다.
   - 새 환경변수를 추가하면 `.env.example`과 `config.py`를 함께 업데이트합니다.
7. **변경 범위 준수**:
   - 요청된 Phase의 기능을 깔끔하게 완성하는 데 집중하고, 다음 Phase를 위한 인터페이스(예: `contents`, `user_preferences` 테이블 및 모듈 경계)만 가볍게 열어둡니다.
