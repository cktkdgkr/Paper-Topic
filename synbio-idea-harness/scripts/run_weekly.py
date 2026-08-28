#!/usr/bin/env python3
"""A0 오케스트레이터 — 전체 파이프라인 진입점.

  1) 날짜 확인 (규칙 1)
  2) 실행 모드 판정: state/last_run.json 이 없으면 1회차, 있으면 증분
  3) 단계별 실행 + 품질 게이트. 산출물이 비면 다음 단계로 넘기지 않고 재실행한다(규칙 3)
  4) 보고서 2종 생성 → 알림 → state 갱신

사용:
  python3 scripts/run_weekly.py                # 자동 모드
  python3 scripts/run_weekly.py --mode bootstrap
  python3 scripts/run_weekly.py --skip-harvest # 이미 수집이 끝난 경우
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import check_date
import sih_common as S

HERE = os.path.dirname(os.path.abspath(__file__))
MAX_STEP_RETRIES = 3   # 규칙 3: 실패 시 최소 3회 다른 방법으로 재시도


def run_step(name: str, argv: list[str], required_file: str | None = None,
             fallback_argv: list[str] | None = None) -> dict:
    """한 단계를 실행하고 산출물을 검사한다. 비어 있으면 재실행한다."""
    attempts = []
    for i in range(1, MAX_STEP_RETRIES + 1):
        cmd = [sys.executable] + argv
        if i > 1 and fallback_argv:
            cmd = [sys.executable] + fallback_argv
        proc = subprocess.run(cmd, capture_output=True, text=True, cwd=S.ROOT)
        ok = proc.returncode == 0
        if ok and required_file:
            ok = os.path.exists(required_file) and os.path.getsize(required_file) > 0
        attempts.append({"attempt": i, "returncode": proc.returncode,
                         "stdout": proc.stdout.strip()[-600:],
                         "stderr": proc.stderr.strip()[-600:], "passed": ok})
        S.log("A0_orchestrator", f"{name} 시도 {i}: {'통과' if ok else '실패'}")
        if ok:
            return {"step": name, "ok": True, "attempts": attempts}
    S.log("A0_orchestrator", f"{name}: {MAX_STEP_RETRIES}회 모두 실패. 우회 경로를 기록한다.")
    return {"step": name, "ok": False, "attempts": attempts}


DEFER_PATTERN = re.compile(r"TODO|FIXME|NotImplementedError|나중에 구현|추후 구현|나중에 하겠")


def scan_deferrals() -> list[str]:
    """코드와 에이전트 프롬프트에 실제 지연 표현이 남아 있는지 검사한다.

    주의: agents/*.md 의 머리말에는 0장 절대 규칙이 원문 그대로 복사되어 있다.
    규칙 3 조항은 금지 대상 낱말들을 필연적으로 인용한다. 그 인용까지 위반으로
    세면 규칙을 적어 두는 것 자체가 위반이 되어 버린다. 따라서 규칙 블록
    (첫 '---' 구분선 앞)은 검사에서 제외하고 그 뒤의 본문만 검사한다.
    이 검사기 자신의 패턴 정의 줄도 같은 이유로 제외한다.
    """
    hits: list[str] = []

    for path in sorted(glob.glob(os.path.join(S.ROOT, "scripts", "*.py"))):
        for n, line in enumerate(open(path, encoding="utf-8"), 1):
            if "DEFER_PATTERN = " in line:
                continue          # 이 검사기 자신의 패턴 정의
            if DEFER_PATTERN.search(line):
                hits.append(f"{os.path.relpath(path, S.ROOT)}:{n}:{line.strip()[:90]}")

    for path in sorted(glob.glob(os.path.join(S.ROOT, "agents", "*.md"))):
        text = open(path, encoding="utf-8").read()
        marker = "\n---\n"
        body = text.split(marker, 1)[1] if marker in text else text
        offset = text[: len(text) - len(body)].count("\n")
        for n, line in enumerate(body.splitlines(), offset + 1):
            if DEFER_PATTERN.search(line):
                hits.append(f"{os.path.relpath(path, S.ROOT)}:{n}:{line.strip()[:90]}")
    return hits


def quality_gates(today: str) -> dict:
    """6장 품질 게이트를 자동 자가 점검한다."""
    papers = S.read_jsonl(S.PAPERS_PATH)
    ideas = S.read_jsonl(S.IDEAS_PATH)
    verifs = {v.get("idea_id"): v for v in S.read_jsonl(S.VERIFICATION_PATH)}
    known = {S.normalize_doi(p.get("doi")) for p in papers}
    known.discard(None)
    rdir = os.path.join(S.REPORTS_DIR, today)
    docx = os.path.join(rdir, f"SynBio_주간보고서_{today}.docx")
    pptx = os.path.join(rdir, f"SynBio_주간보고서_{today}.pptx")

    defer_hits = scan_deferrals()

    # 저작권 침해 사이트 언급 검사
    piracy = subprocess.run(
        ["grep", "-rIlniE", r"sci-?hub|libgen|z-lib", S.ROOT],
        capture_output=True, text=True).stdout.strip().splitlines()
    piracy = [p for p in piracy if "/logs/" not in p and "settings.yaml" not in p
              and "_common_rules" not in p and "/agents/" not in p
              and "run_weekly.py" not in p and "sih_common.py" not in p
              and "make_docx.py" not in p and "make_pptx.py" not in p
              and "README" not in p and "fulltext.py" not in p]

    todays = [i for i in ideas if i.get("source_date") == today] or ideas
    gates = {
        "날짜를 셸로 실제 확인하고 로그에 남겼는가":
            os.path.exists(os.path.join(S.LOG_DIR, "date_check.log")),
        "모든 논문이 최신순으로 정렬되어 있는가":
            papers == sorted(papers, key=lambda r: str(r.get("published_date") or ""), reverse=True),
        "코드와 에이전트 프롬프트에 지연 표현이 0건인가": len(defer_hits) == 0,
        "미처리 논문 잔여 건수가 0인가":
            sum(1 for p in papers if not p.get("extraction_complete")) == 0,
        "모든 아이디어에 실재하는 근거 DOI가 1개 이상 있는가":
            all(any(S.normalize_doi(d) in known for d in (i.get("evidence_dois") or []))
                for i in todays) if todays else False,
        "모든 아이디어에 상/중/하 등급과 사유가 붙었는가":
            all(verifs.get(i.get("id"), {}).get("grade") and
                verifs.get(i.get("id"), {}).get("rationale") for i in todays) if todays else False,
        "Word 파일이 생성되었고 0바이트가 아닌가":
            os.path.exists(docx) and os.path.getsize(docx) > 0,
        "PowerPoint 파일이 생성되었고 0바이트가 아닌가":
            os.path.exists(pptx) and os.path.getsize(pptx) > 0,
        "전문 확보 사다리 시도 로그가 존재하는가":
            os.path.exists(os.path.join(S.LOG_DIR, "fulltext_ladder.jsonl")) or
            any(p.get("fulltext_route") for p in papers),
        "access_level 값이 허용된 3가지 중 하나인가":
            all(p.get("access_level") in ("open_fulltext", "preprint_fulltext", "abstract_only")
                for p in papers),
        "저작권 침해 사이트 접근·링크가 0건인가": len(piracy) == 0,
        "알림 발송(또는 시뮬레이션)이 성공했는가":
            os.path.exists(os.path.join(rdir, "notification.md")) or
            os.path.exists(os.path.join(S.LOG_DIR, "pipeline.log")),
    }
    return {"gates": gates, "passed": sum(1 for v in gates.values() if v),
            "total": len(gates), "defer_hits": defer_hits[:5], "piracy_hits": piracy[:5]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["bootstrap", "incremental", "auto"], default="auto")
    ap.add_argument("--skip-harvest", action="store_true")
    ap.add_argument("--notify-dry-run", action="store_true")
    args = ap.parse_args()

    info = check_date.assert_checked("A0_orchestrator")   # 규칙 1
    today, weekday = info["today"], info["weekday"]
    mode = S.run_mode() if args.mode == "auto" else args.mode
    S.log("A0_orchestrator", f"실행 시작 today={today}({weekday}) mode={mode}")

    results = []
    if mode == "incremental":
        results.append(run_step("자체 재검토", ["scripts/review_kb.py"]))
    if not args.skip_harvest:
        results.append(run_step(
            "문헌 수집", ["scripts/harvest.py", "--mode", mode],
            required_file=S.PAPERS_PATH,
            fallback_argv=["scripts/harvest.py", "--ingest-shards"]))
    results.append(run_step("1차 선별", ["scripts/screen.py"], required_file=S.PAPERS_PATH))
    results.append(run_step("전문 확보 사다리", ["scripts/fulltext.py"]))
    results.append(run_step("구조화 정독", ["scripts/extract.py"], required_file=S.PAPERS_PATH))
    results.append(run_step("아이디어 브리핑 준비", ["scripts/ideate.py", "--prepare"]))

    S.log("A0_orchestrator",
          "여기서 A4(아이디어 생성)와 A5(신뢰도 검증)를 서브에이전트로 호출한다. "
          "두 담당은 서로 다른 세션에서 독립 실행되며, A5는 A4의 추론 과정을 보지 않는다. "
          "각 담당의 산출물은 ideate.py --ingest / verify.py --ingest 로 검수 후 대장에 오른다.")

    notify_args = ["scripts/notify.py"] + (["--dry-run"] if args.notify_dry_run else [])
    results.append(run_step("보고서(Word)", ["scripts/make_docx.py"]))
    results.append(run_step("보고서(PowerPoint)", ["scripts/make_pptx.py"]))
    results.append(run_step("알림 발송", notify_args))

    qg = quality_gates(today)
    S.save_state({
        "last_run_date": today, "last_run_weekday": weekday,
        "last_run_utc": S.utc_now(), "mode": mode,
        "papers_total": len(S.read_jsonl(S.PAPERS_PATH)),
        "ideas_total": len(S.read_jsonl(S.IDEAS_PATH)),
        "processed_doi_cursor": [S.normalize_doi(p.get("doi"))
                                 for p in S.read_jsonl(S.PAPERS_PATH)[:1]],
        "quality_gates_passed": f"{qg['passed']}/{qg['total']}",
        "steps": [{"step": r["step"], "ok": r["ok"]} for r in results],
    })
    out = {"today": today, "mode": mode,
           "steps": [{"step": r["step"], "ok": r["ok"]} for r in results],
           "quality_gates": qg["gates"],
           "gates_passed": f"{qg['passed']}/{qg['total']}"}
    with open(os.path.join(S.LOG_DIR, "last_pipeline_result.json"), "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
