#!/usr/bin/env python3
"""SIH 공통 유틸리티: 설정 로딩, 예의 바른 HTTP 세션, JSONL 입출력, DOI 정규화."""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone

import requests
import yaml
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR = os.path.join(ROOT, "config")
DATA_DIR = os.path.join(ROOT, "data")
KB_DIR = os.path.join(DATA_DIR, "kb")
RAW_DIR = os.path.join(DATA_DIR, "raw")
LOG_DIR = os.path.join(ROOT, "logs")
STATE_PATH = os.path.join(ROOT, "state", "last_run.json")
REPORTS_DIR = os.path.join(ROOT, "reports")

PAPERS_PATH = os.path.join(KB_DIR, "papers.jsonl")
IDEAS_PATH = os.path.join(KB_DIR, "ideas.jsonl")
VERIFICATION_PATH = os.path.join(KB_DIR, "verification.jsonl")
TRENDS_PATH = os.path.join(KB_DIR, "trends.jsonl")

for _d in (KB_DIR, RAW_DIR, LOG_DIR, REPORTS_DIR, os.path.dirname(STATE_PATH)):
    os.makedirs(_d, exist_ok=True)


# ----------------------------------------------------------------- 설정 로딩
def load_yaml(name: str) -> dict:
    with open(os.path.join(CONFIG_DIR, name), encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def settings() -> dict:
    return load_yaml("settings.yaml")


def journals() -> dict:
    return load_yaml("journals.yaml")


def keywords() -> dict:
    return load_yaml("keywords.yaml")


def glossary() -> dict:
    return load_yaml("glossary.yaml")


# ----------------------------------------------------------------- 로깅
def log(component: str, message: str, logfile: str = "pipeline.log") -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    line = f"[{stamp}] {component}: {message}"
    print(line, flush=True)
    with open(os.path.join(LOG_DIR, logfile), "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


# ----------------------------------------------------------------- HTTP
class HttpError(RuntimeError):
    pass


class PoliteSession:
    """요청 간 간격을 두고, 429/5xx 에 지수 백오프로 재시도하는 세션."""

    def __init__(self, cfg: dict | None = None):
        cfg = cfg or settings()
        self.interval = float(cfg["harvest"].get("request_interval_sec", 0.25))
        self.max_retries = int(cfg["harvest"].get("max_retries", 5))
        self.base = float(cfg["harvest"].get("backoff_base_sec", 2))
        self.email = cfg["project"]["contact_email"]
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": cfg["project"]["user_agent"]})
        self._last = 0.0
        self.forbidden = [d.lower() for d in cfg["fulltext"].get("forbidden_domains", [])]

    def _guard(self, url: str) -> None:
        low = url.lower()
        for bad in self.forbidden:
            if bad in low:
                raise HttpError(
                    f"저작권 침해 사이트 접근 시도 차단: {bad}. "
                    "이 파이프라인은 합법 경로만 사용한다."
                )

    def _throttle(self) -> None:
        delta = time.monotonic() - self._last
        if delta < self.interval:
            time.sleep(self.interval - delta)
        self._last = time.monotonic()

    @retry(
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=2, min=2, max=60),
        retry=retry_if_exception_type(HttpError),
        reraise=True,
    )
    def get(self, url: str, params: dict | None = None, timeout: int = 45):
        self._guard(url)
        self._throttle()
        resp = self.session.get(url, params=params, timeout=timeout)
        if resp.status_code in (429, 500, 502, 503, 504):
            raise HttpError(f"{resp.status_code} from {url}")
        if resp.status_code >= 400:
            raise HttpError(f"{resp.status_code} from {url}: {resp.text[:200]}")
        return resp

    def get_json(self, url: str, params: dict | None = None) -> dict:
        return self.get(url, params=params).json()


# ----------------------------------------------------------------- DOI
DOI_RE = re.compile(r"10\.\d{4,9}/[-._;()/:A-Za-z0-9]+")


def normalize_doi(doi: str | None) -> str | None:
    if not doi:
        return None
    doi = doi.strip()
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi, flags=re.I)
    doi = doi.lstrip("doi:").strip()
    m = DOI_RE.search(doi)
    if not m:
        return None
    return m.group(0).rstrip(".").lower()


def doi_from_url(url: str | None) -> tuple[str | None, str]:
    """출판사 URL에서 DOI를 유도한다. 유도 불가 시 (None, 'not_resolved')."""
    if not url:
        return None, "not_resolved"
    direct = normalize_doi(url)
    if direct:
        return direct, "explicit"
    m = re.search(r"nature\.com/articles/([a-z0-9\-.]+)", url, re.I)
    if m:
        return f"10.1038/{m.group(1).lower()}", "derived_from_url"
    m = re.search(r"arxiv\.org/(?:abs|pdf)/([0-9]{4}\.[0-9]{4,5})", url, re.I)
    if m:
        return f"10.48550/arxiv.{m.group(1)}", "derived_from_url"
    return None, "not_resolved"


def dedup_key(rec: dict) -> str:
    """중복 제거 키: DOI(소문자). 없으면 제목+저널+연도 해시."""
    doi = normalize_doi(rec.get("doi"))
    if doi:
        return f"doi:{doi}"
    basis = "|".join(
        [
            re.sub(r"\W+", "", (rec.get("title") or "").lower()),
            re.sub(r"\W+", "", (rec.get("journal") or "").lower()),
            (rec.get("published_date") or "")[:4],
        ]
    )
    return "hash:" + hashlib.sha1(basis.encode("utf-8")).hexdigest()


# ----------------------------------------------------------------- JSONL
def read_jsonl(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    rows = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def write_jsonl(path: str, rows: list[dict]) -> int:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return len(rows)


def append_jsonl(path: str, rows: list[dict]) -> int:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return len(rows)


def merge_papers(new_rows: list[dict], path: str = PAPERS_PATH) -> dict:
    """DOI 기준 중복 제거 병합. 최신 published_date 를 우선 보존한다."""
    existing = {dedup_key(r): r for r in read_jsonl(path)}
    added, updated = 0, 0
    for r in new_rows:
        k = dedup_key(r)
        if k not in existing:
            existing[k] = r
            added += 1
        else:
            old = existing[k]
            # 정정이 반영되도록 '더 최근에 추출된 판본'을 우선한다.
            # 같은 시각이면 더 풍부한(전문을 읽은) 판본을 쓴다.
            # 이 순서가 중요하다. 순위만 비교하면 access_level 을 낮추는 정정이
            # 영원히 반영되지 않아, 읽지 않은 논문을 읽은 것처럼 남기게 된다.
            rank = {"open_fulltext": 3, "preprint_fulltext": 2, "abstract_only": 1}
            newer = str(r.get("extracted_at") or "") > str(old.get("extracted_at") or "")
            same_time = str(r.get("extracted_at") or "") == str(old.get("extracted_at") or "")
            richer = rank.get(r.get("access_level"), 0) > rank.get(old.get("access_level"), 0)
            if newer or (same_time and richer):
                existing[k] = r
                updated += 1
    rows = sorted(
        existing.values(),
        key=lambda x: str(x.get("published_date") or ""),
        reverse=True,  # 규칙 2: 항상 최신순으로 보관
    )
    write_jsonl(path, rows)
    return {"total": len(rows), "added": added, "updated": updated}


# ----------------------------------------------------------------- 상태
def load_state() -> dict | None:
    if not os.path.exists(STATE_PATH):
        return None
    with open(STATE_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def save_state(state: dict) -> None:
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    with open(STATE_PATH, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=2)


def run_mode() -> str:
    """state/last_run.json 이 없으면 1회차 부트스트랩, 있으면 주간 증분."""
    return "bootstrap" if load_state() is None else "incremental"


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
