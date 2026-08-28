#!/usr/bin/env python3
"""A5 신뢰도 검증 에이전트 — 완전 분리·독립 실행.

A5는 A4의 산출물만 입력으로 받고, A4의 추론 과정은 보지 않는다.
A4가 제시한 근거를 믿지 않고 처음부터 다시 확인한다.

검증 5개 축(각 0~4점, 총 20점):
  ① 근거 실재성   인용 DOI가 실제 존재하는가, 저자·저널·연도가 일치하는가,
                  인용된 주장이 해당 논문에 실제로 있는가
  ② 최신성        근거가 오늘 날짜 기준 충분히 최신인가, 더 최신 논문이
                  이 아이디어를 이미 반박·선점하지 않았는가
  ③ 신규성        동일·유사 연구가 이미 발표되었는가
  ④ 기술적 실현가능성  현재 기술로 수행 가능한가, 수치 목표가 타당한가
  ⑤ 서술 정확성   근거 없는 단정, 과장, 존재하지 않는 수치가 있는가

등급:
  상(High)   총점 16~20 이고 축① 이 4점
  중(Medium) 총점 10~15, 또는 총점이 높아도 경미한 인용 오류가 있는 경우
  하(Low)    총점 9 이하, 또는 다음 중 하나라도 해당 —
             존재하지 않는 논문 인용 / 확인되지 않은 수치 제시 /
             동일 선행연구 존재 / 읽지 않은 전문을 읽은 것처럼 서술
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import check_date
import sih_common as S

PACKET_PATH = os.path.join(S.KB_DIR, "verification_packet.json")
AXES = ["evidence_reality", "recency", "novelty", "feasibility", "narrative_accuracy"]
AXIS_KO = {
    "evidence_reality": "① 근거 실재성",
    "recency": "② 최신성",
    "novelty": "③ 신규성",
    "feasibility": "④ 기술적 실현가능성",
    "narrative_accuracy": "⑤ 서술 정확성",
}
AUTO_LOW_FLAGS = {
    "nonexistent_citation": "존재하지 않는 논문을 인용했다",
    "unverified_number": "확인되지 않은 수치를 제시했다",
    "prior_art_exists": "동일한 선행연구가 이미 존재한다",
    "claimed_unread_fulltext": "읽지 않은 전문을 읽은 것처럼 서술했다",
}


def build_packet(today: str) -> dict:
    """A5에게 넘길 검증 묶음. A4의 추론 과정은 일부러 제외한다."""
    ideas = S.read_jsonl(S.IDEAS_PATH)
    ideas = [i for i in ideas if i.get("source_date") == today] or ideas
    papers = {S.normalize_doi(p.get("doi")): p for p in S.read_jsonl(S.PAPERS_PATH)}
    papers.pop(None, None)

    packet = {
        "generated_at": S.utc_now(), "today": today,
        "instruction": ("A4의 추론 과정은 제공되지 않는다. 아래 아이디어의 근거를 "
                        "믿지 말고 처음부터 다시 확인하라."),
        "axes": [{"key": k, "label": AXIS_KO[k], "max": 4} for k in AXES],
        "auto_low_flags": AUTO_LOW_FLAGS,
        "ideas": [
            {k: v for k, v in idea.items()
             if k in ("id", "one_line", "background", "hypothesis", "approach",
                      "whats_new", "success_criteria", "effort", "failure_plan",
                      "evidence_dois", "target_journal", "domains")}
            for idea in ideas
        ],
        "citation_ground_truth": {
            doi: {"title": p.get("title"), "journal": p.get("journal"),
                  "published_date": p.get("published_date"),
                  "authors": (p.get("authors") or [])[:5],
                  "access_level": p.get("access_level"),
                  "key_result": p.get("key_result")}
            for doi, p in papers.items()
        },
    }
    with open(PACKET_PATH, "w", encoding="utf-8") as fh:
        json.dump(packet, fh, ensure_ascii=False, indent=2)
    return packet


def check_doi_exists(sess, doi: str) -> dict:
    """축① 기계 검증: Crossref → OpenAlex 순으로 DOI 실재를 확인한다.

    네트워크가 막힌 환경에서는 지식베이스 대조로 우회한다(규칙 3).
    """
    for name, url, parse in (
        ("crossref", f"https://api.crossref.org/works/{doi}",
         lambda d: {"title": (d["message"].get("title") or [""])[0],
                    "journal": (d["message"].get("container-title") or [""])[0]}),
        ("openalex", f"https://api.openalex.org/works/doi:{doi}",
         lambda d: {"title": d.get("display_name", ""),
                    "journal": ((d.get("primary_location") or {}).get("source") or {}).get("display_name", "")}),
    ):
        try:
            data = sess.get_json(url)
            return {"exists": True, "source": name, **parse(data)}
        except Exception as exc:  # noqa: BLE001 - 다음 소스로 넘어간다
            last = str(exc)[:150]
    kb = {S.normalize_doi(p.get("doi")): p for p in S.read_jsonl(S.PAPERS_PATH)}
    if doi in kb:
        return {"exists": True, "source": "knowledge_base_fallback",
                "title": kb[doi].get("title"), "journal": kb[doi].get("journal"),
                "note": f"외부 조회 실패({last}) — 지식베이스 대조로 확인함"}
    return {"exists": False, "source": "none", "note": f"외부 조회 실패: {last}"}


def grade(record: dict) -> tuple[str, int]:
    """축 점수와 자동 '하' 사유로부터 등급을 산정한다."""
    scores = record.get("axis_scores") or {}
    total = sum(int(scores.get(a, 0)) for a in AXES)
    flags = [f for f in (record.get("auto_low_flags") or []) if f in AUTO_LOW_FLAGS]
    if flags or total <= 9:
        return "하", total
    cfg = S.settings()["verification"]
    if total >= int(cfg["high_min_total"]):
        if not cfg.get("high_requires_axis1_full") or int(scores.get("evidence_reality", 0)) == 4:
            return "상", total
        return "중", total     # 총점은 높으나 경미한 인용 오류가 있는 경우
    if total >= int(cfg["medium_min_total"]):
        return "중", total
    return "하", total


def ingest(path: str, today: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        payload = json.load(fh)
    records = payload["verifications"] if isinstance(payload, dict) else payload

    cfg = S.settings()
    try:
        sess = S.PoliteSession(cfg)
    except Exception:  # noqa: BLE001
        sess = None

    out, dist = [], {"상": 0, "중": 0, "하": 0}
    for rec in records:
        checks = {}
        for doi in rec.get("checked_dois", []) or []:
            nd = S.normalize_doi(doi)
            if not nd:
                continue
            checks[nd] = check_doi_exists(sess, nd) if sess else {
                "exists": nd in {S.normalize_doi(p.get("doi")) for p in S.read_jsonl(S.PAPERS_PATH)},
                "source": "knowledge_base_fallback"}
        rec["doi_existence_checks"] = checks
        if any(not c.get("exists") for c in checks.values()):
            rec.setdefault("auto_low_flags", []).append("nonexistent_citation")

        g, total = grade(rec)
        rec["grade"] = g
        rec["total_score"] = total
        rec["verified_at"] = S.utc_now()
        rec["verification_date"] = today
        if g in ("중", "하") and not rec.get("upgrade_actions"):
            rec["upgrade_actions"] = [
                "인용한 모든 논문의 원문을 다시 확인해 저자·저널·연도를 일치시킬 것",
                "성공 판정 기준의 수치를 근거 논문의 실제 보고값과 대조해 조정할 것",
                "가장 최신 논문을 다시 검색해 선행연구 유무를 재확인할 것",
            ]
        dist[g] += 1
        out.append(rec)

    S.append_jsonl(S.VERIFICATION_PATH, out)
    summary = {"verified": len(out), "distribution": dist}
    S.log("A5_verifier", json.dumps(summary, ensure_ascii=False))
    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prepare", action="store_true")
    ap.add_argument("--ingest", metavar="JSON_FILE")
    args = ap.parse_args()

    info = check_date.assert_checked("A5_verifier")   # 규칙 1
    today = info["today"]

    if args.prepare:
        packet = build_packet(today)
        out = {"packet": PACKET_PATH, "ideas": len(packet["ideas"]),
               "ground_truth_dois": len(packet["citation_ground_truth"])}
        print(json.dumps(out, ensure_ascii=False))
        return 0
    if args.ingest:
        print(json.dumps(ingest(args.ingest, today), ensure_ascii=False))
        return 0
    ap.error("--prepare 또는 --ingest 중 하나를 지정해야 한다")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
