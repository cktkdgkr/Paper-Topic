#!/usr/bin/env python3
"""A7 알림 발송.

세 가지 경로를 모두 구현한다. config/settings.yaml 의 notify.channel 값으로 전환한다.
  github_issue : GitHub Issue 자동 생성 (기본값)
  email        : SMTP 이메일
  slack        : Slack Incoming Webhook
자격 증명이 없으면 자동으로 GitHub Issue 방식으로 대체하고,
GitHub Issue도 불가능하면 발송 본문을 파일로 남기는 시뮬레이션으로 우회한다(규칙 3).

알림 본문에는 반드시 다음이 들어간다:
  실행 날짜 / 새로 읽은 논문 수 / 아이디어 수 / 신뢰도 등급 분포 /
  가장 추천하는 아이디어 1개의 한 문장 요약 / 보고서 파일 경로
"""
from __future__ import annotations

import argparse
import json
import os
import smtplib
import sys
from email.mime.text import MIMEText

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import requests

import check_date
import sih_common as S


def compose(today: str) -> dict:
    papers = S.read_jsonl(S.PAPERS_PATH)
    ideas = S.read_jsonl(S.IDEAS_PATH)
    verifs = {v.get("idea_id"): v for v in S.read_jsonl(S.VERIFICATION_PATH)}
    todays = [i for i in ideas if i.get("source_date") == today] or ideas
    dist = {"상": 0, "중": 0, "하": 0}
    for i in todays:
        g = verifs.get(i.get("id"), {}).get("grade")
        if g in dist:
            dist[g] += 1
    best = next((i for i in todays if verifs.get(i.get("id"), {}).get("grade") == "상"),
                todays[0] if todays else None)
    rdir = os.path.join(S.REPORTS_DIR, today)
    docx = os.path.join(rdir, f"SynBio_주간보고서_{today}.docx")
    pptx = os.path.join(rdir, f"SynBio_주간보고서_{today}.pptx")

    title = f"[SynBio 주간보고] {today} · 논문 {len(papers)}편 · 아이디어 {len(todays)}건"
    body = f"""## 합성생물학 주간 연구 아이디어 보고 ({today})

**실행 날짜**: {today}
**이번 회차에 읽은 논문 수**: {len(papers)}편
**제안 아이디어 수**: {len(todays)}건
**신뢰도 등급 분포**: 상 {dist['상']}건 / 중 {dist['중']}건 / 하 {dist['하']}건

### 가장 추천하는 아이디어
{(best or {}).get('one_line', '이번 회차에는 추천 아이디어가 없습니다.')}

### 보고서 파일
- Word: `{docx}`
- PowerPoint: `{pptx}`

---
이 알림은 SynBio Idea Harness가 자동 생성했습니다. 다음 실행은 다음 주 월요일 오전 9시(한국 시각)입니다.
"""
    return {"title": title, "body": body, "dist": dist,
            "papers": len(papers), "ideas": len(todays),
            "docx": docx, "pptx": pptx}


def send_github_issue(msg: dict, cfg: dict) -> dict:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    repo = cfg["notify"]["github"]["repo"]
    if not token:
        raise RuntimeError("GITHUB_TOKEN 환경 변수가 없다")
    resp = requests.post(
        f"https://api.github.com/repos/{repo}/issues",
        headers={"Authorization": f"Bearer {token}",
                 "Accept": "application/vnd.github+json"},
        json={"title": msg["title"], "body": msg["body"],
              "labels": [cfg["notify"]["github"]["issue_label"]]},
        timeout=45)
    if resp.status_code >= 300:
        raise RuntimeError(f"GitHub Issue 생성 실패 {resp.status_code}: {resp.text[:250]}")
    return {"channel": "github_issue", "url": resp.json().get("html_url")}


def send_email(msg: dict, cfg: dict) -> dict:
    e = cfg["notify"]["email"]
    pw = os.environ.get(e["password_env"], "")
    if not (e["smtp_host"] and e["username"] and pw):
        raise RuntimeError("SMTP 자격 증명이 없다")
    mime = MIMEText(msg["body"], "plain", "utf-8")
    mime["Subject"] = msg["title"]
    mime["From"] = e["username"]
    mime["To"] = e["to"]
    with smtplib.SMTP(e["smtp_host"], int(e["smtp_port"]), timeout=45) as smtp:
        smtp.starttls()
        smtp.login(e["username"], pw)
        smtp.send_message(mime)
    return {"channel": "email", "to": e["to"]}


def send_slack(msg: dict, cfg: dict) -> dict:
    hook = os.environ.get(cfg["notify"]["slack"]["webhook_env"], "")
    if not hook:
        raise RuntimeError("Slack Webhook 이 없다")
    resp = requests.post(hook, json={"text": f"*{msg['title']}*\n{msg['body']}"}, timeout=45)
    if resp.status_code >= 300:
        raise RuntimeError(f"Slack 발송 실패 {resp.status_code}")
    return {"channel": "slack"}


def simulate(msg: dict, today: str) -> dict:
    """모든 경로가 막힌 경우의 최종 우회. 발송 본문을 파일로 남긴다."""
    path = os.path.join(S.REPORTS_DIR, today, "notification.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(f"# {msg['title']}\n\n{msg['body']}")
    return {"channel": "simulated_file", "path": path,
            "note": "실제 발송 경로가 모두 막혀 본문을 파일로 남겼다."}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--channel", choices=["github_issue", "email", "slack", "auto"],
                    default="auto")
    ap.add_argument("--dry-run", action="store_true", help="발송 없이 본문만 파일로 남긴다")
    args = ap.parse_args()

    info = check_date.assert_checked("A7_notifier")   # 규칙 1
    today = info["today"]
    cfg = S.settings()
    msg = compose(today)

    if args.dry_run:
        out = simulate(msg, today)
        print(json.dumps(out, ensure_ascii=False))
        return 0

    channel = cfg["notify"]["channel"] if args.channel == "auto" else args.channel
    # 지정 채널 → GitHub Issue → 파일 시뮬레이션 순으로 우회한다(규칙 3)
    order = [channel] + [c for c in ("github_issue",) if c != channel]
    senders = {"github_issue": send_github_issue, "email": send_email, "slack": send_slack}
    errors = []
    for c in order:
        try:
            out = senders[c](msg, cfg)
            S.log("A7_notifier", f"알림 발송 성공: {json.dumps(out, ensure_ascii=False)}")
            print(json.dumps({**out, "fallbacks_tried": errors}, ensure_ascii=False))
            return 0
        except Exception as exc:  # noqa: BLE001 - 다음 경로로 우회
            errors.append({"channel": c, "error": str(exc)[:200]})
            S.log("A7_notifier", f"{c} 실패 → 다음 경로로 우회: {exc}")

    out = simulate(msg, today)
    S.log("A7_notifier", f"모든 발송 경로 실패 → 파일 시뮬레이션으로 우회: {errors}")
    print(json.dumps({**out, "fallbacks_tried": errors}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
