#!/usr/bin/env python3
"""A4 아이디어 생성 에이전트의 입력 준비 및 산출물 검수.

창의적 생성 자체는 서브에이전트(A4)가 수행한다. 이 스크립트는
  --prepare : A4에게 넘길 근거 묶음(브리핑)을 만든다
  --ingest  : A4가 만든 아이디어를 규칙에 맞는지 검수하고 대장에 올린다
를 담당한다.

검수 규칙(하나라도 어기면 해당 아이디어는 반려된다):
  * 근거 논문 DOI가 1개 이상이고, 모두 papers.jsonl 에 실재해야 한다
  * 필수 10개 항목이 모두 채워져야 한다
  * 기존 ideas.jsonl 의 아이디어와 유사도가 임계값 미만이어야 한다(재탕 금지)
  * 최소 3개는 서로 다른 분야를 결합한 것이어야 한다
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from rapidfuzz import fuzz

import check_date
import sih_common as S

BRIEF_PATH = os.path.join(S.KB_DIR, "ideation_brief.json")

REQUIRED_FIELDS = [
    "one_line",            # 한 문장 요약(전문용어 없이)
    "background",          # 배경: 지금 무엇이 문제인가
    "hypothesis",          # 가설: 무엇이 사실일 것이라 예상하는가
    "approach",            # 접근법: 구체적 실험 설계
    "whats_new",           # 무엇이 새로운가
    "success_criteria",    # 성공 판정 기준(수치)
    "effort",              # 예상 소요 기간/난이도/필요 장비
    "failure_plan",        # 실패 시나리오와 대비책
    "evidence_dois",       # 근거 논문 목록(최신순)
    "target_journal",      # 예상 게재 가능 저널 수준
]


def build_brief(today: str) -> dict:
    """6개 분야 분석 결과 + 포화 주제 + 기존 아이디어를 한 묶음으로 만든다."""
    cfg = S.settings()
    analyses = {}
    adir = os.path.join(S.KB_DIR, "analysis")
    for key in cfg["domains"]:
        path = os.path.join(adir, f"{key}.json")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                analyses[key] = json.load(fh)

    papers = S.read_jsonl(S.PAPERS_PATH)
    papers.sort(key=lambda r: str(r.get("published_date") or ""), reverse=True)
    existing = S.read_jsonl(S.IDEAS_PATH)

    saturated = []
    for a in analyses.values():
        for s in a.get("saturated_topics", []):
            saturated.append({"domain": a.get("domain"), **s})

    brief = {
        "generated_at": S.utc_now(),
        "today": today,
        "mode": S.run_mode(),
        "target_idea_count": (cfg["ideation"]["bootstrap_idea_count"]
                              if S.run_mode() == "bootstrap"
                              else cfg["ideation"]["weekly_idea_count"]),
        "min_cross_domain": cfg["ideation"]["min_cross_domain"],
        "domain_analyses": analyses,
        "saturated_topics_do_not_propose": saturated,
        "existing_idea_one_liners": [i.get("one_line", "") for i in existing],
        "newest_papers": [
            {"doi": p.get("doi"), "title": p.get("title"), "journal": p.get("journal"),
             "published_date": p.get("published_date"), "domain_tags": p.get("domain_tags"),
             "key_result": p.get("key_result"), "reusable_tool": p.get("reusable_tool"),
             "unanswered_question": p.get("unanswered_question"),
             "access_level": p.get("access_level")}
            for p in papers[:180]
        ],
        "paper_count": len(papers),
    }
    with open(BRIEF_PATH, "w", encoding="utf-8") as fh:
        json.dump(brief, fh, ensure_ascii=False, indent=2)
    return brief


def validate(ideas: list[dict], today: str) -> tuple[list[dict], list[dict]]:
    """아이디어를 검수해 (통과, 반려)로 나눈다."""
    cfg = S.settings()
    thr = float(cfg["ideation"]["dedup_similarity_threshold"]) * 100
    known_dois = {S.normalize_doi(p.get("doi")) for p in S.read_jsonl(S.PAPERS_PATH)}
    known_dois.discard(None)
    existing = S.read_jsonl(S.IDEAS_PATH)
    prior_texts = [i.get("one_line", "") + " " + i.get("approach", "") for i in existing]

    passed, rejected = [], []
    for n, idea in enumerate(ideas, 1):
        problems = []
        for f in REQUIRED_FIELDS:
            if not idea.get(f):
                problems.append(f"필수 항목 누락: {f}")

        dois = [S.normalize_doi(d) for d in (idea.get("evidence_dois") or [])]
        dois = [d for d in dois if d]
        if not dois:
            problems.append("근거 논문 DOI가 없다(상상만으로 만든 아이디어 금지)")
        missing = [d for d in dois if d not in known_dois]
        if missing:
            problems.append(f"지식베이스에 없는 DOI: {', '.join(missing[:5])}")

        blob = idea.get("one_line", "") + " " + idea.get("approach", "")
        sim = max([fuzz.token_set_ratio(blob, t) for t in prior_texts], default=0)
        if sim >= thr:
            problems.append(f"기존 아이디어와 유사도 {sim}점(임계 {thr:.0f}) — 재탕 금지 규칙 위반")

        idea["id"] = idea.get("id") or f"IDEA-{today}-{n:02d}"
        idea["created_at"] = S.utc_now()
        idea["source_date"] = today
        idea["max_similarity_to_prior"] = sim
        idea["evidence_dois"] = dois
        idea["cross_domain"] = len(set(idea.get("domains") or [])) >= 2

        if problems:
            idea["rejection_reasons"] = problems
            rejected.append(idea)
        else:
            passed.append(idea)

    cross = sum(1 for i in passed if i["cross_domain"])
    if cross < int(cfg["ideation"]["min_cross_domain"]):
        S.log("A4_ideator",
              f"경고: 분야 결합형 아이디어가 {cross}개로 최소 기준"
              f"({cfg['ideation']['min_cross_domain']}개)에 미달한다. A4 재실행이 필요하다.")
    return passed, rejected


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prepare", action="store_true")
    ap.add_argument("--ingest", metavar="JSON_FILE")
    args = ap.parse_args()

    info = check_date.assert_checked("A4_ideator")   # 규칙 1
    today = info["today"]

    if args.prepare:
        brief = build_brief(today)
        out = {"brief": BRIEF_PATH, "papers": brief["paper_count"],
               "domains_analyzed": len(brief["domain_analyses"]),
               "saturated_topics": len(brief["saturated_topics_do_not_propose"]),
               "target": brief["target_idea_count"]}
        S.log("A4_ideator", json.dumps(out, ensure_ascii=False))
        print(json.dumps(out, ensure_ascii=False))
        return 0

    if args.ingest:
        with open(args.ingest, encoding="utf-8") as fh:
            payload = json.load(fh)
        ideas = payload["ideas"] if isinstance(payload, dict) else payload
        passed, rejected = validate(ideas, today)
        S.append_jsonl(S.IDEAS_PATH, passed)
        with open(os.path.join(S.KB_DIR, "ideas_rejected.json"), "w", encoding="utf-8") as fh:
            json.dump(rejected, fh, ensure_ascii=False, indent=2)
        out = {"submitted": len(ideas), "accepted": len(passed), "rejected": len(rejected),
               "cross_domain": sum(1 for i in passed if i["cross_domain"])}
        S.log("A4_ideator", json.dumps(out, ensure_ascii=False))
        print(json.dumps(out, ensure_ascii=False))
        return 0 if passed else 1

    ap.error("--prepare 또는 --ingest 중 하나를 지정해야 한다")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
