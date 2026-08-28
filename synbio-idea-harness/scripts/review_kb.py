#!/usr/bin/env python3
"""주간 자체 재검토 (모드 B의 2단계).

새 논문을 읽기 전에 기존 지식베이스를 먼저 스스로 점검한다.
  1) 지난 회차 아이디어가 여전히 유효한지 재확인한다.
     새로 들어온 논문 중 아이디어와 매우 유사한 것이 있으면
     '선행연구 발견으로 폐기' 후보로 표시한다.
  2) 분야별 동향 스냅샷을 최신 상태로 갱신한다.
  3) 중복 항목과 형식 오류 항목을 정리한다.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from rapidfuzz import fuzz

import check_date
import sih_common as S

PREEMPTION_THRESHOLD = 78   # 아이디어와 신규 논문의 유사도가 이 값 이상이면 선점 의심


def idea_text(idea: dict) -> str:
    return " ".join([
        idea.get("one_line", ""), idea.get("hypothesis", ""), idea.get("approach", ""),
    ])


def check_preemption(ideas: list[dict], papers: list[dict], since: str) -> list[dict]:
    """지난 실행 이후 나온 논문이 기존 아이디어를 선점했는지 확인한다."""
    newer = [p for p in papers if str(p.get("published_date") or "") >= since]
    results = []
    for idea in ideas:
        blob = idea_text(idea)
        best, best_paper = 0, None
        for p in newer:
            score = fuzz.token_set_ratio(blob, f"{p.get('title','')} {p.get('novelty','')}")
            if score > best:
                best, best_paper = score, p
        status = "valid"
        note = "새로 나온 논문 중 이 아이디어를 선점한 것이 확인되지 않았다."
        if best >= PREEMPTION_THRESHOLD:
            status = "retired_preempted"
            note = (f"유사도 {best}점의 신규 논문이 확인되었다: "
                    f"{(best_paper or {}).get('title','')} "
                    f"(DOI {(best_paper or {}).get('doi')}). "
                    "선행연구로 선점되었을 가능성이 높아 폐기 후보로 분류한다.")
        elif 60 <= best < PREEMPTION_THRESHOLD:
            status = "revise_and_resubmit"
            note = (f"유사도 {best}점의 인접 논문이 나왔다: "
                    f"{(best_paper or {}).get('title','')}. "
                    "차별점을 보완한 뒤 다시 제안하는 것이 좋다.")
        results.append({
            "idea_id": idea.get("id"), "one_line": idea.get("one_line", ""),
            "status": status, "similarity": best,
            "closest_paper_doi": (best_paper or {}).get("doi"),
            "note": note, "checked_at": S.utc_now(),
        })
    return results


def refresh_trends(papers: list[dict], today: str) -> list[dict]:
    """분야별 동향 스냅샷을 오늘 날짜 기준으로 다시 만든다."""
    cfg = S.settings()
    snaps = []
    for key, meta in cfg["domains"].items():
        subset = [p for p in papers if key in (p.get("domain_tags") or [])]
        subset.sort(key=lambda r: str(r.get("published_date") or ""), reverse=True)
        recent = subset[:15]
        snaps.append({
            "snapshot_date": today, "domain": key, "domain_ko": meta["ko"],
            "paper_count": len(subset),
            "newest_paper": (subset[0].get("title") if subset else None),
            "newest_date": (subset[0].get("published_date") if subset else None),
            "recent_dois": [p.get("doi") for p in recent if p.get("doi")],
            "access_mix": {
                lvl: sum(1 for p in subset if p.get("access_level") == lvl)
                for lvl in ("open_fulltext", "preprint_fulltext", "abstract_only")
            },
        })
    return snaps


def clean_duplicates(papers: list[dict]) -> tuple[list[dict], int]:
    seen, out, removed = set(), [], 0
    for p in papers:
        k = S.dedup_key(p)
        if k in seen:
            removed += 1
            continue
        seen.add(k)
        out.append(p)
    return out, removed


def main() -> int:
    info = check_date.assert_checked("A0_review_kb")   # 규칙 1
    today = info["today"]
    state = S.load_state() or {}
    since = state.get("last_run_date", "1900-01-01")

    papers = S.read_jsonl(S.PAPERS_PATH)
    ideas = S.read_jsonl(S.IDEAS_PATH)

    papers, removed = clean_duplicates(papers)
    papers.sort(key=lambda r: str(r.get("published_date") or ""), reverse=True)
    S.write_jsonl(S.PAPERS_PATH, papers)

    tracking = check_preemption(ideas, papers, since)
    with open(os.path.join(S.KB_DIR, "idea_tracking.json"), "w", encoding="utf-8") as fh:
        json.dump(tracking, fh, ensure_ascii=False, indent=2)

    snaps = refresh_trends(papers, today)
    S.append_jsonl(S.TRENDS_PATH, snaps)

    summary = {
        "reviewed_papers": len(papers), "duplicates_removed": removed,
        "ideas_reviewed": len(ideas),
        "status_counts": {
            s: sum(1 for t in tracking if t["status"] == s)
            for s in ("valid", "revise_and_resubmit", "retired_preempted")
        },
        "trend_snapshots": len(snaps),
    }
    S.log("A0_review_kb", json.dumps(summary, ensure_ascii=False))
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
