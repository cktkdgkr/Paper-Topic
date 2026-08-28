#!/usr/bin/env python3
"""A1 문헌 수집 에이전트.

규칙 2에 따라 모든 조회는 출판일 내림차순(최신순)으로 요청하고, 종료일은
항상 셸에서 확인한 '오늘 날짜'를 변수로 사용한다(하드코딩 금지).

소스: OpenAlex, Crossref, Europe PMC, PubMed E-utilities, bioRxiv.
모든 원본 응답은 data/raw/ 에 저장한다.

실행:
  python3 scripts/harvest.py                 # 모드 자동 판정
  python3 scripts/harvest.py --mode bootstrap
  python3 scripts/harvest.py --ingest-shards # 대체 경로 산출물 병합
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import check_date
import sih_common as S

OPENALEX = "https://api.openalex.org/works"
CROSSREF = "https://api.crossref.org/works"
EUROPEPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
BIORXIV = "https://api.biorxiv.org/details/biorxiv"


def _raw_dump(name: str, payload) -> None:
    path = os.path.join(S.RAW_DIR, f"{name}.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False)


def _base_record(**kw) -> dict:
    """papers.jsonl 스키마의 빈 골격. 정독 단계에서 채워진다."""
    rec = {
        "doi": None, "doi_status": "not_resolved", "title": "", "journal": "",
        "published_date": "", "authors": [], "corresponding_affiliation": None,
        "domain_tags": [], "relevance_score": 0, "tier": 1,
        "problem": "", "approach": "", "key_result": "", "novelty": "",
        "limitation": "", "unanswered_question": "", "reusable_tool": "",
        "source_url": "", "access_level": "abstract_only",
        "fulltext_route": "pending", "abstract": "",
        "extracted_at": S.utc_now(), "harvest_channel": "api",
    }
    rec.update(kw)
    return rec


# ----------------------------------------------------------------- OpenAlex
def harvest_openalex(sess: S.PoliteSession, issns: list[str], date_from: str,
                     date_to: str, cap: int) -> list[dict]:
    out, cursor, pages = [], "*", 0
    issn_filter = "|".join(issns)
    while cursor and len(out) < cap:
        params = {
            "filter": (
                f"primary_location.source.issn:{issn_filter},"
                f"from_publication_date:{date_from},to_publication_date:{date_to}"
            ),
            "sort": "publication_date:desc",   # 규칙 2: 최신순
            "per-page": 200,
            "cursor": cursor,
            "mailto": sess.email,
        }
        data = sess.get_json(OPENALEX, params=params)
        pages += 1
        _raw_dump(f"openalex_{issns[0].replace('-','')}_{pages}", data)
        for w in data.get("results", []):
            doi = S.normalize_doi(w.get("doi"))
            src = (w.get("primary_location") or {}).get("source") or {}
            oa = w.get("open_access") or {}
            authors = [
                (a.get("author") or {}).get("display_name", "")
                for a in (w.get("authorships") or [])
            ][:12]
            aff = ""
            for a in (w.get("authorships") or []):
                if a.get("is_corresponding") and a.get("raw_affiliation_strings"):
                    aff = a["raw_affiliation_strings"][0]
                    break
            out.append(_base_record(
                doi=doi,
                doi_status="explicit" if doi else "not_resolved",
                title=w.get("display_name") or "",
                journal=src.get("display_name") or "",
                published_date=w.get("publication_date") or "",
                authors=authors,
                corresponding_affiliation=aff or None,
                source_url=w.get("doi") or (w.get("primary_location") or {}).get("landing_page_url") or "",
                abstract=_openalex_abstract(w),
                access_level="open_fulltext" if oa.get("is_oa") else "abstract_only",
                fulltext_route="openalex_oa_flag" if oa.get("is_oa") else "pending",
                harvest_channel="openalex",
            ))
        cursor = (data.get("meta") or {}).get("next_cursor")
        if not data.get("results"):
            break
    return out[:cap]


def _openalex_abstract(work: dict) -> str:
    inv = work.get("abstract_inverted_index")
    if not inv:
        return ""
    positions: list[tuple[int, str]] = []
    for word, idxs in inv.items():
        for i in idxs:
            positions.append((i, word))
    positions.sort()
    return " ".join(w for _, w in positions)


# ----------------------------------------------------------------- Crossref
def harvest_crossref(sess: S.PoliteSession, issns: list[str], date_from: str,
                     date_to: str, cap: int) -> list[dict]:
    out, cursor = [], "*"
    while cursor and len(out) < cap:
        params = {
            "filter": f"issn:{issns[0]},from-pub-date:{date_from},until-pub-date:{date_to}",
            "sort": "published", "order": "desc",   # 규칙 2: 최신순
            "rows": 200, "cursor": cursor, "mailto": sess.email,
        }
        data = sess.get_json(CROSSREF, params=params)
        msg = data.get("message", {})
        items = msg.get("items", [])
        _raw_dump(f"crossref_{issns[0].replace('-','')}_{len(out)}", data)
        for it in items:
            doi = S.normalize_doi(it.get("DOI"))
            parts = (it.get("published") or {}).get("date-parts") or [[]]
            pd = "-".join(f"{p:02d}" if i else str(p) for i, p in enumerate(parts[0]))
            out.append(_base_record(
                doi=doi, doi_status="explicit" if doi else "not_resolved",
                title=(it.get("title") or [""])[0],
                journal=(it.get("container-title") or [""])[0],
                published_date=pd,
                authors=[f"{a.get('given','')} {a.get('family','')}".strip()
                         for a in (it.get("author") or [])][:12],
                source_url=it.get("URL", ""),
                abstract=(it.get("abstract") or "").replace("<jats:p>", "").replace("</jats:p>", ""),
                harvest_channel="crossref",
            ))
        cursor = msg.get("next-cursor")
        if not items:
            break
    return out[:cap]


# ----------------------------------------------------------------- Europe PMC
def harvest_europepmc(sess: S.PoliteSession, query: str, date_from: str,
                      date_to: str, cap: int) -> list[dict]:
    out, mark = [], "*"
    while len(out) < cap:
        params = {
            "query": f'({query}) AND (FIRST_PDATE:[{date_from} TO {date_to}])',
            "format": "json", "pageSize": 100, "cursorMark": mark,
            "sort": "P_PDATE_D desc",   # 규칙 2: 최신순
            "resultType": "core",
        }
        data = sess.get_json(EUROPEPMC, params=params)
        res = (data.get("resultList") or {}).get("result", [])
        _raw_dump(f"europepmc_{len(out)}", data)
        for r in res:
            doi = S.normalize_doi(r.get("doi"))
            out.append(_base_record(
                doi=doi, doi_status="explicit" if doi else "not_resolved",
                title=r.get("title", ""), journal=r.get("journalTitle", ""),
                published_date=r.get("firstPublicationDate", ""),
                authors=[a.strip() for a in (r.get("authorString") or "").split(",")][:12],
                source_url=f"https://doi.org/{doi}" if doi else "",
                abstract=r.get("abstractText", ""),
                access_level="open_fulltext" if r.get("isOpenAccess") == "Y" else "abstract_only",
                fulltext_route="europepmc_oa" if r.get("isOpenAccess") == "Y" else "pending",
                harvest_channel="europepmc",
            ))
        nxt = data.get("nextCursorMark")
        if not res or nxt == mark or not nxt:
            break
        mark = nxt
    return out[:cap]


# ----------------------------------------------------------------- PubMed
def harvest_pubmed(sess: S.PoliteSession, query: str, date_from: str,
                   date_to: str, cap: int) -> list[dict]:
    params = {
        "db": "pubmed", "term": query, "retmax": min(cap, 500),
        "retmode": "json", "sort": "date",   # 규칙 2: 최신순
        "datetype": "pdat",
        "mindate": date_from.replace("-", "/"), "maxdate": date_to.replace("-", "/"),
        "email": sess.email,
    }
    ids = sess.get_json(f"{EUTILS}/esearch.fcgi", params=params)
    pmids = ((ids.get("esearchresult") or {}).get("idlist") or [])
    _raw_dump("pubmed_esearch", ids)
    if not pmids:
        return []
    out = []
    for i in range(0, len(pmids), 200):
        chunk = pmids[i:i + 200]
        summ = sess.get_json(f"{EUTILS}/esummary.fcgi", params={
            "db": "pubmed", "id": ",".join(chunk), "retmode": "json", "email": sess.email})
        _raw_dump(f"pubmed_esummary_{i}", summ)
        for pmid in chunk:
            r = (summ.get("result") or {}).get(pmid)
            if not r:
                continue
            doi = None
            for aid in r.get("articleids", []):
                if aid.get("idtype") == "doi":
                    doi = S.normalize_doi(aid.get("value"))
            out.append(_base_record(
                doi=doi, doi_status="explicit" if doi else "not_resolved",
                title=r.get("title", ""), journal=r.get("fulljournalname", ""),
                published_date=r.get("sortpubdate", "")[:10].replace("/", "-"),
                authors=[a.get("name", "") for a in r.get("authors", [])][:12],
                source_url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                harvest_channel="pubmed",
            ))
    return out[:cap]


# ----------------------------------------------------------------- bioRxiv
def harvest_biorxiv(sess: S.PoliteSession, date_from: str, date_to: str,
                    cap: int, kw_terms: list[str]) -> list[dict]:
    out, cursor = [], 0
    terms = [t.lower() for t in kw_terms]
    while len(out) < cap:
        data = sess.get_json(f"{BIORXIV}/{date_from}/{date_to}/{cursor}")
        coll = data.get("collection", [])
        if not coll:
            break
        _raw_dump(f"biorxiv_{cursor}", data)
        for c in coll:
            blob = f"{c.get('title','')} {c.get('abstract','')}".lower()
            if not any(t in blob for t in terms):
                continue
            doi = S.normalize_doi(c.get("doi"))
            out.append(_base_record(
                doi=doi, doi_status="explicit" if doi else "not_resolved",
                title=c.get("title", ""), journal="bioRxiv (preprint)",
                published_date=c.get("date", ""),
                authors=[a.strip() for a in (c.get("authors") or "").split(";")][:12],
                corresponding_affiliation=c.get("author_corresponding_institution"),
                source_url=f"https://doi.org/{doi}" if doi else "",
                abstract=c.get("abstract", ""),
                access_level="preprint_fulltext", fulltext_route="ladder_step_4_preprint",
                harvest_channel="biorxiv",
            ))
        cursor += len(coll)
        if len(coll) < 100:
            break
    # 규칙 2: 최신순 정렬 보장
    out.sort(key=lambda r: r["published_date"], reverse=True)
    return out[:cap]


# ----------------------------------------------------------------- 대체 경로
def ingest_shards() -> list[dict]:
    """대체 경로(fallback): 서브에이전트가 만든 분야별 shard 를 병합한다.

    직접 API 호출이 네트워크 정책으로 막힌 환경에서 사용한다.
    규칙 3에 따라 산출물을 반드시 만들기 위한 우회 경로이며,
    사용 사실은 보고서 부록 D에 기록된다.
    """
    rows = []
    for path in sorted(glob.glob(os.path.join(S.KB_DIR, "shards", "*.jsonl"))):
        for r in S.read_jsonl(path):
            r.setdefault("abstract", "")
            r.setdefault("harvest_channel", "websearch_fallback")
            rows.append(r)
    rows.sort(key=lambda r: str(r.get("published_date") or ""), reverse=True)
    return rows


# ----------------------------------------------------------------- 메인
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["bootstrap", "incremental", "auto"], default="auto")
    ap.add_argument("--ingest-shards", action="store_true",
                    help="대체 경로 산출물(shard) 병합")
    ap.add_argument("--rebuild", action="store_true",
                    help="병합 전에 papers.jsonl 을 비운다. shard 를 권위 있는 원본으로 "
                         "삼아 정정 내용을 확실히 반영할 때 쓴다.")
    args = ap.parse_args()

    info = check_date.assert_checked("A1_harvester")   # 규칙 1
    today = info["today"]
    cfg = S.settings()

    mode = S.run_mode() if args.mode == "auto" else args.mode
    if mode == "bootstrap":
        date_from, date_to = check_date.window(today, cfg["harvest"]["bootstrap_lookback_days"])
    else:
        last = (S.load_state() or {}).get("last_run_date", today)
        overlap = cfg["harvest"]["incremental_overlap_days"]
        date_from = (datetime.strptime(last, "%Y-%m-%d") - timedelta(days=overlap)).strftime("%Y-%m-%d")
        date_to = today
    S.log("A1_harvester", f"mode={mode} window={date_from}~{date_to} (종료일=오늘, 하드코딩 아님)")

    if args.ingest_shards:
        if args.rebuild and os.path.exists(S.PAPERS_PATH):
            os.remove(S.PAPERS_PATH)
            S.log("A1_harvester", "--rebuild: papers.jsonl 을 비우고 shard 로 재구축한다")
        rows = ingest_shards()
        stats = S.merge_papers(rows)
        S.log("A1_harvester", f"대체 경로 shard 병합: {stats}")
        print(json.dumps({"mode": mode, "route": "shards", **stats}, ensure_ascii=False))
        return 0

    sess = S.PoliteSession(cfg)
    cap = int(cfg["harvest"]["screening_cap"])
    per_journal = int(cfg["harvest"]["per_journal_cap"]) or cap
    kw = S.keywords()
    core_terms = [k["en"] for k in kw["core"]]

    collected: list[dict] = []
    failures: list[dict] = []

    for j in S.journals()["primary"]:
        if len(collected) >= cap:
            break
        got = []
        for fn, label in ((harvest_openalex, "openalex"), (harvest_crossref, "crossref")):
            try:
                got = fn(sess, j["issn"], date_from, date_to, per_journal)
                if got:
                    S.log("A1_harvester", f"{j['name']} via {label}: {len(got)}건")
                    break
            except Exception as exc:  # noqa: BLE001
                failures.append({"journal": j["name"], "source": label, "error": str(exc)[:300]})
                S.log("A1_harvester", f"{j['name']} {label} 실패 → 다음 소스 시도: {exc}")
        collected.extend(got)

    for label, fn, arg in (
        ("europepmc", harvest_europepmc, " OR ".join(f'"{t}"' for t in core_terms[:8])),
        ("pubmed", harvest_pubmed, " OR ".join(f'"{t}"[Title/Abstract]' for t in core_terms[:8])),
    ):
        try:
            collected.extend(fn(sess, arg, date_from, date_to, min(600, cap)))
        except Exception as exc:  # noqa: BLE001
            failures.append({"journal": "-", "source": label, "error": str(exc)[:300]})
            S.log("A1_harvester", f"{label} 실패: {exc}")

    try:
        collected.extend(harvest_biorxiv(sess, date_from, date_to, 400, core_terms))
    except Exception as exc:  # noqa: BLE001
        failures.append({"journal": "-", "source": "biorxiv", "error": str(exc)[:300]})
        S.log("A1_harvester", f"biorxiv 실패: {exc}")

    if not collected:
        # 규칙 3: 3회 이상 다른 방법을 시도했고 모두 실패 → 대체 경로로 우회
        S.log("A1_harvester", "모든 API 경로 실패 → 대체 경로(shard 병합)로 우회한다")
        collected = ingest_shards()
        if not collected:
            S.log("A1_harvester", "대체 경로에도 자료가 없다. 수집 단계를 실패로 기록한다.")
    collected.sort(key=lambda r: str(r.get("published_date") or ""), reverse=True)
    stats = S.merge_papers(collected[:cap])
    with open(os.path.join(S.LOG_DIR, "harvest_failures.json"), "w", encoding="utf-8") as fh:
        json.dump(failures, fh, ensure_ascii=False, indent=2)
    S.log("A1_harvester", f"수집 완료: {stats}, 실패 {len(failures)}건")
    print(json.dumps({"mode": mode, "window": [date_from, date_to],
                      "failures": len(failures), **stats}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
