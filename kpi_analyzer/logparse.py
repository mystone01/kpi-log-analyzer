"""KPI 시험 로그(텍스트)를 구조화된 데이터로 바꾸는 파서.

로그 한 줄의 기본 형식
    261016-102007-485 | [2/4] 기준점 도달 — 홈 복귀 완료 ...
    261016-145143-985 [지방제거01] (1/8) 카메라 변환 캡처 완료      (KPI-5 전용)

회차(시도)는 다음과 같은 배너로 구분된다.
    ============================================================
     KPI-1  정위치 배열속도 (Positioning Speed) 01차
    ============================================================
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

TS_RE = re.compile(r"^(\d{6}-\d{6}-\d{3})\s+(?:\|\s?|\[(지방제거|파지배치)(\d+)\]\s)(.*)$")
BANNER_RE = re.compile(r"^ KPI-(\S+)\s+(.*?)(?:\s+(\d+)차)?\s*$")
STEP_RE = re.compile(r"^\s*[\[(](\d+)/(\d+)[\])]\s*(.*)$")
CAPTURE_RE = re.compile(r"\[캡처\]\s+(\S+)")
RESULT_RE = re.compile(
    r"\[(?:KPI-(\d)\s)?결과\]\s*제\s*(\d+)\s*회\s*(측정|T지방|T파지)\s*:\s*"
    r"(?:제거율|절단영역 IoU)?\s*([-\d.]+)\s*(s|%|도)"
)
CUMUL_RE = re.compile(r"\[(?:KPI-(\d)\s)?누적\]\s*(.*)$")
SUMMARY_ROW_RE = re.compile(r"^\s*제\s*(\d+)\s*회\s+(.*)$")
ANNOTATION_RE = re.compile(r"\s*->\s*(.+?)\s*$")
STATE_RE = re.compile(r"^([A-Z_]+)\s+->\s+([A-Z_]+)\s*$")
NUM = r"([-\d.]+(?:[eE][-+]?\d+)?)"


def parse_ts(text: str) -> datetime:
    """'261016-102007-485' -> datetime (밀리초 포함)."""
    return datetime.strptime(text + "000", "%y%m%d-%H%M%S-%f")


@dataclass
class Line:
    no: int                      # 파일 내 줄 번호(1부터)
    ts: Optional[datetime]
    actor: Optional[str]         # KPI-5: '지방제거' / '파지배치'
    actor_no: Optional[int]
    text: str                    # 시각·구분자를 뗀 본문
    raw: str


@dataclass
class Block:
    """배너 하나로 시작하는 시도(차수) 한 번."""
    kpi: str                     # '1', '2', '3/4', '5', '6', '7'
    title: str
    attempt: Optional[int]       # 배너의 'NN차'
    lines: list[Line] = field(default_factory=list)

    @property
    def start(self) -> Optional[datetime]:
        return next((l.ts for l in self.lines if l.ts), None)

    @property
    def end(self) -> Optional[datetime]:
        return next((l.ts for l in reversed(self.lines) if l.ts), None)


def read_lines(path: Path) -> list[Line]:
    out = []
    # 장비 PC 에서 직접 편집한 파일은 BOM 이 붙을 수 있어 utf-8-sig 로 읽는다.
    with open(path, encoding="utf-8-sig", errors="replace") as fh:
        for no, raw in enumerate(fh, 1):
            raw = raw.rstrip("\r\n")
            m = TS_RE.match(raw)
            if m:
                ts, actor, actor_no, text = m.groups()
                out.append(Line(no, parse_ts(ts), actor, int(actor_no) if actor_no else None, text, raw))
            else:
                out.append(Line(no, None, None, None, raw, raw))
    return out


def split_blocks(lines: list[Line]) -> tuple[list[Line], list[Block]]:
    """(배너 이전 줄들, 배너별 블록 목록)."""
    preamble: list[Line] = []
    blocks: list[Block] = []
    cur: Optional[Block] = None
    for ln in lines:
        m = BANNER_RE.match(ln.raw) if ln.ts is None else None
        if m:
            kpi, title, attempt = m.groups()
            cur = Block(kpi, title.strip(), int(attempt) if attempt else None)
            blocks.append(cur)
        elif cur is None:
            preamble.append(ln)
        else:
            cur.lines.append(ln)
    return preamble, blocks


# ---------------------------------------------------------------- 추출기

def find_results(lines: list[Line]) -> list[dict]:
    """'[결과] 제 N 회 측정 : 값 단위' 줄을 모두 찾는다."""
    out = []
    for ln in lines:
        m = RESULT_RE.search(ln.text)
        if m:
            sub, run, kind, value, unit = m.groups()
            out.append({"sub": sub, "run": int(run), "kind": kind, "value": float(value),
                        "unit": unit, "ts": ln.ts, "line": ln.no,
                        "actor": ln.actor, "actor_no": ln.actor_no})
    return out


def find_cumulative(lines: list[Line]) -> list[dict]:
    """'[누적] n=10회 평균 … 표준편차 …' 줄 (KPI-4 는 평균이 n 앞에 온다)."""
    out = []
    for ln in lines:
        m = CUMUL_RE.search(ln.text)
        if not m:
            continue
        sub, body = m.groups()
        n = re.search(r"n=(\d+)회", body)
        mean = re.search(r"평균\s+" + NUM, body) or re.search(r"절단 정확도\s+" + NUM, body)
        std = re.search(r"표준편차\s+" + NUM, body)
        rng = re.search(r"범위\s+" + NUM + r"\s*~\s*" + NUM, body)
        if n and mean:
            out.append({"sub": sub, "n": int(n.group(1)), "mean": float(mean.group(1)),
                        "std": float(std.group(1)) if std else None,
                        "min": float(rng.group(1)) if rng else None,
                        "max": float(rng.group(2)) if rng else None,
                        "kind": "T지방" if "T지방" in body else "T파지" if "T파지" in body else None,
                        "ts": ln.ts, "line": ln.no})
    return out


def find_captures(lines: list[Line]) -> list[str]:
    out = []
    for ln in lines:
        m = CAPTURE_RE.search(ln.text)
        if m:
            out.append(m.group(1).replace("\\", "/").rsplit("/", 1)[-1])
    return out


def find_summary_rows(lines: list[Line]) -> list[dict]:
    """요약표의 '제 NN 회 …' 행. 같은 블록에 표가 여러 개면(KPI-3/4) 모두 돌려준다.

    손으로 붙인 주석('-> 삭제', '-> 측정 에러')은 note 로 분리한다.
    """
    out = []
    for ln in lines:
        if ln.ts is None or "결과]" in ln.text:
            continue
        m = SUMMARY_ROW_RE.match(ln.text)
        if not m:
            continue
        body = m.group(2)
        note = None
        a = ANNOTATION_RE.search(body)
        if a and "=" not in a.group(1):
            note = a.group(1)
            body = body[:a.start()]
        out.append({"run": int(m.group(1)), "body": body.strip(), "note": note, "line": ln.no})
    return out


def find_steps(lines: list[Line], actor: Optional[str] = None) -> list[dict]:
    """'[n/m] 설명' 또는 '(n/m) 설명' 단계 표시."""
    out = []
    for ln in lines:
        if ln.ts is None or (actor and ln.actor != actor):
            continue
        m = STEP_RE.match(ln.text)
        if m:
            out.append({"idx": int(m.group(1)), "total": int(m.group(2)),
                        "label": m.group(3).strip(), "ts": ln.ts, "line": ln.no})
    return out


def find_states(lines: list[Line], actor: str, actor_no: int) -> list[dict]:
    """KPI-5 파지배치 로봇의 상태 전이 'A -> B'."""
    out = []
    for ln in lines:
        if ln.actor == actor and ln.actor_no == actor_no:
            m = STATE_RE.match(ln.text)
            if m:
                out.append({"from": m.group(1), "to": m.group(2), "ts": ln.ts})
    return out
