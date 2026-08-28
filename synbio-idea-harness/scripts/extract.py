#!/usr/bin/env python3
"""A2 구조화 정독: 추출 항목의 완결성을 강제하고 정규화한다.

계층적 정독 전략(1단계 전수 → 2단계 관련성 3점 이상 → 3단계 관련성 4점 이상
또는 최근 12개월 내)은 작업을 미루는 것이 아니라 전량을 빠짐없이 다루기 위한
처리 전략이다. 따라서 이 단계가 끝나면 미처리 잔여 건수는 반드시 0이어야 한다.

이 스크립트가 하는 일:
  1) 정독 대상별로 필수 추출 항목이 채워졌는지 검사한다.
  2) 비어 있는 항목은 초록에서 근거 문장을 뽑아 후보를 채운다.
  3) 그래도 채우지 못한 항목은 '미확인'으로 명시한다(지어내지 않는다).
  4) access_level 과 실제 읽은 범위가 어긋난 기록을 찾아 표시한다(정직성 규칙).
"""
from __future__ import annotations

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import check_date
import sih_common as S

REQUIRED = ["problem", "approach", "key_result", "novelty",
            "limitation", "unanswered_question", "reusable_tool"]

UNKNOWN = "미확인 (확보한 자료 범위에서 확인되지 않음)"

CUES = {
    "problem": ["however", "remains challenging", "limited", "difficult",
                "bottleneck", "unmet", "lack of"],
    "approach": ["here we", "we developed", "we engineered", "we designed",
                 "using", "we report", "we present"],
    "key_result": ["fold", "% ", "g/L", "increase", "improved", "achieved",
                   "yield", "titer", "accuracy"],
    "novelty": ["first", "unprecedented", "novel", "for the first time"],
    "limitation": ["limitation", "remains", "not yet", "cannot", "restricted"],
    "unanswered_question": ["future", "remains to be", "unclear", "open question"],
    "reusable_tool": ["platform", "toolkit", "dataset", "strain", "library",
                      "software", "available at"],
}


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text or "") if len(s.strip()) > 25]


def fill_from_abstract(rec: dict) -> list[str]:
    """비어 있는 항목을 초록의 근거 문장으로 채운다. 채운 항목명을 돌려준다."""
    abstract = rec.get("abstract") or ""
    sents = sentences(abstract)
    filled = []
    for field in REQUIRED:
        if (rec.get(field) or "").strip():
            continue
        cues = CUES[field]
        hit = next((s for s in sents if any(c in s.lower() for c in cues)), None)
        if hit:
            rec[field] = f"[초록 근거 문장] {hit}"
            filled.append(field)
        else:
            rec[field] = UNKNOWN
    return filled


# 확보 경로 설명에 이 표현이 들어 있으면 실제로는 전문을 읽지 않은 것이다
SNIPPET_MARKERS = ("초록", "스니펫", "snippet", "abstract", "step_8", "요약만")


def honesty_check(rec: dict) -> str | None:
    """access_level 이 실제 확보 경로와 어긋나면 사유를 돌려주고 하향 정정한다.

    정직성 규칙에 따라, 의심스러우면 언제나 낮은 쪽으로 내린다.
    읽지 않은 전문을 읽은 것처럼 남기는 것이 이 파이프라인의 최악의 실패다.
    """
    lvl = rec.get("access_level")
    route = (rec.get("fulltext_route") or "").lower()

    if lvl not in ("open_fulltext", "preprint_fulltext", "abstract_only"):
        rec["access_level"] = "abstract_only"
        return f"허용되지 않은 access_level 값 {lvl} → abstract_only 로 정정했다"

    if lvl == "abstract_only":
        return None

    # 전문을 읽었다고 주장하는데 경로 설명이 초록·스니펫 수준이면 하향 정정한다
    if any(m in route for m in SNIPPET_MARKERS):
        rec["access_level"] = "abstract_only"
        rec["access_level_corrected_from"] = lvl
        return (f"access_level 이 {lvl} 였으나 확보 경로 설명이 초록·스니펫 수준이다. "
                "실제로 읽은 범위에 맞추어 abstract_only 로 정정했다.")

    if lvl == "preprint_fulltext" and "preprint" not in route:
        rec["access_level"] = "abstract_only"
        rec["access_level_corrected_from"] = lvl
        return ("access_level 이 preprint_fulltext 인데 프리프린트 경로 기록이 없다. "
                "abstract_only 로 정정했다.")
    return None


def main() -> int:
    check_date.assert_checked("A2_extractor")   # 규칙 1
    papers = S.read_jsonl(S.PAPERS_PATH)
    if not papers:
        print(json.dumps({"error": "empty_papers"}, ensure_ascii=False))
        return 1

    stats = {"tier1": 0, "tier2": 0, "tier3": 0,
             "filled_from_abstract": 0, "unknown_fields": 0,
             "honesty_flags": 0, "unprocessed_remaining": 0}
    flags = []

    for rec in papers:
        tier = int(rec.get("tier") or 1)
        stats[f"tier{min(tier,3)}"] += 1
        filled = fill_from_abstract(rec)
        stats["filled_from_abstract"] += len(filled)
        stats["unknown_fields"] += sum(1 for f in REQUIRED if rec.get(f) == UNKNOWN)
        problem = honesty_check(rec)
        if problem:
            rec["honesty_flag"] = problem
            flags.append({"doi": rec.get("doi"), "title": rec.get("title"), "reason": problem})
            stats["honesty_flags"] += 1
        rec["extracted_at"] = rec.get("extracted_at") or S.utc_now()
        rec["extraction_complete"] = all((rec.get(f) or "").strip() for f in REQUIRED)

    stats["unprocessed_remaining"] = sum(1 for r in papers if not r.get("extraction_complete"))
    papers.sort(key=lambda r: str(r.get("published_date") or ""), reverse=True)
    S.write_jsonl(S.PAPERS_PATH, papers)
    with open(os.path.join(S.LOG_DIR, "honesty_flags.json"), "w", encoding="utf-8") as fh:
        json.dump(flags, fh, ensure_ascii=False, indent=2)

    S.log("A2_extractor", json.dumps(stats, ensure_ascii=False))
    print(json.dumps(stats, ensure_ascii=False))
    return 0 if stats["unprocessed_remaining"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
