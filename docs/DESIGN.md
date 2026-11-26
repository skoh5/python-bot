# 넷플릭스 대한민국 Top 10 수집 및 Slack 추천 봇 설계 문서

> 본 문서는 [Agents.md](../Agents.md)의 가이드라인을 바탕으로 시스템 아키텍처, 데이터 모델, 모듈 인터페이스, 예외/로깅 정책, 단계별 구현 계획을 정의합니다. Phase 1은 **Netflix 공식 Tudum Top 10 공개 TSV** 기반으로 구현 및 검증을 완료했습니다.

---

## 1. 시스템 개요 및 아키텍처

Netflix 공식 Tudum Top 10 공개 데이터(`all-weeks-countries.tsv`)에서 대한민국(`KR`) 영화·TV 쇼 Top 10 순위를 스트리밍 수집해 DuckDB에 멱등하게 저장하고, Slack 채널에 정기 순위 및 개인화 추천 리포트를 발송하며, 사용자의 선호도 피드백을 다시 DuckDB에 축적하는 순환 구조입니다.

```mermaid
flowchart LR
    TD["Netflix Tudum Official\n(all-weeks-countries.tsv)"] -->|"HTTP Stream (httpx)"| CR["Tudum Collector\n(tudum.py)"]
    CR -->|"RankingEntry[]"| REPO["DuckDB Repository\n(repository.py)"]
    REPO <-->|"SQL / Upsert"| DB[("DuckDB\ndata/netflix_bot.duckdb")]
    REPO -->|"순위/선호도 조회"| REC["Recommender Engine\n(engine.py)"]
    REPO -->|"주차별 순위"| NOTI["Slack Notifier\n(notifier.py + blocks.py)"]
    REC -->|"추천 목록 + 사유"| NOTI
    NOTI -->|"Block Kit 메시지"| SLACK["Slack Workspace"]
    SLACK -->|"선호도 인터랙션\n(Socket Mode)"| HAND["Slack Bolt Handler\n(handlers.py)"]
    HAND -->|"Preference Upsert"| REPO
```

### 실행 모드 (CLI 진입점)

단일 진입점 `python -m netflix_bot` (또는 설치된 콘솔 스크립트 `netflix-bot`) 아래 역할을 분리하여 수동 실행과 외부 스케줄러 연동을 단순화합니다.

| 서브커맨드 | 주요 옵션 | 역할 | 도입 Phase |
| --- | --- | --- | --- |
| `crawl` | `--date YYYY-MM-DD`, `--tsv-file PATH`, `--db-path PATH` | Netflix 공식 Tudum TSV에서 최신 주차(또는 `--date` 이하 최근 주차) 대한민국 Top 10 수집 및 DuckDB Upsert | Phase 1 (완료) |
| `show` | `--date YYYY-MM-DD`, `--db-path PATH` | DuckDB에 저장된 최신(또는 지정) 주차 대한민국 Top 10을 콘솔에 출력 | Phase 1 (완료) |
| `notify` | `--date YYYY-MM-DD`, `--dry-run` | 저장된 최신/지정 주차 Top 10(+ 추천 목록)을 Slack 채널로 발송 | Phase 2 (추천 연동: Phase 4) |
| `run-daily` | `--date YYYY-MM-DD` | `crawl` 실행 후 성공 시 `notify` 연속 실행 (스케줄러용) | Phase 2 |
| `bot` | - | Slack Bolt Socket Mode 상시 실행 (선호도 이벤트 수신) | Phase 3 |

---

## 2. 디렉토리 및 모듈 설계

```text
python_bot/
├── Agents.md
├── README.md
├── docs/
│   └── DESIGN.md                 # 본 설계 문서
├── pyproject.toml                # 패키지 메타데이터, 의존성, pytest/ruff 설정
├── .env.example                  # 환경변수 템플릿
├── .gitignore                    # .venv/, .env, data/*.duckdb, logs/ 등 제외
├── .venv/                        # Python 3.12 가상환경 (Git 제외)
├── data/                         # DuckDB 파일 저장소 (Git 제외)
├── logs/                         # 로컬 로그 파일 (선택, Git 제외)
├── src/
│   └── netflix_bot/
│       ├── __init__.py
│       ├── __main__.py           # `python -m netflix_bot` 진입점
│       ├── config.py             # Pydantic Settings 기반 설정 로드
│       ├── exceptions.py         # 도메인 커스텀 예외 계층
│       ├── logging_config.py     # 중앙 로깅 초기화 (포맷/레벨/핸들러)
│       ├── main.py               # argparse 기반 CLI 진입점 (crawl / show / ...)
│       ├── crawler/
│       │   ├── __init__.py
│       │   ├── models.py         # RankingEntry, UserPreference, SaveSummary
│       │   ├── tudum.py          # 기본 수집기: Netflix Tudum TSV 스트리밍 및 파서
│       │   └── flixpatrol.py     # 선택/레거시 HTML 스냅샷 파서
│       ├── db/
│       │   ├── __init__.py
│       │   ├── connection.py     # DuckDB 연결 팩토리 및 DDL 초기화
│       │   └── repository.py     # contents / daily_rankings / user_preferences CRUD
│       ├── slack/
│       │   ├── __init__.py
│       │   ├── blocks.py         # Block Kit 메시지/선호도 UI 빌더 (Phase 2~3)
│       │   ├── notifier.py       # 정기 리포트 발송 서비스 (Phase 2)
│       │   └── handlers.py       # Socket Mode 선호도 인터랙션 핸들러 (Phase 3)
│       └── recommender/
│           ├── __init__.py
│           └── engine.py         # 선호도·추이 기반 추천 점수 계산 (Phase 4)
└── tests/
    ├── fixtures/
    │   ├── tudum_countries_sample.tsv
    │   └── flixpatrol_south_korea_sample.html
    ├── test_tudum_crawler.py
    ├── test_crawler.py
    ├── test_repository.py
    ├── test_cli.py
    ├── test_slack_blocks.py      # Phase 2~3
    ├── test_slack_handlers.py    # Phase 3
    └── test_recommender.py       # Phase 4
```

### 모듈 의존성 원칙
- `crawler`, `db`, `recommender`, `slack`은 서로 순환 참조하지 않습니다.
- `crawler/models.py`의 순수 데이터 모델(`dataclass`)을 공통 계약으로 사용합니다.
- `main.py`가 설정 로드, 로깅 초기화, DuckDB 연결, 각 서비스 조립(Dependency Injection)을 담당합니다.

---

## 3. 데이터베이스 설계 (DuckDB)

Phase 1 시점에 추후 확장을 고려한 3개 테이블 스키마를 모두 초기화합니다. 테스트는 `:memory:` 모드로 실행합니다.

### 3.1 ERD

```mermaid
erDiagram
    contents ||--o{ daily_rankings : "ranked_in"
    contents ||--o{ user_preferences : "rated_by"

    contents {
        VARCHAR content_id PK
        VARCHAR title
        VARCHAR category
        VARCHAR flixpatrol_url
        VARCHAR genres
        TIMESTAMP created_at
        TIMESTAMP updated_at
    }

    daily_rankings {
        DATE rank_date PK
        VARCHAR category PK
        INTEGER rank PK
        VARCHAR content_id FK
        VARCHAR title
        INTEGER points
        INTEGER cumulative_weeks
        TIMESTAMP crawled_at
    }

    user_preferences {
        VARCHAR user_id PK
        VARCHAR content_id PK
        VARCHAR preference
        DOUBLE score
        DATE source_date
        TIMESTAMP updated_at
    }
```

### 3.2 테이블 DDL 및 설계 포인트

```sql
CREATE TABLE IF NOT EXISTS contents (
    content_id VARCHAR PRIMARY KEY,
    title VARCHAR NOT NULL,
    category VARCHAR NOT NULL,
    flixpatrol_url VARCHAR,
    genres VARCHAR,
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS daily_rankings (
    rank_date DATE NOT NULL,
    category VARCHAR NOT NULL,
    rank INTEGER NOT NULL,
    content_id VARCHAR NOT NULL,
    title VARCHAR NOT NULL,
    points INTEGER,
    cumulative_weeks INTEGER,
    crawled_at TIMESTAMP NOT NULL,
    PRIMARY KEY (rank_date, category, rank)
);

CREATE TABLE IF NOT EXISTS user_preferences (
    user_id VARCHAR NOT NULL,
    content_id VARCHAR NOT NULL,
    preference VARCHAR NOT NULL,
    score DOUBLE NOT NULL,
    source_date DATE,
    updated_at TIMESTAMP NOT NULL,
    PRIMARY KEY (user_id, content_id)
);
```

- **`rank_date` 의미**: Netflix Tudum 데이터는 주간 차트이므로 해당 주차의 종료일(`week`, 일요일 `YYYY-MM-DD`, 예: `2026-11-22`)을 `rank_date`로 저장합니다.
- **표시 작품명(`title`) 및 `content_id` 정규화 규칙**:
  1. TV 쇼는 `season_title`이 유효(`"N/A"` 제외)하면 시즌을 구분할 수 있도록 `season_title`을 사용(예: `The Devil's Plan: Season 3`), 영화는 `show_title` 사용(예: `Possible Love`).
  2. `content_id`는 `{category}:{slugify(title)}` 형식의 결정적(deterministic) 키를 생성합니다(예: `movies:possible-love`, `tv_shows:the-devil-s-plan-season-3`).
- **멱등성(Idempotency) 보장**:
  - `contents`: `INSERT ... ON CONFLICT (content_id) DO UPDATE SET title = excluded.title, category = excluded.category, flixpatrol_url = COALESCE(excluded.flixpatrol_url, contents.flixpatrol_url), genres = COALESCE(excluded.genres, contents.genres), updated_at = excluded.updated_at`
  - `daily_rankings`: `INSERT ... ON CONFLICT (rank_date, category, rank) DO UPDATE SET content_id = excluded.content_id, title = excluded.title, points = excluded.points, cumulative_weeks = excluded.cumulative_weeks, crawled_at = excluded.crawled_at`
  - `user_preferences`: `INSERT ... ON CONFLICT (user_id, content_id) DO UPDATE SET preference = excluded.preference, score = excluded.score, source_date = excluded.source_date, updated_at = excluded.updated_at`
  - 스냅샷 저장은 단일 트랜잭션(`BEGIN TRANSACTION ... COMMIT`, 오류 시 `ROLLBACK`)으로 처리합니다.
- **선호도 점수 매핑**:
  - `like`: `+1.0`
  - `interested`: `+0.5`
  - `watched`: `0.0` (추천 제외 대상)
  - `dislike`: `-1.0` (추천 제외 + 감점 요소)

### 3.3 Repository 주요 인터페이스

| 메서드 | 입력 | 반환 | 설명 |
| --- | --- | --- | --- |
| `save_daily_snapshot(entries)` | `Sequence[RankingEntry]` | `SaveSummary` | `contents` + `daily_rankings` 트랜잭션 Upsert |
| `get_latest_rank_date()` | - | `date \| None` | DuckDB에 저장된 가장 최근 기준 주차 조회 |
| `get_rankings_by_date(rank_date)` | `date` | `dict[str, list[RankingEntry]]` | 카테고리별 1~10위 조회 |
| `get_recent_rankings(end_date, days=14)` | `date, int` | `list[RankingEntry]` | 최근 기간 순위 추이 조회 (순위 변동/추천용) |
| `upsert_user_preference(pref)` | `UserPreference` | `None` | 사용자 선호도 저장/갱신 |
| `get_user_preferences(user_id=None)` | `str \| None` | `list[UserPreference]` | 특정 사용자 또는 전체 선호도 조회 |

---

## 4. 수집기 상세 설계 (Phase 1 — Netflix 공식 Tudum Top 10 적용)

> [!NOTE]
> 초기 검토 대상이었던 FlixPatrol 웹 페이지는 자동 HTTP 요청에 대해 Cloudflare 403 안티봇 챌린지를 반환하므로, 안정적인 무인 자동 수집을 위해 **Netflix 공식 Tudum Top 10 공개 TSV**로 기본 데이터 소스를 확정했습니다.

### 4.1 데이터 소스 및 주차 선택 정책
- 공식 URL: `https://www.netflix.com/tudum/top10/data/all-weeks-countries.tsv`
- 갱신 주기: 매주 화요일(직전 주 일요일 기준 데이터 게시)
- 국가 필터: `country_iso2 == "KR"` (`South Korea`)
- 카테고리 매핑: `Films` → `movies`, `TV` → `tv_shows`
- 기준 주차 선택:
  - `--date` 미지정 시: TSV 내 대한민국 최신 주차(`MAX(week)`) 자동 선택
  - `--date YYYY-MM-DD` 지정 시: 해당 날짜 이하의 가장 최근 주차(`week <= target_date`) 선택
- `cumulative_weeks_in_top_10` 값을 `daily_rankings.cumulative_weeks` 컬럼에 함께 저장하여 Phase 4 추천 점수/사유 생성에 활용합니다.

### 4.2 HTTP 스트리밍 및 안정성 정책
- `httpx.Client.stream("GET", ...)`로 대용량 TSV(약 33MB)를 라인 단위로 스트리밍 파싱하여 메모리 사용량을 최소화합니다.
- 타임아웃: `connect=10.0s`, `read=60.0s` (`HTTP_TIMEOUT_SECONDS`)
- 재시도 정책: `httpx.HTTPError`, HTTP `429`, `5xx`에 대해 최대 3회 지수 백오프 (`1s → 2s → 4s`) 적용 및 `WARNING` 로그 기록
- 비재시도 오류(`404` 등)나 필수 컬럼 누락·결과 0건 시 `CrawlFetchError` / `CrawlParseError` 발생 및 `ERROR` 로그 기록
- 로컬 TSV 스냅샷(`--tsv-file`) 입력도 지원하여 오프라인 테스트 및 단위 테스트(`tests/fixtures/tudum_countries_sample.tsv`)가 실제 네트워크 없이 실행되도록 분리합니다.

---

## 5. Slack 연동 및 인터랙션 설계 (Phase 2 & Phase 3)

### 5.1 Block Kit 제약 고려 및 메시지 구조

> [!IMPORTANT]
> Slack 메시지는 **최대 50개 블록** 제한이 있습니다. 영화 10편 + TV 쇼 10편(총 20편) 각각에 별도 `section` + `actions` 블록(2블록씩)을 배치하면 기본 헤더/구분선/추천 섹션을 합쳐 50블록 한도를 초과할 수 있습니다.

이를 방지하기 위해 아래 **방안 A**를 기본안으로 제안합니다.

- **방안 A (권장): 작품당 `section` + `overflow` 메뉴(1블록)**
  - 헤더(1) + TV 쇼 제목(1) + TV 쇼 10편(10) + 구분선(1) + 영화 제목(1) + 영화 10편(10) + 추천 섹션(약 6) = **약 30블록**으로 단일 메시지에 여유롭게 수용
  - 각 작품 우측 `...`(overflow) 메뉴에서 `👍 좋아요`, `⭐ 관심`, `👀 이미 봄`, `👎 별로예요` 선택 가능
- **방안 B (대안): 카테고리별 메시지 분리 + 작품별 버튼**
  - TV 쇼 메시지 1건 + 영화 메시지 1건 + 추천 메시지 1건으로 분리 발송
  - 클릭 1회로 즉시 평가할 수 있으나 채널에 2~3개 메시지가 연속 게시됨

### 5.2 인터랙션 페이로드 규격 (Phase 3)
- `action_id`: `netflix_preference_action`
- `value` (JSON 문자열, Slack 2000자 제한 준수):
  ```json
  {
    "content_id": "tv_shows:the-blue-road-limited-series",
    "preference": "like",
    "rank_date": "2026-11-22"
  }
  ```
- 핸들러 처리 흐름 (`slack-bolt` Socket Mode):
  1. `ack()` 즉시 호출 (3초 타임아웃 방지)
  2. `body["user"]["id"]`와 `value` JSON 파싱 및 검증
  3. `repository.upsert_user_preference(...)` 호출
  4. `client.chat_postEphemeral(...)`로 해당 사용자에게만 `"‘The Blue Road: Limited Series’을 👍 좋아요로 저장했습니다."` 피드백 전송
  5. 오류 발생 시 `logger.exception(...)` 기록 후 사용자에게 안내 ephemeral 메시지 전송

### 5.3 정기 스케줄링 (Phase 2)
- 봇 로직과 스케줄러를 분리해 `netflix-bot run-daily` 단일 명령으로 실행 가능하게 구성합니다.
- Netflix Tudum 데이터가 주 1회(화요일) 갱신되므로 주간 정기 실행(예: 매주 수요일 오전) 또는 일간 실행(동일 주차는 멱등 Upsert) 중 원하는 주기로 Windows Task Scheduler / Cron / GitHub Actions에 연동할 수 있습니다.

---

## 6. 추천 엔진 설계 (Phase 4)

### 6.1 추천 후보 및 제외 규칙
- **후보 풀**: 최근 4~8주간 대한민국 Top 10에 1회 이상 진입한 작품
- **제외 대상**: 해당 사용자(또는 기준 프로필)가 `dislike` 또는 `watched`로 표시한 작품

### 6.2 추천 점수 산식

각 후보 작품 $i$의 추천 점수는 아래 3개 요소의 가중합으로 계산합니다.

$$\text{Score}(i) = w_{\text{cat}} \cdot S_{\text{category}}(i) + w_{\text{genre}} \cdot S_{\text{genre}}(i) + w_{\text{trend}} \cdot S_{\text{trend}}(i)$$

- **$S_{\text{category}}(i)$ (카테고리 친화도)**: 사용자가 `like`(`+1.0`), `interested`(`+0.5`), `dislike`(`-1.0`)한 작품들의 카테고리 비율 기반 정규화 점수
- **$S_{\text{genre}}(i)$ (장르 친화도)**: `contents.genres`가 보강된 경우(예: TMDB 등 외부 메타데이터 연동 시), 선호 작품의 장르 집합과 후보 작품의 장르 겹침 비율 (장르 미수집 시 자동으로 `0` 처리하고 가중치 재정규화)
- **$S_{\text{trend}}(i)$ (차트 화제성·추이)**: `cumulative_weeks`(Top 10 누적 주차), 최근 주차 순위 역수(`11 - rank`), 신규 진입/순위 상승 여부 반영
- **Cold Start 대응**: 사용자 선호도 이력이 없는 초기 상태에서는 $S_{\text{trend}}(i)$ 중심으로 상위 3~5편을 추천하고, 선호도 입력을 유도하는 안내 문구를 함께 표시합니다.
- **추천 사유(`reason`) 생성**: 점수 기여도가 높은 상위 1~2개 요인을 한국어 문구로 조합 (예: `"누적 7주 Top 10 유지 · 선호하신 TV 쇼 카테고리"`)

---

## 7. 설정, 예외 처리, 로깅 및 보안

### 7.1 환경변수 (`.env` / `config.py`)

| 변수명 | 필수 시점 | 기본값 | 설명 |
| --- | --- | --- | --- |
| `DUCKDB_PATH` | Phase 1 | `data/netflix_bot.duckdb` | DuckDB 로컬 파일 경로 |
| `TIMEZONE` | Phase 1 | `Asia/Seoul` | 기준 날짜/로그 타임존 |
| `LOG_LEVEL` | Phase 1 | `INFO` | 루트 로그 레벨 (`DEBUG`/`INFO`/`WARNING`/`ERROR`) |
| `LOG_FILE` | 선택 | `""` (비활성) | 설정 시 파일 로그 추가 기록 (예: `logs/netflix_bot.log`) |
| `HTTP_TIMEOUT_SECONDS` | Phase 1 | `60.0` | Tudum TSV 스트리밍 HTTP 타임아웃(초) |
| `HTTP_MAX_RETRIES` | Phase 1 | `3` | HTTP 재시도 횟수 |
| `TUDUM_TSV_URL` | Phase 1 | `https://www.netflix.com/tudum/top10/data/all-weeks-countries.tsv` | Netflix 공식 Tudum 국가별 Top 10 TSV URL |
| `TUDUM_COUNTRY_ISO2` | Phase 1 | `KR` | 수집 대상 국가 ISO2 코드 |
| `SLACK_BOT_TOKEN` | Phase 2 | - | Slack Bot OAuth Token (`xoxb-...`) |
| `SLACK_CHANNEL_ID` | Phase 2 | - | 리포트 발송 대상 채널 ID |
| `SLACK_APP_TOKEN` | Phase 3 | - | Socket Mode App-Level Token (`xapp-...`) |
| `SLACK_SIGNING_SECRET` | Phase 3 | - | Slack 요청 서명 검증 키 |

- `config.py`는 `pydantic-settings`를 사용하며, Phase 1 실행 시 Slack 토큰이 없어도 `crawl`/`show`가 정상 동작하도록 Slack 관련 필드는 `Optional[SecretStr]`로 선언하고 `notify`/`bot` 실행 시점에만 필수 검증합니다.
- `SecretStr` 타입을 사용해 실수로 설정 객체가 로깅되더라도 토큰 원문이 노출되지 않도록 보호합니다.

### 7.2 예외 계층 (`exceptions.py`)

```text
NetflixBotError (Base)
├── ConfigError            # 필수 환경변수 누락 등
├── CrawlError
│   ├── CrawlFetchError    # HTTP 4xx/5xx, 타임아웃, 네트워크/파일 읽기 오류
│   └── CrawlParseError    # TSV 필수 컬럼 누락, 매칭 주차 없음, 파싱 결과 0건
├── RepositoryError        # DuckDB 쿼리/트랜잭션 실패
└── SlackDeliveryError     # Slack API 전송 실패
```

### 7.3 로깅 기준 (`logging_config.py`)
- 포맷: `%(asctime)s | %(levelname)-8s | %(name)s | %(message)s`
- 운영/디버깅용 `print()` 금지, 모든 모듈은 `logger = logging.getLogger(__name__)` 사용
- 레벨별 기준:
  - `INFO`: 수집 시작/종료(URL, 국가, 기준 주차, 카테고리별 건수), DuckDB 초기화/Upsert 건수, Slack 발송 성공, 선호도 저장 완료, 추천 생성 건수
  - `WARNING`: HTTP 재시도 발생, 알 수 없는 카테고리/선택 필드(`cumulative_weeks` 등) 파싱 경고, 빈 추천 결과(Cold Start 전환)
  - `ERROR` / `exception`: HTTP 최종 실패, 필수 컬럼 누락/파싱 0건, DuckDB 트랜잭션 실패, Slack API 오류 (조용한 `except: pass` 절대 금지)

---

## 8. 테스트 및 품질 검증 전략

- **가상환경**: 모든 설치·실행·테스트·린트는 **Python 3.12 기반 `.venv`** 내부에서만 실행 (`py -3.12 -m venv .venv`)
- **테스트 범위 (`pytest`)**:
  - `test_tudum_crawler.py`: `tests/fixtures/tudum_countries_sample.tsv` 기반 최신 주차·`--date` 기준 주차 선택, `KR` 필터링, `Films`/`TV` 매핑, 필수 컬럼 누락 예외, `httpx.MockTransport` 기반 재시도/404 처리 (실제 네트워크 요청 없음)
  - `test_repository.py`: DuckDB `:memory:` 기반 스키마 생성, 동일 주차 2회 저장 시 멱등 Upsert 검증, `get_latest_rank_date` 및 기간 조회, 선호도 갱신 검증
  - `test_cli.py`: `--tsv-file` 기반 `crawl` 멱등성 및 `show` 출력 종단간 검증
  - `test_slack_blocks.py` (Phase 2~3): Block Kit 구조 및 50블록 제한 준수 여부, JSON 페이로드 직렬화 검증
  - `test_slack_handlers.py` (Phase 3): 인터랙션 이벤트 수신 시 DB 반영 및 ephemeral 응답 Mock 검증
  - `test_recommender.py` (Phase 4): Cold Start, `dislike`/`watched` 제외, 카테고리/장르/누적 주차 가중치 정렬 검증
- **정적 검사 (`ruff`)**: `ruff check .` 통과 필수

---

## 9. 단계별 구현 로드맵 및 진행 현황

1. **Phase 1 — 프로젝트 스캐폴딩 + Tudum 수집기 + DuckDB (완료)**
   - `.venv` (Python 3.12.6), `pyproject.toml`, `.gitignore`, `.env.example`, `config.py`, `logging_config.py`, `exceptions.py`
   - `crawler/models.py`, `crawler/tudum.py`, `db/connection.py`, `db/repository.py`, `main.py` (`crawl`, `show`)
   - **완료 검증**: 실제 Tudum 최신 주차(`2026-11-22`) 수집·저장·조회 확인 + `pytest` 24 passed + `ruff check .` 통과
2. **Phase 2 — Slack 정기 알림 & 스케줄링 (예정)**
   - `slack/blocks.py`, `slack/notifier.py`, `main.py` (`notify`, `run-daily`), `--dry-run` 지원
   - **완료 기준**: `--dry-run` JSON 검증 + 실제 테스트 채널 발송 성공 + 단위 테스트 통과
3. **Phase 3 — Slack 인터랙션 기반 선호도 수집 (예정)**
   - `slack/blocks.py` 선호도 UI 추가, `slack/handlers.py`, `main.py` (`bot`)
   - **완료 기준**: Slack 클릭 이벤트 → `user_preferences` Upsert + ephemeral 응답 확인 + 단위 테스트 통과
4. **Phase 4 — 선호도 기반 추천 엔진 연동 (예정)**
   - `recommender/engine.py`, `notifier.py`/`blocks.py` 추천 섹션 통합, (선택) 장르 메타데이터 보강
   - **완료 기준**: 선호도 반영 추천 목록 + 추천 사유 Slack 출력 확인 + 단위 테스트 통과

---

## 10. 의사결정 기록 및 Phase 2~4 확인 사항

### 확정된 사항 (Phase 1)
- **Python 가상환경 버전**: Python 3.12 (`.venv`, 3.12.6) 확정
- **데이터 소스**: **Netflix 공식 Tudum Top 10 TSV** (`all-weeks-countries.tsv`, `country_iso2=KR`) 확정

### Phase 2~4 착수 전 확인 사항
1. **Phase 3 Slack 선호도 입력 UI**:
   - **안 A (권장)**: 단일 메시지에 작품별 `...`(overflow) 메뉴로 1~10위 전체 평가 지원 (50블록 제한 안전)
   - **안 B**: TV 쇼 / 영화 메시지를 분리 발송하고 각 작품 아래 직접 클릭 버튼 배치
2. **Phase 4 추천 기준 대상**:
   - **개인용(1인 기준)** 채널인지, **여러 사용자가 함께 쓰는 팀 채널**(채널 전체 선호도 합산 vs 개인 DM 추천)인지 결정 필요
3. **장르(`genres`) 메타데이터 보강 여부**:
   - Tudum TSV에는 장르 컬럼이 없으므로, Phase 4에서 카테고리 + 누적 주차/순위 추이만으로 우선 추천할지, TMDB API 등으로 장르 메타데이터를 보강할지 결정 필요
