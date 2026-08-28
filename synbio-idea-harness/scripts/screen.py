#!/usr/bin/env python3
"""A2 1단계 선별: 전수(100%) 처리.

제목·초록·키워드를 읽고 합성생물학 관련성 점수(0~5)와 분야 태그를 부여한다.
관련성 2점 미만은 제외 사유를 기록하고 보관한다(삭제하지 않는다).
미처리 잔여 건수는 반드시 0이어야 한다.
"""
from __future__ import annotations

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import check_date
import sih_common as S

EXCLUDED_PATH = os.path.join(S.KB_DIR, "screened_out.jsonl")


def score_paper(rec: dict, kw: dict) -> tuple[int, list[str], list[str]]:
    """관련성 점수(0~5), 분야 태그, 적중 키워드를 돌려준다."""
    blob = " ".join([
        rec.get("title") or "", rec.get("abstract") or "",
        " ".join(rec.get("domain_tags") or []),
    ]).lower()

    hits: list[str] = []
    raw = 0
    for k in kw["core"]:
        if k["en"].lower() in blob:
            raw += 3
            hits.append(k["en"])
    for k in kw["supporting"]:
        if k["en"].lower() in blob:
            raw += 1
            hits.append(k["en"])
    for k in kw["exclude"]:
        if k["en"].lower() in blob:
            raw -= 2

    # 원점수를 0~5 로 눌러 담는다
    if raw <= 0:
        score = 0
    elif raw <= 1:
        score = 1
    elif raw <= 3:
        score = 2
    elif raw <= 5:
        score = 3
    elif raw <= 9:
        score = 4
    else:
        score = 5

    tags = []
    for domain, terms in kw["domain_map"].items():
        if any(t.lower() in blob for t in terms):
            tags.append(domain)
    return score, tags, sorted(set(hits))


def assign_tier(rec: dict, score: int, today: str, cfg: dict) -> int:
    """2단계/3단계 정독 대상을 판정한다."""
    sc = cfg["screening"]
    recent_months = int(sc["tier3_recent_months"])
    pd = (rec.get("published_date") or "")[:7]
    is_recent = False
    if re.match(r"^\d{4}-\d{2}$", pd):
        y, m = (int(x) for x in pd.split("-"))
        ty, tm = int(today[:4]), int(today[5:7])
        is_recent = (ty - y) * 12 + (tm - m) <= recent_months
    if score >= int(sc["tier3_min_relevance"]) or (is_recent and score >= int(sc["tier2_min_relevance"])):
        return 3
    if score >= int(sc["tier2_min_relevance"]):
        return 2
    return 1


def main() -> int:
    info = check_date.assert_checked("A2_screener")   # 규칙 1
    today = info["today"]
    cfg = S.settings()
    kw = S.keywords()

    papers = S.read_jsonl(S.PAPERS_PATH)
    if not papers:
        S.log("A2_screener", "papers.jsonl 이 비어 있다. 수집 단계를 먼저 실행해야 한다.")
        print(json.dumps({"error": "empty_papers"}, ensure_ascii=False))
        return 1

    kept, dropped = [], []
    for rec in papers:
        # 이미 분야 에이전트가 점수를 매긴 항목은 그 값을 존중하되, 태그는 보강한다
        score, tags, hits = score_paper(rec, kw)
        if int(rec.get("relevance_score") or 0) > 0:
            score = max(score, int(rec["relevance_score"]))
        rec["relevance_score"] = score
        rec["domain_tags"] = sorted(set((rec.get("domain_tags") or []) + tags))
        rec["keyword_hits"] = hits
        rec["tier"] = max(int(rec.get("tier") or 1), assign_tier(rec, score, today, cfg))
        rec["screened_at"] = S.utc_now()
        if score < 2:
            rec["exclusion_reason"] = (
                f"관련성 {score}점(2점 미만). 적중 키워드: {', '.join(hits) or '없음'}. "
                "합성생물학 범위와의 연결이 확인되지 않아 정독 대상에서 제외한다."
            )
            dropped.append(rec)
        else:
            kept.append(rec)

    kept.sort(key=lambda r: str(r.get("published_date") or ""), reverse=True)
    S.write_jsonl(S.PAPERS_PATH, kept)
    S.write_jsonl(EXCLUDED_PATH, dropped)

    unprocessed = [r for r in kept + dropped if "screened_at" not in r]
    dist = {}
    for r in kept:
        dist[r["tier"]] = dist.get(r["tier"], 0) + 1
    summary = {
        "screened_total": len(papers),
        "kept": len(kept),
        "excluded": len(dropped),
        "unprocessed_remaining": len(unprocessed),   # 반드시 0
        "tier_distribution": dist,
    }
    S.log("A2_screener", json.dumps(summary, ensure_ascii=False))
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if len(unprocessed) == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
