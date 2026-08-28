#!/usr/bin/env python3
"""규칙 1 강제 실행 모듈.

모든 에이전트/스크립트는 작업 첫 단계에서 이 모듈을 통해 오늘 날짜를 확인한다.
날짜는 반드시 셸의 `date` 명령으로 확인하며, 파이썬 내부 시계나 학습 데이터에
기억된 날짜를 신뢰하지 않는다. 확인 결과는 logs/date_check.log 에 남긴다.

단독 실행: python3 scripts/check_date.py <agent_name>
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_PATH = os.path.join(ROOT, "logs", "date_check.log")


class DateCheckError(RuntimeError):
    """셸 날짜 확인에 실패했을 때 발생. 규칙 1 위반 상태를 뜻한다."""


def _run(cmd: list[str]) -> str:
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if out.returncode != 0:
        raise DateCheckError(f"{' '.join(cmd)} 실패: {out.stderr.strip()}")
    return out.stdout.strip()


def shell_date() -> dict:
    """셸에서 오늘 날짜/요일을 확인한다. 3회까지 다른 방법으로 재시도(규칙 3)."""
    attempts = [
        (["date", "-u", "+%Y-%m-%d %H:%M:%S UTC"], ["date", "+%Y-%m-%d %A"]),
        (["/bin/date", "-u", "+%Y-%m-%d %H:%M:%S UTC"], ["/bin/date", "+%Y-%m-%d %A"]),
        (["busybox", "date", "-u", "+%Y-%m-%d %H:%M:%S UTC"], ["busybox", "date", "+%Y-%m-%d %A"]),
    ]
    errors = []
    for utc_cmd, local_cmd in attempts:
        try:
            utc_raw = _run(utc_cmd)
            local_raw = _run(local_cmd)
            today, weekday = local_raw.split(" ", 1)
            return {
                "utc_raw": utc_raw,
                "local_raw": local_raw,
                "today": today,
                "weekday": weekday,
                "method": utc_cmd[0],
                "fallback_used": utc_cmd[0] != "date",
            }
        except Exception as exc:  # noqa: BLE001 - 모든 실패를 모아 보고한다
            errors.append(f"{utc_cmd[0]}: {exc}")
    raise DateCheckError("셸 날짜 확인 3회 모두 실패: " + " | ".join(errors))


WEEKDAY_KO = {
    "Monday": "월요일", "Tuesday": "화요일", "Wednesday": "수요일",
    "Thursday": "목요일", "Friday": "금요일", "Saturday": "토요일",
    "Sunday": "일요일",
}


def verify_and_log(agent_name: str) -> dict:
    """날짜를 확인하고 logs/date_check.log 에 기록한 뒤 결과를 돌려준다."""
    info = shell_date()
    info["agent"] = agent_name
    info["weekday_ko"] = WEEKDAY_KO.get(info["weekday"], info["weekday"])
    info["rule1_ack"] = "규칙 1 준수: 셸에서 실제 날짜를 확인한 뒤 작업을 시작함"
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    line = (
        f"[{info['utc_raw']}] agent={agent_name} today={info['today']} "
        f"weekday={info['weekday']} method={info['method']} "
        f"fallback={info['fallback_used']} :: {info['rule1_ack']}\n"
    )
    with open(LOG_PATH, "a", encoding="utf-8") as fh:
        fh.write(line)
    return info


def window(today: str, lookback_days: int) -> tuple[str, str]:
    """오늘 날짜를 종료일로 삼는 조회 구간을 만든다(규칙 2: 종료일 하드코딩 금지)."""
    end = datetime.strptime(today, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    start = end - timedelta(days=lookback_days)
    return start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")


def assert_checked(agent_name: str) -> dict:
    """날짜 확인 없이는 진행할 수 없게 막는 가드. 실패 시 예외를 던진다."""
    info = verify_and_log(agent_name)
    if not info.get("today"):
        raise DateCheckError("오늘 날짜를 확인하지 못했다. 규칙 1에 따라 작업을 중단한다.")
    return info


if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "manual"
    result = assert_checked(name)
    print(json.dumps(result, ensure_ascii=False, indent=2))
