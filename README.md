# my-stock-team

종목명 하나로 애널리스트 에이전트 팀이 협업 리서치를 수행하고, 품질 검증을 거쳐 디자인된 PPTX 리포트를 만들어주는 Claude Code 플러그인입니다. **단기 트레이딩 관점**(짧은 보유기간, 모멘텀, 손익비)의 의사결정 지원·학습용 도구이며, 투자 권유를 하지 않습니다.

## 설치

```
# Claude Code에서
/plugin marketplace add <이 저장소 경로 또는 URL>
/plugin install my-stock-team
```

## 구성

| 종류 | 이름 | 역할 |
|---|---|---|
| 에이전트 | fundamental-analyst | DART 재무·공시 분석 (3개년 + 직전 분기, 변곡점) |
| 에이전트 | market-technical-analyst | 6개월 가격·거래량 기술적 분석 (이평선·모멘텀) |
| 에이전트 | news-sentiment-analyst | 뉴스·이슈 수집 + 심리 판단 (출처·날짜 필수) |
| 에이전트 | risk-manager | 결과 교차검증 + 유동성·리스크 점검 |
| 에이전트 | report-verifier | 리포트 품질 검증 (통과/보류 판정) |
| 커맨드 | `/research <종목명>` | 위 에이전트들을 파이프라인으로 실행 → md → 검증 → PPTX |
| 스킬 | report-pptx | reports/{종목명}.md → 디자인된 PPTX (차트·KPI 카드 자동 생성) |

## 사전 준비 (필수)

1. **DART OpenAPI 키** — https://opendart.fss.or.kr 에서 무료 발급 후, 프로젝트 루트에 `.env` 생성:
   ```
   DART_API_KEY=발급받은키
   ```
   ⚠️ `.env`는 절대 커밋하지 마세요. 이 플러그인에는 키가 포함되어 있지 않습니다.
2. **Python 패키지**:
   ```
   pip install finance-datareader pykrx python-pptx matplotlib opendartreader python-dotenv
   ```

## 사용

```
/research 삼성전자
```

→ `reports/삼성전자.md` (리서치) + `reports/삼성전자.pptx` (8슬라이드 리포트) 생성.

## 가드레일

- 모든 수치에 (출처, 기준일) 표기 — 출처 없는 수치는 싣지 않습니다.
- 데이터 미확보 시 "확인 불가", 미확인 뉴스는 "미확인"으로 표기합니다.
- 매수/매도/보유·목표가·비중 확대/축소 등 투자 행동 단정 표현을 금지합니다 (스크립트가 빌드 시 차단).
- 모든 리포트는 "무료 공개 데이터 기반 학습용"임을 명시합니다. 최종 판단은 사람의 몫입니다.
