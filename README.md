<!-- 이 파일에는 quant-lab 프로젝트 소개, 현재 개발 단계, 설치 및 실행 방법을 작성합니다. -->

# quant-lab

`quant-lab`은 한국 및 미국 주식시장을 대상으로 금융 데이터를 수집·분석하고, 알고리즘 매매 전략을 연구하기 위한 개인용 퀀트 프로젝트입니다.

토스증권 Open API만으로 시세·호가·체결·종목 유의사항·수급·계좌·주문을 다룹니다. 수집한 데이터는 종목 후보군 선별, 역할 분리 에이전트, 규칙 기반 전략, 자체 Paper Trading에 활용합니다.

이 저장소는 다음 역할을 담당합니다.

- 한국 및 미국 주식시장 데이터 수집과 정규화
- 위험 상품과 재무 위험 종목을 제외하기 위한 종목 유니버스 관리
- 가격·거래량·호가·수급 데이터 기반 피처/점수 생성
- 역할 분리 에이전트(기업분석·매수타이밍·리스크·주문실행)
- 거래 비용과 현실적인 체결 조건을 반영한 Paper Trading
- 전략 성과와 위험 지표 기록 및 비교

## 현재 개발 단계

- 브로커: 토스증권 Open API (`https://openapi.tossinvest.com`)
- 에이전트: A 기업분석 / B 매수타이밍 / C 리스크(거부권) / D 주문실행 + 조율자
- 기본 모드: dry-run. 내부 PaperBroker만 체결. 토스에는 모의 계좌가 없습니다
- 실주문: `configs/default.yaml`의 `live_trading_enabled` 와 `QUANT_LAB_LIVE=true` 를 모두 켜야 동작
- 1차 기업분석은 재무제표(DART/EDGAR) 없이 토스 경고·수급·일봉으로 구성

## 역할 분리

각 에이전트는 JSON brief만 주고받습니다. 다른 에이전트 내부를 직접 호출하지 않습니다.

- A Research: 종목 유형, 매수 유의사항, 투자자 수급, 일봉 모멘텀
- B Timing: 일봉 MACD(12, 26, 9) 상승·하락 교차와 RSI(14) 40~60 확인
- C Risk: 시장별 보유 수·종목 비중·일손실·-3% 손절·+6% 익절. veto 가능
- D Execution: 매수가능금액·한도 재확인 후 dry-run 또는 실주문
- LLM: thesis/이유 문장만 추가. 수량·가격·결정 필드는 잠김

## 설치

Python 3.11+ 가 필요합니다.

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
copy .env.example .env
```

토스증권 WTS → 설정 → Open API에서 `client_id` / `client_secret`을 발급하고, **허용 IP**를 등록하세요. 키가 없으면 fixture 시세로 파이프라인만 검증합니다.

## 실행

```bash
quant-lab live-check
quant-lab scan --symbols 005930,000660
quant-lab run --symbols 005930
quant-lab status
quant-lab halt --reason "점검"
quant-lab resume --confirm
quant-lab backtest --file data/processed/AAPL.csv --symbol AAPL --market US
```

`run` 은 기본적으로 Paper Trading만 기록합니다. 실주문이 나가려면 live 스위치를 명시적으로 켜야 합니다.
`scan`과 `run`은 `data/runs/reports`에 후보 보고서를 저장하며, `.env`의
`DISCORD_WEBHOOK_URL`을 설정하면 같은 요약을 디스코드로 전송합니다.

백테스트 입력 파일에는 `timestamp`, `open`, `high`, `low`, `close`, `volume` 열이 필요합니다.
여러 종목이 한 파일에 있으면 `symbol` 열을 추가합니다.

## 주의사항

이 프로젝트는 개인 학습 및 연구 목적이며 투자 수익을 보장하거나 투자를 권유하지 않습니다. 토스증권 Open API는 실계좌입니다. 모든 전략은 Paper Trading으로 먼저 검증하며, 실제 주문은 충분한 안전장치를 갖춘 후 명시적으로 결정한 경우에만 켭니다.
