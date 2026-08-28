# SynBio Idea Harness (SIH)

합성생물학 연구 아이디어 생성 다중 에이전트 하니스입니다.
Science 본지와 Nature 본지·자매지를 포함한 대상 학술지의 최신 논문을 자동으로
수집·선별·정독해 지식베이스를 만들고, 거기서 연구 아이디어를 뽑아냅니다.
아이디어를 만든 담당과 신뢰도를 매기는 담당은 완전히 분리되어 있습니다.

결과물은 Word 파일과 PowerPoint 파일 두 가지로 나옵니다.
두 문서 모두 업무를 처음 접하는 분이 읽어도 이해할 수 있도록 줄글로 서술합니다.

---

## 0장. 최우선 절대 규칙

이 세 규칙은 `agents/_common_rules.md` 에 원문이 있고, 8개 에이전트 프롬프트 파일
최상단에 문자 그대로 복사되어 들어가 있습니다.

1. **업무 수행 전 반드시 오늘 날짜를 확인할 것** — 셸에서 `date` 로 실제 날짜를
   확인하고 `logs/date_check.log` 에 남깁니다. 기억한 날짜를 쓰지 않습니다.
2. **오늘 날짜 기준 가장 최신의 자료부터 확인한 뒤 반영할 것** — 모든 조회는
   출판일 내림차순입니다. 종료일은 하드코딩하지 않고 항상 오늘 날짜 변수를 씁니다.
3. **절대로 일을 미루지 말 것** — 지연 표현을 코드와 답변 어디에도 남기지 않습니다.
   실패하면 최소 3회 다른 방법으로 재시도하고, 그래도 안 되면 우회 경로로
   반드시 산출물을 만든 뒤 실패와 우회 사실을 기록합니다.

---

## 빠른 시작

```bash
cd synbio-idea-harness
pip install -r requirements.txt

# 규칙 1 확인
python3 scripts/check_date.py my_run

# 전체 파이프라인 (모드 자동 판정)
python3 scripts/run_weekly.py
```

`state/last_run.json` 이 없으면 **1회차 부트스트랩**(오늘 - 2년 ~ 오늘)으로,
있으면 **주간 증분**(마지막 실행일 - 3일 ~ 오늘)으로 자동 실행됩니다.

---

## 프로젝트 구조

```
synbio-idea-harness/
├── config/
│   ├── settings.yaml      전역 설정 (기간, 상한, 알림 채널, 등급 기준)
│   ├── journals.yaml      대상 저널 22종 + ISSN  ← 대상 변경은 여기서만
│   ├── keywords.yaml      합성생물학 주제어 사전 (한/영) + 분야 매핑
│   └── glossary.yaml      초보자용 용어 풀이 사전 (30개)
├── agents/                8종 에이전트 시스템 프롬프트 (0장 규칙이 최상단에 복사됨)
├── scripts/               파이프라인 구현
├── data/
│   ├── raw/               API 원본 응답
│   └── kb/                papers / ideas / verification / trends 대장
├── reports/YYYY-MM-DD/    주차별 보고서 (.docx, .pptx)
├── state/last_run.json    마지막 실행일, 처리 커서
├── logs/                  날짜 확인, 사다리 시도, 실패·우회 기록
└── .github/workflows/weekly.yml
```

---

## 에이전트 8종

| 코드 | 이름 | 하는 일 |
|---|---|---|
| A0 | 오케스트레이터 | 날짜 확인 → 모드 판정 → 하위 호출 → 산출물 검수 → 알림 |
| A1 | 문헌 수집 | OpenAlex / Crossref / Europe PMC / PubMed / bioRxiv 최신순 수집 |
| A2 | 선별·정독 | 3단계 계층 정독 + 전문 확보 사다리 8단계 |
| A3 | 분야별 분석 | 6개 분야 병렬 분석 (병목 / 결합 가능성 / 포화 주제) |
| A4 | 아이디어 생성 | 분야 간 교차 아이디어 우선 생성 |
| A5 | 신뢰도 검증 | **완전 분리 독립 실행.** 5개 축 20점 → 상/중/하 |
| A6 | 보고서 작성 | Word + PowerPoint 2종 |
| A7 | 스케줄·알림 | 매주 월요일 자동 실행 + 알림 |

**A5는 A4의 추론 과정을 보지 않습니다.** A4의 산출물만 받아, 근거를 처음부터
다시 확인합니다. 두 담당은 서로 다른 서브에이전트 세션에서 실행됩니다.

---

## 전문 확보 사다리 (합법 경로만)

유료 논문이라도 저자가 합법적으로 공개한 판본이 있는 경우가 많습니다.
초록만 보고 포기하지 않고, DOI를 열쇠 삼아 아래를 위에서부터 전부 시도합니다.

1. Unpaywall — `best_oa_location.url_for_pdf`
2. Europe PMC 오픈액세스 전문 — DOI → PMCID → `fullTextXML`
3. PubMed Central 저자 원고
4. 프리프린트 판본 대조 — 제목 유사도 0.9 이상 + 제1저자 일치
5. 기관 저장소 · CORE · OpenAIRE
6. 저자 공유 링크 · 보충자료
7. 소속 기관 구독 프록시 (`settings.yaml` 에 값이 있을 때만)
8. 위 모두 실패한 경우에만 초록 전용 (`abstract_only`)

**Sci-Hub, LibGen 등 저작권 침해 사이트는 어떤 이유로도 사용하지 않습니다.**
8번으로 분류된 논문은 보고서 부록 다에 DOI와 출판사 정식 링크와 함께 정리해,
정식 구매나 도서관 상호대차로 확보하실 수 있게 합니다.

**정직성 규칙**: `access_level` 은 실제로 읽은 범위와 정확히 일치해야 합니다.
읽지 않은 내용을 읽은 것처럼 서술하면 신뢰도 '하'가 자동 부여됩니다.

---

## 신뢰도 등급 기준

5개 축, 각 0~4점, 총 20점입니다.

| 축 | 확인 내용 |
|---|---|
| ① 근거 실재성 | 인용 DOI가 실재하는가, 저자·저널·연도가 일치하는가 |
| ② 최신성 | 더 최신 논문이 이미 반박·선점하지 않았는가 (재검색 필수) |
| ③ 신규성 | 동일·유사 연구가 이미 발표되었는가 |
| ④ 기술적 실현가능성 | 현재 기술로 수행 가능한가, 수치 목표가 타당한가 |
| ⑤ 서술 정확성 | 근거 없는 단정, 과장, 존재하지 않는 수치가 있는가 |

- **상(High)**: 총점 16~20 **이고** ①번 축이 4점
- **중(Medium)**: 총점 10~15, 또는 총점이 높아도 경미한 인용 오류가 있는 경우
- **하(Low)**: 총점 9 이하, 또는 존재하지 않는 논문 인용 / 확인되지 않은 수치 /
  동일 선행연구 존재 / 읽지 않은 전문을 읽은 것처럼 서술 중 하나라도 해당

'하' 등급 아이디어도 삭제하지 않고 별도 섹션에 사유와 함께 남깁니다.

---

## 자동 실행

### GitHub Actions (기본)

`.github/workflows/weekly.yml` 이 매주 월요일 **오전 9시 (Asia/Seoul)**,
곧 **UTC 00:00** 에 실행됩니다 (`cron: "0 0 * * 1"`).
실행 후 보고서를 아티팩트로 올리고, 결과 요약을 담은 GitHub Issue를 만듭니다.

수동 실행은 저장소의 Actions 탭에서 `Run workflow` 로 가능합니다.

### 로컬 cron (Linux)

```bash
crontab -e
# 매주 월요일 09:00 (서버 시간대가 Asia/Seoul 인 경우)
0 9 * * 1 cd /경로/synbio-idea-harness && /usr/bin/python3 scripts/run_weekly.py >> logs/cron.log 2>&1
```

서버가 UTC 로 동작한다면 `0 0 * * 1` 로 등록하십시오.

### launchd (macOS)

`~/Library/LaunchAgents/com.synbio.harness.plist` 로 저장한 뒤
`launchctl load ~/Library/LaunchAgents/com.synbio.harness.plist` 를 실행합니다.

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.synbio.harness</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/python3</string>
    <string>/경로/synbio-idea-harness/scripts/run_weekly.py</string>
  </array>
  <key>WorkingDirectory</key><string>/경로/synbio-idea-harness</string>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Weekday</key><integer>1</integer>
    <key>Hour</key><integer>9</integer>
    <key>Minute</key><integer>0</integer>
  </dict>
  <key>StandardOutPath</key><string>/경로/synbio-idea-harness/logs/launchd.log</string>
  <key>StandardErrorPath</key><string>/경로/synbio-idea-harness/logs/launchd.err</string>
</dict>
</plist>
```

---

## 알림 설정

`config/settings.yaml` 의 `notify.channel` 값으로 전환합니다.

| 값 | 필요한 것 |
|---|---|
| `github_issue` (기본) | `GITHUB_TOKEN` 환경 변수 (Actions 는 자동 제공) |
| `email` | `notify.email.smtp_host` / `username` 설정 + `SIH_SMTP_PASSWORD` 환경 변수 |
| `slack` | `SIH_SLACK_WEBHOOK` 환경 변수 |

자격 증명이 없으면 자동으로 GitHub Issue 방식으로 대체하고,
그마저 불가능하면 발송 본문을 `reports/{날짜}/notification.md` 로 남깁니다.

알림 본문에는 실행 날짜, 새로 읽은 논문 수, 아이디어 수, 신뢰도 등급 분포,
가장 추천하는 아이디어 한 문장, 보고서 파일 경로가 반드시 들어갑니다.

---

## 개별 단계 실행

```bash
python3 scripts/check_date.py <이름>       # 규칙 1 강제 확인
python3 scripts/harvest.py --mode bootstrap # 문헌 수집
python3 scripts/harvest.py --ingest-shards  # 대체 경로: 분야별 shard 병합
python3 scripts/screen.py                   # 1차 선별 (전수)
python3 scripts/fulltext.py                 # 전문 확보 사다리
python3 scripts/extract.py                  # 구조화 정독 검수
python3 scripts/review_kb.py                # 주간 자체 재검토
python3 scripts/ideate.py --prepare         # A4 브리핑 생성
python3 scripts/ideate.py --ingest ideas.json
python3 scripts/verify.py --prepare         # A5 검증 묶음 생성
python3 scripts/verify.py --ingest verif.json
python3 scripts/make_docx.py                # Word 보고서
python3 scripts/make_pptx.py                # PowerPoint 보고서
python3 scripts/notify.py                   # 알림 발송
```

---

## 설정 바꾸기

- **대상 저널 추가·삭제** → `config/journals.yaml` 의 `primary` 목록
- **수집 상한** → `config/settings.yaml` 의 `harvest.screening_cap`
- **분야 가중치** → `config/settings.yaml` 의 `domains.*.weight`
- **아이디어 개수** → `config/settings.yaml` 의 `ideation.*_idea_count`
- **기관 도서관 프록시** → `config/settings.yaml` 의 `fulltext.institutional_proxy`
  (값을 넣으면 사다리 7단계가 활성화되어 전문 확보율이 올라갑니다)
- **용어 풀이 추가** → `config/glossary.yaml`
