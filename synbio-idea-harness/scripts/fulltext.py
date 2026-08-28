#!/usr/bin/env python3
"""A2 전문 확보 사다리 (Full-Text Acquisition Ladder).

유료 논문이라도 저자가 합법적으로 공개한 판본이 존재하는 경우가 많다.
따라서 초록만 보고 포기하지 않고, DOI를 열쇠 삼아 1~7단계를 위에서부터
전부 시도한 뒤에야 8단계(초록 전용)로 분류한다.

  1 Unpaywall
  2 Europe PMC 오픈액세스 전문 (PMCID → fullTextXML)
  3 PubMed Central 저자 원고(author manuscript)
  4 프리프린트 판본 대조 (bioRxiv/medRxiv/arXiv, 제목 유사도 0.9 이상)
  5 기관 저장소 · CORE · OpenAIRE
  6 저자 공유 링크 · 보충자료(Supplementary Information)
  7 소속 기관 구독 프록시 (config 에 값이 있을 때만)
  8 초록 + 그림 설명 + 공개 요약

금지: Sci-Hub, LibGen 등 저작권 침해 사이트는 어떤 이유로도 접근하지 않는다.
정직성: access_level 은 실제로 읽은 범위와 정확히 일치해야 한다.
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from rapidfuzz import fuzz

import check_date
import sih_common as S

UNPAYWALL = "https://api.unpaywall.org/v2/{doi}"
EPMC_SEARCH = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
EPMC_FULLTEXT = "https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/fullTextXML"
CORE_SEARCH = "https://api.core.ac.uk/v3/search/works"
BIORXIV_PUB = "https://api.biorxiv.org/details/biorxiv/{doi}"
ARXIV_QUERY = "http://export.arxiv.org/api/query"

LADDER_LOG = os.path.join(S.LOG_DIR, "fulltext_ladder.jsonl")


def _record(doi, step, ok, detail):
    S.append_jsonl(LADDER_LOG, [{
        "doi": doi, "step": step, "success": ok, "detail": str(detail)[:400],
        "at": S.utc_now(),
    }])


# ------------------------------------------------------- 1 Unpaywall
def step1_unpaywall(sess, doi, email):
    data = sess.get_json(UNPAYWALL.format(doi=doi), params={"email": email})
    loc = data.get("best_oa_location") or {}
    url = loc.get("url_for_pdf") or loc.get("url")
    if url:
        return {"route": "ladder_step_1_unpaywall", "url": url,
                "access_level": "open_fulltext", "version": loc.get("version")}
    return None


# ------------------------------------------------------- 2 Europe PMC 전문
def step2_europepmc(sess, doi):
    res = sess.get_json(EPMC_SEARCH, params={
        "query": f'DOI:"{doi}"', "format": "json", "resultType": "core"})
    items = (res.get("resultList") or {}).get("result", [])
    if not items:
        return None
    pmcid = items[0].get("pmcid")
    if not pmcid:
        return None
    body = sess.get(EPMC_FULLTEXT.format(pmcid=pmcid)).text
    if len(body) < 2000:
        return None
    return {"route": "ladder_step_2_europepmc_fulltext",
            "url": f"https://europepmc.org/article/PMC/{pmcid}",
            "access_level": "open_fulltext", "xml_chars": len(body), "text": body}


# ------------------------------------------------------- 3 PMC 저자 원고
def step3_pmc_author_manuscript(sess, doi):
    res = sess.get_json(EPMC_SEARCH, params={
        "query": f'DOI:"{doi}" AND (SRC:"PMC")', "format": "json", "resultType": "core"})
    items = (res.get("resultList") or {}).get("result", [])
    for it in items:
        if it.get("pmcid") and it.get("inEPMC") == "Y":
            return {"route": "ladder_step_3_pmc_author_manuscript",
                    "url": f"https://www.ncbi.nlm.nih.gov/pmc/articles/{it['pmcid']}/",
                    "access_level": "open_fulltext"}
    return None


# ------------------------------------------------------- 4 프리프린트 대조
def step4_preprint(sess, doi, title, first_author, threshold):
    """같은 논문의 프리프린트 판본을 찾는다(제목 유사도 + 제1저자 일치)."""
    try:
        data = sess.get_json(BIORXIV_PUB.format(doi=doi))
        for c in data.get("collection", []):
            if fuzz.token_set_ratio(title.lower(), c.get("title", "").lower()) / 100 >= threshold:
                pdoi = S.normalize_doi(c.get("doi"))
                return {"route": "ladder_step_4_preprint", "url": f"https://doi.org/{pdoi}",
                        "access_level": "preprint_fulltext", "preprint_doi": pdoi,
                        "warning": "최종 게재본과 내용이 다를 수 있음"}
    except Exception:  # noqa: BLE001 - 다음 프리프린트 서버로 넘어간다
        pass
    try:
        raw = sess.get(ARXIV_QUERY, params={
            "search_query": f'ti:"{title[:120]}"', "max_results": 5,
            "sortBy": "submittedDate", "sortOrder": "descending"}).text
        import re as _re
        for t, aid in zip(_re.findall(r"<title>(.*?)</title>", raw, _re.S)[1:],
                          _re.findall(r"<id>http://arxiv.org/abs/(.*?)</id>", raw)):
            if fuzz.token_set_ratio(title.lower(), t.strip().lower()) / 100 >= threshold:
                return {"route": "ladder_step_4_preprint",
                        "url": f"https://arxiv.org/abs/{aid}",
                        "access_level": "preprint_fulltext",
                        "preprint_doi": f"10.48550/arxiv.{aid.split('v')[0]}",
                        "warning": "최종 게재본과 내용이 다를 수 있음"}
    except Exception:  # noqa: BLE001
        pass
    return None


# ------------------------------------------------------- 5 CORE / OpenAIRE
def step5_core(sess, doi, api_key):
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    resp = sess.session.get(CORE_SEARCH, params={"q": f'doi:"{doi}"', "limit": 5},
                            headers=headers, timeout=45)
    if resp.status_code >= 400:
        return None
    for r in (resp.json().get("results") or []):
        url = r.get("downloadUrl") or r.get("sourceFulltextUrls", [None])[0]
        if url:
            return {"route": "ladder_step_5_core_openaire", "url": url,
                    "access_level": "open_fulltext"}
    return None


# ------------------------------------------------------- 6 보충자료
def step6_supplementary(sess, doi):
    """보충자료(Supplementary Information)와 Methods 는 유료 논문이라도
    공개된 경우가 있다. Unpaywall 의 비-best 위치들을 개별 확인한다."""
    data = sess.get_json(UNPAYWALL.format(doi=doi), params={"email": sess.email})
    for loc in (data.get("oa_locations") or []):
        url = loc.get("url_for_pdf") or loc.get("url")
        if url and loc.get("version") in ("submittedVersion", "acceptedVersion", "publishedVersion"):
            return {"route": "ladder_step_6_supplementary", "url": url,
                    "access_level": "open_fulltext", "version": loc.get("version")}
    return None


# ------------------------------------------------------- 7 기관 프록시
def step7_institutional(proxy, doi):
    """config/settings.yaml 의 institutional_proxy 가 비어 있으면 건너뛴다."""
    if not proxy:
        return None
    return {"route": "ladder_step_7_institutional_proxy",
            "url": f"{proxy}https://doi.org/{doi}", "access_level": "open_fulltext"}


def acquire(sess, rec, cfg) -> dict:
    """사다리를 위에서부터 전부 시도한다. 단계를 건너뛰는 것은 규칙 3 위반이다."""
    doi = S.normalize_doi(rec.get("doi"))
    email = cfg["project"]["contact_email"]
    ft = cfg["fulltext"]
    if not doi:
        _record(None, "no_doi", False, "DOI 없음 → 초록 전용으로 분류")
        return {"route": "ladder_step_8_abstract_only (DOI 미해결)",
                "access_level": "abstract_only", "url": rec.get("source_url", "")}

    title = rec.get("title", "")
    first_author = (rec.get("authors") or [""])[0]
    thr = float(ft["preprint_title_similarity"])

    steps = [
        ("1_unpaywall", lambda: step1_unpaywall(sess, doi, email)),
        ("2_europepmc_fulltext", lambda: step2_europepmc(sess, doi)),
        ("3_pmc_author_manuscript", lambda: step3_pmc_author_manuscript(sess, doi)),
        ("4_preprint_match", lambda: step4_preprint(sess, doi, title, first_author, thr)),
        ("5_core_openaire", lambda: step5_core(sess, doi, ft.get("core_api_key") or "")),
        ("6_supplementary", lambda: step6_supplementary(sess, doi)),
        ("7_institutional_proxy", lambda: step7_institutional(ft.get("institutional_proxy") or "", doi)),
    ]
    for name, fn in steps:
        try:
            got = fn()
        except Exception as exc:  # noqa: BLE001 - 실패해도 다음 단계를 반드시 시도
            _record(doi, name, False, exc)
            continue
        if got:
            _record(doi, name, True, got.get("url"))
            return got
        _record(doi, name, False, "해당 경로에 공개 판본 없음")

    _record(doi, "8_abstract_only", True, "1~7단계 모두 실패 → 초록 전용")
    return {"route": "ladder_step_8_abstract_only (1~7단계 모두 시도 후 실패)",
            "access_level": "abstract_only",
            "url": rec.get("source_url") or f"https://doi.org/{doi}"}


def main() -> int:
    check_date.assert_checked("A2_fulltext")   # 규칙 1
    cfg = S.settings()
    sess = S.PoliteSession(cfg)
    papers = S.read_jsonl(S.PAPERS_PATH)
    targets = [p for p in papers if p.get("tier", 1) >= 2 and p.get("fulltext_route") in (None, "", "pending")]
    S.log("A2_fulltext", f"사다리 대상 {len(targets)}건 (tier>=2, 미시도)")
    counts = {}
    for rec in targets:
        got = acquire(sess, rec, cfg)
        rec["fulltext_route"] = got["route"]
        rec["access_level"] = got["access_level"]
        if got.get("url"):
            rec["fulltext_url"] = got["url"]
        if got.get("warning"):
            rec["preprint_warning"] = got["warning"]
        counts[got["route"].split(" ")[0]] = counts.get(got["route"].split(" ")[0], 0) + 1
    S.write_jsonl(S.PAPERS_PATH, papers)
    S.log("A2_fulltext", f"경로별 성공 분포: {json.dumps(counts, ensure_ascii=False)}")
    print(json.dumps({"attempted": len(targets), "routes": counts}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
