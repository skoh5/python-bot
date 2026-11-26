# Netflix Korea Top 10 & Recommendation Bot

Netflix 공식 Tudum Top 10 공개 데이터에서 대한민국 영화·TV 쇼 Top 10 순위를 수집해 DuckDB에 저장하고, Slack으로 정기 순위 및 사용자 선호도 기반 개인화 추천 목록을 전송하는 파이썬 봇 프로젝트입니다.

## 주요 기능 및 개발 로드맵

- **Phase 1 — 수집기 & DuckDB 저장소 (완료)**
  - Netflix 공식 Tudum 국가별 Top 10 TSV(`all-weeks-countries.tsv`) 스트리밍 수집 및 대한민국(`KR`) 영화/TV 쇼 파싱
  - DuckDB 스키마 구성(`contents`, `daily_rankings`, `user_preferences`) 및 멱등성(Idempotency)이 보장되는 Upsert 저장
  - CLI 기반 수집(`crawl [--date YYYY-MM-DD]`) 및 저장된 순위 조회(`show [--date YYYY-MM-DD]`) 지원
- **Phase 2 — Slack 정기 알림 및 스케줄링**
  - Slack Block Kit 기반 대한민국 Top 10 리포트 발송
  - 주간/일간 정기 실행 스케줄링 지원 (`run-daily`)
- **Phase 3 — Slack 인터랙션 기반 선호도 수집**
  - 작품별 선호도 피드백 UI(좋아요 / 관심 / 이미 봄 / 별로예요) 제공
  - `slack-bolt`(Socket Mode) 기반 인터랙션 이벤트 수신 및 DuckDB 저장
- **Phase 4 — 선호도 기반 추천 엔진**
  - 축적된 선호도 이력 및 누적 주차/순위 추이·카테고리를 반영한 개인화 추천
  - Slack 리포트에 Top 10과 개인화 추천 목록 함께 전송

## 기술 스택

- **Language / Env**: Python 3.12 (`>=3.11`), `venv`
- **Data Collection**: `httpx` (TSV 스트리밍), Python 표준 `csv` (선택적 HTML 파싱용 `beautifulsoup4`, `lxml`)
- **Database**: `duckdb`
- **Slack**: `slack-bolt`, `slack-sdk` (Phase 2~3)
- **Config / Logging**: `pydantic-settings`, `python-dotenv`, Python `logging`
- **Test / Lint**: `pytest`, `ruff`

## 개발 환경 준비 및 실행

모든 Python 실행 및 패키지 설치는 프로젝트 루트의 `.venv` 가상환경(Python 3.12)을 사용합니다.

```powershell
# Python 3.12 가상환경 생성
py -3.12 -m venv .venv

# 패키지 및 개발 도구 설치
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"

# 최신 주차 대한민국 Top 10 수집 및 DuckDB 저장
.\.venv\Scripts\python.exe -m netflix_bot crawl

# 저장된 최신 주차 Top 10 조회
.\.venv\Scripts\python.exe -m netflix_bot show

# 테스트 및 린트 실행
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
```

## 프로젝트 문서

- 상세 설계 문서: [docs/DESIGN.md](./docs/DESIGN.md)
- 에이전트 개발 지침 및 규칙: [Agents.md](./Agents.md)
