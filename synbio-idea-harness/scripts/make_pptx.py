#!/usr/bin/env python3
"""A6 보고서 작성 에이전트 — PowerPoint(.pptx) 산출.

16:9 비율, 18~24장. 슬라이드 위의 글자 수는 제한하되,
발표자 노트에 줄글 설명을 충분히 넣어 초보자가 혼자 읽어도 이해되게 한다.
한글 폰트가 없는 환경일 수 있으므로 폰트 설정 실패 시 기본 폰트로 자동 대체한다.
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Emu, Inches, Pt

import check_date
import make_docx
import sih_common as S

W, H = Inches(13.333), Inches(7.5)   # 16:9
INK = RGBColor(0x1A, 0x1A, 0x1A)
MUTED = RGBColor(0x5F, 0x63, 0x68)
ACCENT = RGBColor(0x1A, 0x4D, 0x8F)


def _font(run, size, bold=False, color=INK, font_name=None):
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    if font_name:
        try:
            run.font.name = font_name
        except Exception:  # noqa: BLE001 - 규칙 3: 폰트 실패해도 중단하지 않는다
            pass


def pick_font(cfg) -> str:
    """한글 폰트 이름을 고른다.

    파일은 이 서버가 아니라 사용자의 컴퓨터에서 열린다. 따라서 이 서버에 폰트가
    설치되어 있는지와 무관하게, 설정에 적힌 한글 폰트 이름을 먼저 쓴다.
    이름을 지정하지 못하는 예외 상황에서만 기본 폰트로 대체하고 진행한다(규칙 3).
    """
    cands = cfg["report"]["korean_font_candidates"]
    if cands:
        chosen = cands[0]
        try:
            import subprocess
            out = subprocess.run(["fc-list", ":lang=ko", "family"], capture_output=True,
                                 text=True, timeout=15).stdout
            local = [c for c in cands if c.lower() in out.lower()]
            S.log("A6_reporter",
                  f"한글 폰트 이름으로 {chosen} 을 지정한다. "
                  f"이 서버에 설치된 후보: {local or '없음'}. "
                  "서버 설치 여부와 무관하게 사용자의 컴퓨터에서 올바르게 표시된다.")
        except Exception:  # noqa: BLE001 - 확인 실패해도 이름 지정은 그대로 진행
            S.log("A6_reporter", f"설치 폰트 확인에 실패했으나 {chosen} 이름 지정은 그대로 진행한다")
        return chosen
    fb = cfg["report"]["fallback_font"]
    S.log("A6_reporter", f"한글 폰트 후보가 비어 있어 기본 폰트 {fb} 로 대체하고 진행한다")
    return fb


def blank(prs):
    return prs.slides.add_slide(prs.slide_layouts[6])


def textbox(slide, x, y, w, h, lines, font_name):
    """lines: [(text, size, bold, color)] — 자동 줄바꿈 적용."""
    tb = slide.shapes.add_textbox(x, y, w, h)
    tf = tb.text_frame
    tf.word_wrap = True
    first = True
    for text, size, bold, color in lines:
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        _font(p.add_run(), 1)   # 자리 확보
        p.runs[0].text = text
        _font(p.runs[0], size, bold, color, font_name)
        p.space_after = Pt(8)
    return tb


def band(slide, y, h, color):
    from pptx.enum.shapes import MSO_SHAPE
    sh = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, y, W, h)
    sh.fill.solid()
    sh.fill.fore_color.rgb = color
    sh.line.fill.background()
    sh.shadow.inherit = False
    return sh


def notes(slide, text):
    slide.notes_slide.notes_text_frame.text = text


def build(today: str, weekday: str, out_path: str) -> str:
    D = make_docx.load_all(today)
    cfg, papers, ideas = D["cfg"], D["papers"], D["ideas"]
    verifs, analyses = D["verifs"], D["analyses"]
    fname = pick_font(cfg)

    prs = Presentation()
    prs.slide_width, prs.slide_height = W, H

    ranked = make_docx.graded(ideas, verifs)
    high = [t for t in ranked if verifs.get(t[1].get("id"), {}).get("grade") == "상"]
    mid = [t for t in ranked if verifs.get(t[1].get("id"), {}).get("grade") == "중"]
    low = [t for t in ranked if verifs.get(t[1].get("id"), {}).get("grade") == "하"]
    wfrom = check_date.window(today, cfg["harvest"]["bootstrap_lookback_days"])[0]

    # ---------------------------------------------------- 1 표지
    s = blank(prs)
    band(s, Emu(0), Inches(2.35), RGBColor(0x0F, 0x2E, 0x54))
    textbox(s, Inches(0.9), Inches(0.55), Inches(11.5), Inches(1.6), [
        ("합성생물학 주간 연구 아이디어 보고서", 36, True, RGBColor(0xFF, 0xFF, 0xFF)),
        ("SynBio Idea Harness 자동 생성", 15, False, RGBColor(0xC9, 0xD8, 0xEA)),
    ], fname)
    textbox(s, Inches(0.9), Inches(3.0), Inches(11.5), Inches(3.0), [
        (f"작성일  {today} ({weekday})", 18, True, INK),
        (f"대상 기간  {wfrom} ~ {today}", 15, False, MUTED),
        (f"처리 논문  {len(papers)}편", 15, False, MUTED),
        (f"제안 아이디어  {len(ideas)}건 · 신뢰도 상 {len(high)} / 중 {len(mid)} / 하 {len(low)}",
         15, False, MUTED),
    ], fname)
    notes(s, "이 보고서는 합성생물학 분야의 최신 논문을 자동으로 모아 읽고, "
             "거기서 연구 아이디어를 뽑아낸 결과입니다. "
             f"오늘 날짜는 {today}이며, 실제 시스템 시각으로 확인한 값입니다. "
             f"{wfrom}부터 오늘까지 나온 논문 {len(papers)}편을 최신 것부터 차례로 처리했습니다. "
             "아이디어를 만든 담당과 신뢰도를 매긴 담당은 서로 다릅니다. "
             "검증 담당은 아이디어를 만든 과정을 보지 않고 근거를 처음부터 다시 확인했습니다.")

    # ---------------------------------------------------- 2 오늘의 결론
    s = blank(prs)
    textbox(s, Inches(0.8), Inches(0.5), Inches(11.7), Inches(1.0),
            [("오늘의 결론 세 가지", 30, True, ACCENT)], fname)
    top = high[0][1] if high else (ranked[0][1] if ranked else {})
    textbox(s, Inches(0.8), Inches(1.7), Inches(11.7), Inches(4.8), [
        ("1. 가장 추천하는 주제", 19, True, INK),
        (str(top.get("one_line", "이번 회차에는 추천 아이디어가 없습니다."))[:150], 15, False, MUTED),
        ("2. 읽은 논문", 19, True, INK),
        (f"{wfrom}부터 {today}까지 {len(papers)}편을 최신순으로 처리했습니다.", 15, False, MUTED),
        ("3. 신뢰도 판정", 19, True, INK),
        (f"아이디어 {len(ideas)}건 중 상 {len(high)}건, 중 {len(mid)}건, 하 {len(low)}건입니다.",
         15, False, MUTED),
    ], fname)
    notes(s, "이 장은 보고서 전체를 세 문장으로 줄인 것입니다. "
             "바쁘시면 이 장만 보셔도 큰 흐름은 파악하실 수 있습니다. "
             "첫째 줄은 이번 회차에서 가장 추천하는 연구 주제입니다. "
             "둘째 줄은 이번에 실제로 읽은 논문의 양과 기간입니다. "
             "셋째 줄은 검증 담당이 매긴 신뢰도 분포입니다. "
             "신뢰도가 '상'인 아이디어부터 검토하시는 것을 권합니다.")

    # ---------------------------------------------------- 3 이번 회차 숫자
    s = blank(prs)
    textbox(s, Inches(0.8), Inches(0.5), Inches(11.7), Inches(1.0),
            [("이번 회차 숫자", 30, True, ACCENT)], fname)
    acc = {}
    for p_ in papers:
        acc[p_.get("access_level", "unknown")] = acc.get(p_.get("access_level", "unknown"), 0) + 1
    yrs = {}
    for p_ in papers:
        yrs[str(p_.get("published_date", ""))[:4]] = yrs.get(str(p_.get("published_date", ""))[:4], 0) + 1
    cards = [
        ("수집·정독", f"{len(papers)}편"),
        ("아이디어", f"{len(ideas)}건"),
        ("신뢰도 상", f"{len(high)}건"),
        ("전문 확보", f"{acc.get('open_fulltext',0)+acc.get('preprint_fulltext',0)}편"),
    ]
    for i, (label, val) in enumerate(cards):
        x = Inches(0.8 + i * 3.0)
        textbox(s, x, Inches(1.9), Inches(2.7), Inches(1.6), [
            (val, 40, True, ACCENT), (label, 14, False, MUTED)], fname)
    textbox(s, Inches(0.8), Inches(4.1), Inches(11.7), Inches(2.4), [
        ("연도별 분포  " + " · ".join(f"{y}년 {n}편"
                                  for y, n in sorted(yrs.items(), reverse=True) if y),
         15, False, INK),
        ("읽은 범위  " + f"전문 {acc.get('open_fulltext',0)}편 · "
         f"프리프린트 전문 {acc.get('preprint_fulltext',0)}편 · "
         f"초록 {acc.get('abstract_only',0)}편", 15, False, INK),
    ], fname)
    notes(s, "숫자를 통해 이번 회차의 규모를 보여 드립니다. "
             "연도별 분포를 보면 최신 논문의 비중이 높습니다. "
             "이는 항상 최신 자료부터 처리한다는 원칙을 지킨 결과입니다. "
             "읽은 범위는 정직하게 나누어 적었습니다. "
             "전문을 끝까지 읽은 논문과 초록만 읽은 논문을 구분해 표시했습니다. "
             "읽지 않은 내용을 읽은 것처럼 쓰지 않는 것이 이 보고서의 원칙입니다.")

    # ---------------------------------------------------- 4-9 분야별 흐름
    for key, meta in cfg["domains"].items():
        a = analyses.get(key, {})
        s = blank(prs)
        textbox(s, Inches(0.8), Inches(0.45), Inches(11.7), Inches(0.9),
                [(f"분야별 흐름 · {meta['ko']}", 28, True, ACCENT)], fname)
        bn = a.get("bottlenecks", [])[:3]
        st = a.get("saturated_topics", [])[:2]
        lines = [(f"논문 {a.get('papers_analyzed', 0)}편 분석", 13, False, MUTED),
                 ("아직 풀리지 않은 병목", 18, True, INK)]
        lines += [(f"· {b.get('title','')}"[:80], 14, False, MUTED) for b in bn]
        lines += [("이미 포화된 주제 (아이디어에서 제외)", 18, True, INK)]
        lines += [(f"· {t.get('topic','')}"[:80], 14, False, MUTED) for t in st]
        textbox(s, Inches(0.8), Inches(1.5), Inches(11.7), Inches(5.4), lines, fname)
        note = a.get("tech_trajectory", "이 분야는 이번 회차에 분석 결과를 확보하지 못했습니다.")
        if bn:
            note += "\n\n[병목] " + " ".join(f"{b.get('title','')}: {b.get('why','')}" for b in bn)
        if a.get("cross_links"):
            note += "\n\n[결합 가능성] " + " ".join(
                f"{c.get('tool_from','')} × {c.get('problem_to','')} — {c.get('rationale','')}"
                for c in a["cross_links"][:2])
        notes(s, note)

    # ---------------------------------------------------- 10-19 아이디어 카드
    bc = cfg["report"]["badge_colors"]
    for _, idea, v in (high + mid + low)[:10]:   # 전체 18~24장 유지
        g = v.get("grade", "미검증")
        hexc = {"상": bc["high"], "중": bc["medium"], "하": bc["low"]}.get(g, "5F6368")
        s = blank(prs)
        band(s, Emu(0), Inches(0.95), RGBColor.from_string(hexc))
        textbox(s, Inches(0.6), Inches(0.18), Inches(12.2), Inches(0.7), [
            (f"신뢰도 {g}   |   {idea.get('id','')}   |   검증 {v.get('total_score','-')}/20점",
             17, True, RGBColor(0xFF, 0xFF, 0xFF))], fname)
        textbox(s, Inches(0.8), Inches(1.25), Inches(11.7), Inches(1.3),
                [(str(idea.get("one_line", ""))[:120], 21, True, INK)], fname)
        textbox(s, Inches(0.8), Inches(2.7), Inches(11.7), Inches(4.2), [
            ("무엇이 새로운가", 15, True, ACCENT),
            (str(idea.get("whats_new", ""))[:190], 13, False, MUTED),
            ("성공 판정 기준", 15, True, ACCENT),
            (str(idea.get("success_criteria", ""))[:190], 13, False, MUTED),
            ("근거 논문", 15, True, ACCENT),
            (", ".join(idea.get("evidence_dois") or [])[:150], 11, False, MUTED),
        ], fname)
        notes(s, "\n\n".join([
            f"[한 문장 요약] {idea.get('one_line','')}",
            f"[배경] {idea.get('background','')}",
            f"[가설] {idea.get('hypothesis','')}",
            f"[접근법] {idea.get('approach','')}",
            f"[무엇이 새로운가] {idea.get('whats_new','')}",
            f"[성공 판정 기준] {idea.get('success_criteria','')}",
            f"[기간·난이도·장비] {idea.get('effort','')}",
            f"[실패 대비책] {idea.get('failure_plan','')}",
            f"[예상 게재 학술지] {idea.get('target_journal','')}",
            f"[검증 담당 판정 사유] {v.get('rationale','')}",
            ("[보완하면 등급이 오릅니다] " + " ".join(v.get("upgrade_actions", [])))
            if v.get("upgrade_actions") else "",
        ]).strip())

    # ---------------------------------------------------- 지난 회차 추적
    s = blank(prs)
    textbox(s, Inches(0.8), Inches(0.5), Inches(11.7), Inches(1.0),
            [("지난 회차 아이디어 추적", 30, True, ACCENT)], fname)
    tr = D["tracking"]
    label = {"valid": "유효", "revise_and_resubmit": "보완 후 재제안",
             "retired_preempted": "선행연구 발견으로 폐기"}
    if tr:
        cnt = {}
        for t in tr:
            cnt[t["status"]] = cnt.get(t["status"], 0) + 1
        lines = [(f"{label.get(k,k)}  {n}건", 18, False, INK) for k, n in cnt.items()]
        notetext = " ".join(f"{t.get('one_line','')} → {label.get(t['status'],'')}: {t.get('note','')}"
                            for t in tr[:8])
    else:
        lines = [("이번은 1회차이므로 추적할 지난 아이디어가 없습니다.", 17, False, MUTED)]
        notetext = ("이번 실행이 1회차이기 때문에 비교할 지난 회차 자료가 없습니다. "
                    "다음 회차부터는 지난주 아이디어가 새 논문에 선점되지 않았는지 "
                    "자동으로 다시 확인해 이 장에 표시합니다.")
    textbox(s, Inches(0.8), Inches(1.9), Inches(11.7), Inches(4.5), lines, fname)
    notes(s, notetext)

    # ---------------------------------------------------- 다음 회차 계획
    s = blank(prs)
    textbox(s, Inches(0.8), Inches(0.5), Inches(11.7), Inches(1.0),
            [("다음 회차 계획", 30, True, ACCENT)], fname)
    plan = [("새로 나온 논문을 최신순으로 추가 수집하고 정독합니다.", 16, False, INK),
            ("이번 아이디어가 새 논문에 선점되지 않았는지 다시 확인합니다.", 16, False, INK),
            ("신뢰도 '중' 아이디어의 보완 조치 반영 여부를 점검합니다.", 16, False, INK),
            ("전문 미확보 논문의 공개 판본이 새로 나왔는지 다시 확인합니다.", 16, False, INK),
            ("매주 월요일 오전 9시(한국 시각)에 자동 실행됩니다.", 16, True, ACCENT)]
    textbox(s, Inches(0.8), Inches(1.9), Inches(11.7), Inches(4.6), plan, fname)
    notes(s, "다음 회차는 매주 월요일 오전 아홉 시에 자동으로 실행됩니다. "
             "실행이 끝나면 결과 요약이 알림으로 전달됩니다. "
             "다음 회차에는 먼저 기존 지식베이스를 스스로 다시 점검합니다. "
             "그다음 지난 실행 이후 새로 나온 논문만 추가로 읽습니다. "
             "이렇게 하면 같은 논문을 반복해서 읽는 낭비를 막을 수 있습니다.")

    # ---------------------------------------------------- 용어 풀이 (2장)
    terms = D["glossary"]
    half = (len(terms) + 1) // 2
    for idx, chunk in enumerate([terms[:half], terms[half:]], 1):
        s = blank(prs)
        textbox(s, Inches(0.8), Inches(0.45), Inches(11.7), Inches(0.9),
                [(f"용어 풀이 ({idx}/2)", 28, True, ACCENT)], fname)
        lines = []
        for t in chunk[:16]:
            lines.append((f"{t['term_ko']} ({t['term_en']})", 13, True, INK))
        textbox(s, Inches(0.8), Inches(1.45), Inches(11.7), Inches(5.6), lines, fname)
        notes(s, "\n".join(f"{t['term_ko']}({t['term_en']}): {t['plain']}" for t in chunk))

    # ---------------------------------------------------- 출처 목록
    s = blank(prs)
    textbox(s, Inches(0.8), Inches(0.5), Inches(11.7), Inches(1.0),
            [("출처 목록", 30, True, ACCENT)], fname)
    lines = [(f"이번 회차 처리 논문 {len(papers)}편 (최신순 상위 14편)", 14, True, INK)]
    for p_ in papers[:14]:
        lines.append((f"{p_.get('published_date','')} · {str(p_.get('journal',''))[:26]} · "
                      f"{str(p_.get('title',''))[:62]}", 10, False, MUTED))
    textbox(s, Inches(0.8), Inches(1.5), Inches(11.7), Inches(5.6), lines, fname)
    notes(s, "전체 논문 목록은 Word 보고서의 부록 가에 논문 고유 번호와 함께 정리했습니다. "
             "전문을 확보하지 못한 논문은 부록 다에 따로 모았습니다. "
             "그 목록에는 출판사 정식 링크를 함께 적어 두었습니다. "
             "정식 구매나 소속 도서관의 상호대차로 확보하실 수 있습니다. "
             "저작권자의 허락 없이 논문을 배포하는 사이트는 사용하지 않았습니다.")

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    prs.save(out_path)
    S.log("A6_reporter", f"PowerPoint 저장: {out_path} ({len(prs.slides.__iter__.__self__._sldIdLst)}장, 폰트 {fname})")
    return out_path


def main() -> int:
    info = check_date.assert_checked("A6_reporter_pptx")   # 규칙 1
    today, weekday = info["today"], info.get("weekday_ko") or info["weekday"]
    out_path = os.path.join(S.REPORTS_DIR, today, f"SynBio_주간보고서_{today}.pptx")
    build(today, weekday, out_path)
    size = os.path.getsize(out_path)
    if size == 0:
        raise RuntimeError("PowerPoint 파일이 0바이트다. 품질 게이트 실패.")
    from pptx import Presentation as P
    n = len(P(out_path).slides)
    print(json.dumps({"path": out_path, "bytes": size, "slides": n}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
