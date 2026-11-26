# Netflix Korea Top 10 & Recommendation Bot

FlixPatrol에서 매일 넷플릭스 대한민국 Top 10 순위를 크롤링하여 DuckDB에 저장하고, Slack으로 일일 순위 및 사용자 선호도 기반 개인화 추천 목록을 전송하는 파이썬 봇 프로젝트입니다.

## 주요 기능 및 개발 로드맵

- **Phase 1 — 크롤러 & DuckDB 저장소**
  - FlixPatrol 일자별 넷플릭스 대한민국 Top 10(영화 / TV 쇼) 크롤링
  - DuckDB 스키마 구성 및 멱등성(Idempotency)이 보장되는 Upsert 저장
  - 특정 날짜(`--date YYYY-MM-DD`) 수동 수집 CLI 지원
- **Phase 2 — Slack 일일 알림 및 스케줄링**
  - Slack Block Kit 기반 일일 Top 10 리포트 발송
  - 일 1회 정기 실행 스케줄링 지원
- **Phase 3 — Slack 인터랙션 기반 선호도 수집**
  - 작품별 선호도 피드백 버튼(좋아요 / 별로예요 / 이미 봄·관심 등) 제공
  - `slack-bolt`(Socket Mode) 기반 클릭 이벤트 수신 및 DuckDB 저장
- **Phase 4 — 선호도 기반 추천 엔진**
  - 축적된 선호도 이력 및 순위 추이/장르/카테고리를 반영한 개인화 추천
  - 일일 Slack 리포트에 Top 10과 개인화 추천 목록 함께 전송

## 기술 스택

- **Language / Env**: Python 3.11+, `venv`
- **Crawling**: `httpx`, `beautifulsoup4`, `lxml`
- **Database**: `duckdb`
- **Slack**: `slack-bolt`, `slack-sdk`
- **Config / Logging**: `pydantic-settings`, `python-dotenv`, Python `logging`
- **Test / Lint**: `pytest`, `ruff`

## 개발 환경 준비

모든 Python 실행 및 패키지 설치는 프로젝트 루트의 `.venv` 가상환경을 사용합니다.

```powershell
# 가상환경 생성
python -m venv .venv

# 가상환경 활성화 (Windows PowerShell)
.\.venv\Scripts\Activate.ps1
```

## 프로젝트 가이드

아키텍처, 디렉토리 구조, 데이터 모델 및 코딩 규칙 등 자세한 개발 지침은 [Agents.md](./Agents.md)를 참고하세요.
