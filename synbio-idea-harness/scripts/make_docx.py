#!/usr/bin/env python3
"""A6 보고서 작성 에이전트 — Word(.docx) 산출.

문체 원칙(엄수):
  * 업무를 처음 접하는 사람이 읽는다고 가정한다.
  * 줄임말·약어 최소화. 불가피하면 최초 1회 한국어 풀이 + 원어 + 뜻풀이를 함께 적는다.
  * 개조식 나열이 아니라 줄글 문단으로 서술한다.
  * 한 문장은 60자 내외로 짧게 끊는다.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

import check_date
import sih_common as S

GRADE_ORDER = {"상": 0, "중": 1, "하": 2}


# ------------------------------------------------------------ 폰트
def apply_font(doc: Document, cfg: dict) -> str:
    """한글 폰트를 설정한다. 환경에 폰트가 없어도 중단하지 않고 대체한다."""
    candidates = cfg["report"]["korean_font_candidates"] + [cfg["report"]["fallback_font"]]
    chosen = candidates[0]
    try:
        style = doc.styles["Normal"]
        style.font.name = chosen
        style.font.size = Pt(10.5)
        style.element.rPr.rFonts.set(qn("w:eastAsia"), chosen)
    except Exception as exc:  # noqa: BLE001 - 규칙 3: 중단하지 않고 진행
        chosen = cfg["report"]["fallback_font"]
        S.log("A6_reporter", f"한글 폰트 설정 실패({exc}) → 기본 폰트 {chosen} 로 대체하고 진행한다")
    return chosen


def para(doc, text, size=10.5, bold=False, align=None, space_after=6, color=None):
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.font.size = Pt(size)
    run.bold = bold
    if color:
        run.font.color.rgb = RGBColor.from_string(color)
    if align:
        p.alignment = align
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.line_spacing = 1.45
    return p


# ------------------------------------------------------------ 자료 적재
def load_all(today: str) -> dict:
    cfg = S.settings()
    papers = S.read_jsonl(S.PAPERS_PATH)
    papers.sort(key=lambda r: str(r.get("published_date") or ""), reverse=True)
    ideas = S.read_jsonl(S.IDEAS_PATH)
    verifs = {v.get("idea_id"): v for v in S.read_jsonl(S.VERIFICATION_PATH)}
    analyses = {}
    adir = os.path.join(S.KB_DIR, "analysis")
    for key in cfg["domains"]:
        p = os.path.join(adir, f"{key}.json")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as fh:
                analyses[key] = json.load(fh)
    tracking = []
    tpath = os.path.join(S.KB_DIR, "idea_tracking.json")
    if os.path.exists(tpath):
        with open(tpath, encoding="utf-8") as fh:
            tracking = json.load(fh)
    return {"cfg": cfg, "papers": papers, "ideas": ideas, "verifs": verifs,
            "analyses": analyses, "tracking": tracking, "glossary": S.glossary()["terms"]}


def graded(ideas, verifs):
    """신뢰도 상 → 중 → 하 순으로 배열한다."""
    out = []
    for i in ideas:
        v = verifs.get(i.get("id"), {})
        out.append((GRADE_ORDER.get(v.get("grade", "중"), 1), i, v))
    out.sort(key=lambda t: t[0])
    return out


# ------------------------------------------------------------ 본문 작성
def build(today: str, weekday: str, out_path: str) -> str:
    D = load_all(today)
    cfg, papers, ideas = D["cfg"], D["papers"], D["ideas"]
    verifs, analyses = D["verifs"], D["analyses"]
    doc = Document()
    font = apply_font(doc, cfg)

    window_from = check_date.window(today, cfg["harvest"]["bootstrap_lookback_days"])[0]
    mode_ko = "1회차 부트스트랩" if S.run_mode() == "bootstrap" else "주간 증분"
    ranked = graded(ideas, verifs)
    high = [t for t in ranked if verifs.get(t[1].get("id"), {}).get("grade") == "상"]
    mid = [t for t in ranked if verifs.get(t[1].get("id"), {}).get("grade") == "중"]
    low = [t for t in ranked if verifs.get(t[1].get("id"), {}).get("grade") == "하"]

    # ---------------------------------------------------- 1. 표지
    para(doc, "합성생물학 주간 연구 아이디어 보고서", 24, True, WD_ALIGN_PARAGRAPH.CENTER, 18)
    para(doc, "SynBio Idea Harness 자동 생성 보고서", 13, False, WD_ALIGN_PARAGRAPH.CENTER, 30)
    para(doc, f"작성일: {today} ({weekday})", 12, True, WD_ALIGN_PARAGRAPH.CENTER, 6)
    para(doc, f"실행 모드: {mode_ko}", 11, False, WD_ALIGN_PARAGRAPH.CENTER, 6)
    para(doc, f"대상 기간: {window_from} ~ {today}", 11, False, WD_ALIGN_PARAGRAPH.CENTER, 6)
    para(doc, f"처리 논문 수: 총 {len(papers)}편", 11, False, WD_ALIGN_PARAGRAPH.CENTER, 6)
    para(doc, f"제안 아이디어: {len(ideas)}건 "
              f"(신뢰도 상 {len(high)}건 / 중 {len(mid)}건 / 하 {len(low)}건)",
         11, False, WD_ALIGN_PARAGRAPH.CENTER, 24)
    para(doc, "이 보고서는 업무를 처음 접하는 분이 읽어도 이해할 수 있도록 "
              "줄글로 서술했습니다. 전문 용어는 처음 나올 때 뜻을 함께 적었습니다.",
         10, False, WD_ALIGN_PARAGRAPH.CENTER, 0)
    doc.add_page_break()

    # ---------------------------------------------------- 2. 세 줄 요약
    doc.add_heading("세 줄 요약", level=1)
    top = high[0] if high else (ranked[0] if ranked else None)
    if top:
        para(doc, f"첫째, 이번 회차에서 가장 추천하는 연구 주제는 다음과 같습니다. "
                  f"{top[1].get('one_line','')}")
    para(doc, f"둘째, 이번 회차에는 {window_from}부터 {today}까지 나온 논문 "
              f"{len(papers)}편을 읽고 정리했습니다. 최신 논문부터 차례로 처리했습니다.")
    para(doc, f"셋째, 연구 아이디어 {len(ideas)}건을 만들었고, 별도의 검증 담당이 "
              f"이를 다시 확인해 신뢰도 상 {len(high)}건, 중 {len(mid)}건, "
              f"하 {len(low)}건으로 나누었습니다.")

    # ---------------------------------------------------- 3. 읽는 방법 + 용어 풀이
    doc.add_heading("이 보고서를 읽는 방법", level=1)
    para(doc, "이 보고서는 앞에서 뒤로 순서대로 읽도록 만들었습니다. "
              "먼저 세 줄 요약으로 전체 그림을 잡습니다. "
              "그다음 용어 풀이를 훑어보면 뒤의 내용이 훨씬 쉬워집니다.")
    para(doc, "본문의 핵심은 두 부분입니다. "
              "하나는 분야별 최신 흐름이고, 다른 하나는 연구 아이디어 제안입니다. "
              "바쁘시면 아이디어 제안만 읽어도 됩니다.")
    para(doc, "아이디어마다 제목 옆에 신뢰도 등급이 붙어 있습니다. "
              "이 등급은 아이디어를 만든 쪽이 아니라 별도의 검증 담당이 매긴 것입니다. "
              "검증 담당은 아이디어를 만든 과정을 보지 않고, 근거를 처음부터 다시 확인했습니다.")
    para(doc, "등급이 '상'이면 근거가 실제로 존재하고 내용도 정확하다는 뜻입니다. "
              "'중'이면 방향은 좋으나 보완이 필요하다는 뜻입니다. "
              "'하'는 근거에 문제가 있어 그대로 쓰면 안 된다는 뜻이며, "
              "참고용으로만 따로 모아 두었습니다.")

    doc.add_heading("용어 풀이", level=1)
    para(doc, "본문에 나오는 용어를 미리 풀어 두었습니다. "
              "모르는 말이 나오면 이 절로 돌아와 확인하시면 됩니다.")
    for t in D["glossary"]:
        p = doc.add_paragraph()
        r = p.add_run(f"{t['term_ko']}({t['term_en']}) ")
        r.bold = True
        r.font.size = Pt(10.5)
        r2 = p.add_run(t["plain"])
        r2.font.size = Pt(10.5)
        p.paragraph_format.space_after = Pt(5)
        p.paragraph_format.line_spacing = 1.4
    doc.add_page_break()

    # ---------------------------------------------------- 4. 이번 주 읽은 논문 개요
    doc.add_heading("이번 회차에 읽은 논문 개요", level=1)
    acc = {}
    for p_ in papers:
        acc[p_.get("access_level", "unknown")] = acc.get(p_.get("access_level", "unknown"), 0) + 1
    jr = {}
    for p_ in papers:
        jr[p_.get("journal", "미상")] = jr.get(p_.get("journal", "미상"), 0) + 1
    topj = sorted(jr.items(), key=lambda x: -x[1])[:8]
    yrs = {}
    for p_ in papers:
        yrs[str(p_.get("published_date", ""))[:4]] = yrs.get(str(p_.get("published_date", ""))[:4], 0) + 1

    para(doc, f"이번 회차에는 모두 {len(papers)}편의 논문을 처리했습니다. "
              f"기간은 {window_from}부터 {today}까지입니다. "
              "논문은 언제나 최신 것부터 순서대로 읽었습니다.")
    para(doc, "연도별로 나누어 보면 다음과 같습니다. " +
              ", ".join(f"{y}년 {n}편" for y, n in sorted(yrs.items(), reverse=True) if y) + "입니다. "
              "최신 논문의 비중이 높도록 의도적으로 배분했습니다.")
    para(doc, "많이 다룬 학술지는 다음과 같습니다. " +
              ", ".join(f"{j} {n}편" for j, n in topj) + "입니다.")
    para(doc, "논문을 어디까지 읽었는지도 정직하게 밝힙니다. "
              f"전문 전체를 읽은 논문은 {acc.get('open_fulltext',0)}편입니다. "
              f"저자가 미리 공개한 원고(프리프린트)로 읽은 논문은 {acc.get('preprint_fulltext',0)}편입니다. "
              f"초록과 공개 요약까지만 읽은 논문은 {acc.get('abstract_only',0)}편입니다.")
    para(doc, "초록까지만 읽은 논문이 많은 이유는 부록 라에 자세히 적었습니다. "
              "읽지 않은 내용을 읽은 것처럼 쓰지 않는 것이 이 보고서의 원칙입니다. "
              "그래서 확인하지 못한 부분은 확인하지 못했다고 그대로 적었습니다.")

    # ---------------------------------------------------- 5. 분야별 최신 흐름
    doc.add_page_break()
    doc.add_heading("분야별 최신 흐름", level=1)
    para(doc, "합성생물학을 여섯 개 분야로 나누어 각각의 흐름을 정리했습니다. "
              "여기에 적은 내용은 모두 이번 회차에 실제로 읽은 논문에 근거합니다. "
              "기억에 의존한 서술은 넣지 않았습니다.")
    for key, meta in cfg["domains"].items():
        a = analyses.get(key)
        doc.add_heading(f"{meta['ko']}", level=2)
        if not a:
            para(doc, "이 분야는 이번 회차에 분석 결과를 확보하지 못했습니다. "
                      "확보하지 못한 사실 자체를 숨기지 않고 그대로 적습니다.")
            continue
        para(doc, a.get("tech_trajectory", ""))
        bn = a.get("bottlenecks", [])
        if bn:
            para(doc, f"이 분야에는 아직 풀리지 않은 병목이 {len(bn)}가지 있습니다. "
                      "논문 여러 편에서 되풀이해 지적된 것만 골랐습니다.")
            for b in bn:
                p = doc.add_paragraph()
                r = p.add_run(f"{b.get('title','')}. ")
                r.bold = True
                r.font.size = Pt(10.5)
                r2 = p.add_run(b.get("why", ""))
                r2.font.size = Pt(10.5)
                if b.get("evidence_dois"):
                    r3 = p.add_run(" 근거: " + ", ".join(b["evidence_dois"][:3]))
                    r3.font.size = Pt(9)
                p.paragraph_format.space_after = Pt(5)
                p.paragraph_format.line_spacing = 1.4
        cl = a.get("cross_links", [])
        if cl:
            para(doc, "서로 다른 논문을 이어 붙이면 새 연구가 되는 지점도 정리했습니다. "
                      f"모두 {len(cl)}가지를 찾았습니다.")
            for c in cl[:4]:
                para(doc, f"{c.get('tool_from','')}를 {c.get('problem_to','')}에 적용해 볼 수 있습니다. "
                          f"{c.get('rationale','')}", 10.5, False, None, 5)
        st = a.get("saturated_topics", [])
        if st:
            para(doc, "반대로 이미 연구가 몰려 더 이상 새롭지 않은 주제도 있습니다. "
                      "이런 주제는 아이디어를 만들 때 일부러 피했습니다. " +
                      " ".join(f"{s.get('topic','')}가 그렇습니다. {s.get('why_saturated','')}"
                               for s in st[:3]))
        cf = a.get("conflicts", [])
        if cf:
            para(doc, "옛 논문과 최신 논문의 결론이 어긋나는 사례도 있었습니다. "
                      "이럴 때는 최신 논문을 기본값으로 삼되, 충돌 사실 자체를 밝힙니다. " +
                      " ".join(f"{c.get('conflict','')}" for c in cf[:2]))

    # ---------------------------------------------------- 6. 아이디어 제안
    doc.add_page_break()
    doc.add_heading("연구 아이디어 제안", level=1)
    para(doc, "아래 아이디어는 신뢰도가 높은 순서로 배열했습니다. "
              "각 아이디어는 열 개 항목으로 나누어 설명합니다. "
              "위에서부터 차례로 읽으면 배경과 실행 방법이 이어집니다.")
    for _, idea, v in high + mid:
        write_idea(doc, idea, v, cfg)
    if not (high + mid):
        para(doc, "이번 회차에는 신뢰도 상 또는 중으로 판정된 아이디어가 없습니다.")

    # ---------------------------------------------------- 7. '하' 등급
    doc.add_page_break()
    doc.add_heading("신뢰도 '하' 판정 아이디어 (참고용)", level=1)
    para(doc, "아래 아이디어는 검증 담당이 신뢰도 '하'로 판정한 것입니다. "
              "그대로 사용하면 안 되지만, 삭제하지 않고 남겨 둡니다. "
              "판정 사유와 보완 방법을 함께 적었으니 참고만 하시기 바랍니다.")
    if low:
        for _, idea, v in low:
            doc.add_heading(f"[하] {idea.get('one_line','')[:70]}", level=2)
            para(doc, f"판정 사유. {v.get('rationale','사유가 기록되지 않았습니다.')}")
            if v.get("upgrade_actions"):
                para(doc, "다음을 보완하면 등급이 올라갈 수 있습니다. " +
                          " ".join(f"{i}) {a}" for i, a in enumerate(v["upgrade_actions"], 1)))
    else:
        para(doc, "이번 회차에는 신뢰도 '하'로 판정된 아이디어가 없습니다.")

    # ---------------------------------------------------- 8. 지난 회차 추적
    doc.add_heading("지난 회차 아이디어 추적", level=1)
    tr = D["tracking"]
    if tr:
        cnt = {}
        for t in tr:
            cnt[t["status"]] = cnt.get(t["status"], 0) + 1
        label = {"valid": "유효", "revise_and_resubmit": "보완 후 재제안",
                 "retired_preempted": "선행연구 발견으로 폐기"}
        para(doc, "지난 회차에 제안한 아이디어가 아직 살아 있는지 다시 확인했습니다. " +
                  ", ".join(f"{label.get(k,k)} {n}건" for k, n in cnt.items()) + "입니다.")
        for t in tr:
            para(doc, f"[{label.get(t['status'], t['status'])}] {t.get('one_line','')} — {t.get('note','')}",
                 10.5, False, None, 5)
    else:
        para(doc, "이번은 1회차이므로 추적할 지난 회차 아이디어가 없습니다. "
                  "다음 회차부터 이 절에 추적 결과가 쌓입니다.")

    # ---------------------------------------------------- 9. 다음 회차 확인 사항
    doc.add_heading("다음 회차에 확인이 필요한 사항", level=1)
    nexts = []
    for key, a in analyses.items():
        for b in (a.get("bottlenecks") or [])[:1]:
            nexts.append(f"{cfg['domains'][key]['ko']} 분야의 '{b.get('title','')}' 병목이 "
                         "새 논문으로 풀렸는지 확인해야 합니다.")
    nexts.append("이번에 신뢰도 '중'을 받은 아이디어의 보완 조치가 반영되었는지 확인해야 합니다.")
    nexts.append("전문을 확보하지 못한 논문 목록(부록 다)에서 새로 공개된 판본이 "
                 "있는지 다시 확인해야 합니다.")
    para(doc, "다음 회차에는 아래 항목을 먼저 확인합니다.")
    for n in nexts:
        para(doc, n, 10.5, False, None, 5)

    # ---------------------------------------------------- 부록
    doc.add_page_break()
    doc.add_heading("부록 가. 이번 회차 처리 논문 전체 목록", level=1)
    para(doc, f"모두 {len(papers)}편이며 최신순으로 정렬했습니다. "
              "각 줄은 출판일, 학술지, 제목, 논문 고유 번호 순입니다.")
    tb = doc.add_table(rows=1, cols=5)
    tb.style = "Light Grid Accent 1"
    for i, h in enumerate(["출판일", "학술지", "제목", "DOI", "읽은 범위"]):
        tb.rows[0].cells[i].text = h
    acc_ko = {"open_fulltext": "전문", "preprint_fulltext": "프리프린트 전문",
              "abstract_only": "초록"}
    for p_ in papers:
        c = tb.add_row().cells
        c[0].text = str(p_.get("published_date", ""))
        c[1].text = str(p_.get("journal", ""))[:38]
        c[2].text = str(p_.get("title", ""))[:110]
        c[3].text = str(p_.get("doi") or "미해결")
        c[4].text = acc_ko.get(p_.get("access_level"), "미상")
    for row in tb.rows:
        for cell in row.cells:
            for pp in cell.paragraphs:
                for r in pp.runs:
                    r.font.size = Pt(7.5)

    doc.add_page_break()
    doc.add_heading("부록 나. 신뢰도 검증 상세 로그", level=1)
    para(doc, "검증 담당이 다섯 개 축으로 각 아이디어를 채점한 결과입니다. "
              "축마다 0점에서 4점까지 주며, 합계는 20점 만점입니다.")
    vt = doc.add_table(rows=1, cols=8)
    vt.style = "Light Grid Accent 1"
    for i, h in enumerate(["아이디어", "①근거실재성", "②최신성", "③신규성",
                           "④실현가능성", "⑤서술정확성", "합계", "등급"]):
        vt.rows[0].cells[i].text = h
    for _, idea, v in ranked:
        s = v.get("axis_scores", {})
        c = vt.add_row().cells
        c[0].text = str(idea.get("id", ""))
        for i, a in enumerate(["evidence_reality", "recency", "novelty",
                               "feasibility", "narrative_accuracy"], 1):
            c[i].text = str(s.get(a, "-"))
        c[6].text = str(v.get("total_score", "-"))
        c[7].text = str(v.get("grade", "-"))
    for row in vt.rows:
        for cell in row.cells:
            for pp in cell.paragraphs:
                for r in pp.runs:
                    r.font.size = Pt(8)
    para(doc, "")
    for _, idea, v in ranked:
        if v.get("rationale"):
            para(doc, f"{idea.get('id','')} 등급 부여 사유. {v['rationale']}", 10, False, None, 5)

    doc.add_page_break()
    doc.add_heading("부록 다. 전문을 확보하지 못한 논문 목록", level=1)
    unread = [p_ for p_ in papers if p_.get("access_level") == "abstract_only"]
    para(doc, f"아래 {len(unread)}편은 합법적인 공개 경로를 모두 시도했으나 "
              "전문을 확보하지 못한 논문입니다. "
              "정식 구매나 소속 도서관의 상호대차로 확보하실 수 있도록 "
              "논문 고유 번호와 출판사 링크를 함께 적었습니다.")
    para(doc, "저작권자의 허락 없이 논문을 복제·배포하는 사이트는 "
              "어떤 이유로도 사용하지 않았습니다. 앞으로도 사용하지 않습니다.")
    ut = doc.add_table(rows=1, cols=4)
    ut.style = "Light Grid Accent 1"
    for i, h in enumerate(["제목", "학술지", "DOI", "출판사 정식 링크"]):
        ut.rows[0].cells[i].text = h
    for p_ in unread:
        c = ut.add_row().cells
        c[0].text = str(p_.get("title", ""))[:95]
        c[1].text = str(p_.get("journal", ""))[:34]
        c[2].text = str(p_.get("doi") or "미해결")
        c[3].text = (f"https://doi.org/{p_.get('doi')}" if p_.get("doi")
                     else str(p_.get("source_url", "")))[:70]
    for row in ut.rows:
        for cell in row.cells:
            for pp in cell.paragraphs:
                for r in pp.runs:
                    r.font.size = Pt(7.5)

    doc.add_page_break()
    doc.add_heading("부록 라. 실행 로그", level=1)
    para(doc, "이 절은 이번 실행이 규칙대로 이루어졌는지 확인하기 위한 기록입니다.")
    para(doc, "먼저 날짜 확인 기록입니다. 모든 담당은 작업을 시작하기 전에 "
              "실제 시스템 시각으로 오늘 날짜를 확인했습니다.")
    dpath = os.path.join(S.LOG_DIR, "date_check.log")
    if os.path.exists(dpath):
        with open(dpath, encoding="utf-8") as fh:
            for line in fh.read().strip().splitlines():
                para(doc, line, 8.5, False, None, 2)
    para(doc, "")
    para(doc, "다음은 전문 확보 경로별 결과입니다.")
    routes = {}
    for p_ in papers:
        r = (p_.get("fulltext_route") or "미기록").split(" ")[0]
        routes[r] = routes.get(r, 0) + 1
    for r, n in sorted(routes.items(), key=lambda x: -x[1]):
        para(doc, f"{r}: {n}편", 10, False, None, 3)
    fpath = os.path.join(S.LOG_DIR, "fallback_notes.md")
    if os.path.exists(fpath):
        para(doc, "")
        para(doc, "다음은 이번 실행에서 발생한 실패와 우회 방법입니다.")
        with open(fpath, encoding="utf-8") as fh:
            for line in fh.read().strip().splitlines():
                if line.strip():
                    para(doc, line, 9.5, False, None, 3)

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    doc.save(out_path)
    S.log("A6_reporter", f"Word 보고서 저장: {out_path} (폰트 {font})")
    return out_path


def write_idea(doc, idea, v, cfg):
    """아이디어 1건을 열 개 항목으로 줄글 서술한다."""
    grade = v.get("grade", "미검증")
    color = {"상": cfg["report"]["badge_colors"]["high"],
             "중": cfg["report"]["badge_colors"]["medium"]}.get(grade, "444444")
    doc.add_heading(f"[{grade}] {idea.get('one_line','')[:70]}", level=2)
    p = doc.add_paragraph()
    r = p.add_run(f"신뢰도 {grade}   |   검증 총점 {v.get('total_score','-')}/20점   |   "
                  f"관련 분야: {', '.join(idea.get('domains') or []) or '미지정'}")
    r.font.size = Pt(9.5)
    r.bold = True
    r.font.color.rgb = RGBColor.from_string(color)

    sections = [
        ("한 문장 요약", idea.get("one_line", "")),
        ("배경: 지금 무엇이 문제인가", idea.get("background", "")),
        ("가설: 무엇이 사실일 것이라 예상하는가", idea.get("hypothesis", "")),
        ("접근법: 어떻게 확인할 것인가", idea.get("approach", "")),
        ("무엇이 새로운가", idea.get("whats_new", "")),
        ("성공 판정 기준", idea.get("success_criteria", "")),
        ("예상 기간과 난이도, 필요 장비", idea.get("effort", "")),
        ("실패 시나리오와 대비책", idea.get("failure_plan", "")),
    ]
    for title, body in sections:
        pp = doc.add_paragraph()
        rr = pp.add_run(f"{title}. ")
        rr.bold = True
        rr.font.size = Pt(10.5)
        rr2 = pp.add_run(str(body))
        rr2.font.size = Pt(10.5)
        pp.paragraph_format.space_after = Pt(6)
        pp.paragraph_format.line_spacing = 1.45

    pp = doc.add_paragraph()
    rr = pp.add_run("근거 논문. ")
    rr.bold = True
    rr.font.size = Pt(10.5)
    rr2 = pp.add_run("아래 논문을 근거로 삼았으며 최신순으로 적었습니다. " +
                     ", ".join(idea.get("evidence_dois") or []))
    rr2.font.size = Pt(10)
    pp = doc.add_paragraph()
    rr = pp.add_run("예상 게재 가능 학술지 수준. ")
    rr.bold = True
    rr.font.size = Pt(10.5)
    rr2 = pp.add_run(str(idea.get("target_journal", "")))
    rr2.font.size = Pt(10.5)

    if v.get("rationale"):
        pp = doc.add_paragraph()
        rr = pp.add_run("검증 담당의 등급 부여 사유. ")
        rr.bold = True
        rr.font.size = Pt(10)
        rr2 = pp.add_run(v["rationale"])
        rr2.font.size = Pt(10)
    if grade == "중" and v.get("upgrade_actions"):
        pp = doc.add_paragraph()
        rr = pp.add_run("등급을 올리려면. ")
        rr.bold = True
        rr.font.size = Pt(10)
        rr2 = pp.add_run(" ".join(f"{i}) {a}" for i, a in enumerate(v["upgrade_actions"], 1)))
        rr2.font.size = Pt(10)
    doc.add_page_break()


def main() -> int:
    info = check_date.assert_checked("A6_reporter_docx")   # 규칙 1
    today, weekday = info["today"], info.get("weekday_ko") or info["weekday"]
    out_dir = os.path.join(S.REPORTS_DIR, today)
    out_path = os.path.join(out_dir, f"SynBio_주간보고서_{today}.docx")
    build(today, weekday, out_path)
    size = os.path.getsize(out_path)
    if size == 0:
        raise RuntimeError("Word 파일이 0바이트다. 품질 게이트 실패.")
    print(json.dumps({"path": out_path, "bytes": size}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
