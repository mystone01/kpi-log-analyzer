"""KPI 별 로그 해석: 회차 측정값, 제외 처리, 통계, 검산, 단계별 소요시간."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from statistics import mean, median, stdev
from typing import Optional

from . import logparse as lp

LOG_PATTERNS = {            # 파일 이름 앞부분 -> 파일 종류
    "kpi1": "kpi1_*log.txt", "kpi2": "kpi2_*log.txt", "kpi3_4": "kpi3_4_*log.txt",
    "kpi5": "kpi5_*log.txt", "kpi6": "kpi6_*log.txt", "kpi7": "kpi7_*log.txt",
}
N = lp.NUM


@dataclass
class Measure:
    run: int                              # 로그의 '제 N 회'
    value: float
    attempt: Optional[int] = None         # 배너의 'NN차'
    has_block: bool = True                # 시험 블록(단계·캡처 증적)이 파일에 있는가
    start: object = None
    end: object = None
    captures: list = field(default_factory=list)
    details: dict = field(default_factory=dict)
    note: Optional[str] = None            # 로그에 손으로 붙인 주석
    excluded: bool = False
    exclude_reason: str = ""
    outlier: bool = False
    steps: list = field(default_factory=list)   # [(label, seconds)]


@dataclass
class KpiResult:
    key: str
    name: str
    unit: str                             # 회차 측정값의 단위
    metric_name: str                      # 판정에 쓰는 지표 이름
    metric_unit: str
    target: float
    direction: str
    source: str = ""
    measures: list = field(default_factory=list)
    aborted_attempts: list = field(default_factory=list)
    metric_all: Optional[float] = None
    metric_applied: Optional[float] = None
    passed: Optional[bool] = None
    stats_all: dict = field(default_factory=dict)
    stats_applied: dict = field(default_factory=dict)
    checks: list = field(default_factory=list)   # [{'item','log','calc','ok'}]
    notes: list = field(default_factory=list)    # 보고서에 적을 특이사항
    extra: dict = field(default_factory=dict)

    @property
    def applied(self):
        return [m for m in self.measures if not m.excluded]


# ---------------------------------------------------------------- 공통 도구

def describe(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    return {"n": len(values), "mean": mean(values),
            "std": stdev(values) if len(values) > 1 else 0.0,   # 로그와 같은 표본표준편차
            "min": min(values), "max": max(values), "median": median(values)}


def flag_outliers(measures: list[Measure], limit: float) -> None:
    """MAD 기반 수정 Z 점수. 평균·표준편차는 이상치 자신에게 끌려가므로 쓰지 않는다."""
    vals = [m.value for m in measures]
    if len(vals) < 4:
        return
    med = median(vals)
    mad = median(abs(v - med) for v in vals)
    if mad == 0:
        return
    for m in measures:
        m.outlier = abs(0.6745 * (m.value - med) / mad) > limit


def close(a: Optional[float], b: Optional[float], rel: float = 5e-4, abs_tol: float = 5e-4) -> bool:
    if a is None or b is None:
        return False
    return math.isclose(a, b, rel_tol=rel, abs_tol=abs_tol)


def add_check(res: KpiResult, item: str, log_value, calc_value, rel: float = 5e-4, abs_tol: float = 5e-4) -> None:
    if log_value is None:
        return
    res.checks.append({"item": item, "log": log_value, "calc": calc_value,
                       "ok": close(log_value, calc_value, rel, abs_tol)})


def judge(value: Optional[float], target: float, direction: str) -> Optional[bool]:
    if value is None:
        return None
    return value <= target if direction == "le" else value >= target


def short_label(text: str) -> str:
    text = re.split(r"\s+—\s+|\s{2,}▶|\s+\(", text)[0].strip()
    text = re.sub(r"^준비$", "준비", text)
    return text[:28]


def last_session(items: list, run_of) -> tuple[list, int]:
    """시험 프로그램을 다시 시작하면 '제 N 회' 가 1부터 다시 센다.

    회차 번호가 늘지 않는 지점을 세션 경계로 보고 마지막 세션만 돌려준다.
    (마지막 세션, 세션 수)
    """
    sessions: list[list] = []
    prev = None
    for it in items:
        run = run_of(it)
        if prev is None or run <= prev:
            sessions.append([])
        sessions[-1].append(it)
        prev = run
    return (sessions[-1] if sessions else []), len(sessions)


SESSION_NOTE = "로그에 시험 세션이 {n}개 있어(회차 번호가 1부터 다시 시작) 마지막 세션만 분석함"


def segment_durations(markers: list[tuple[str, object]]) -> list[tuple[str, float]]:
    """시각순 표지(label, ts) 사이의 간격. 마지막 표지는 끝 시각으로만 쓴다."""
    out = []
    for (label, t0), (_, t1) in zip(markers, markers[1:]):
        out.append((label, (t1 - t0).total_seconds()))
    return out


def step_markers(lines, actor=None) -> list[tuple[str, object]]:
    """단계 번호별 첫 등장 시각. 같은 번호가 여러 번 나오면(진행 메시지) 첫 줄만 쓴다."""
    seen, out = set(), []
    for s in lp.find_steps(lines, actor):
        if s["idx"] not in seen:
            seen.add(s["idx"])
            label = short_label(s["label"])
            out.append((f"{s['idx']}/{s['total']} {label}", s["ts"]))
    return out


def apply_exclusions(measures: list[Measure], cfg: dict, key: str) -> None:
    listed = {int(e["run"]): e.get("reason", "설정 파일 지정") for e in cfg["exclusions"].get(key, [])}
    for m in measures:
        if m.run in listed:
            m.excluded, m.exclude_reason = True, listed[m.run]
        elif m.note and cfg["use_log_annotations"]:
            m.excluded, m.exclude_reason = True, f"로그 주석: {m.note}"
        elif not m.has_block and cfg["exclude_runs_without_evidence"]:
            m.excluded, m.exclude_reason = True, "시험 블록(단계·캡처 증적) 없음"


def finish_mean_kpi(res: KpiResult, cfg: dict) -> None:
    flag_outliers(res.measures, cfg["outlier_modified_z"])
    res.stats_all = describe([m.value for m in res.measures])
    res.stats_applied = describe([m.value for m in res.applied])
    res.metric_all = res.stats_all.get("mean")
    res.metric_applied = res.stats_applied.get("mean")
    res.passed = judge(res.metric_applied, res.target, res.direction)


def new_result(key: str, cfg: dict, unit: str, metric_name: str, path: Path) -> KpiResult:
    k = cfg["kpis"][key]
    return KpiResult(key=key, name=k["name"], unit=unit, metric_name=metric_name,
                     metric_unit=k["unit"], target=k["target"], direction=k["direction"],
                     source=path.name)


# ---------------------------------------------------------------- 일반형 (KPI 1·2·3·4·6)

SUMMARY_PARSERS = {
    "kpi1": (rf"T {N} s\s+D {N} mm\s+v {N} mm/s", ["T", "D", "v"], "T"),
    "kpi2": (rf"T {N} s\s+L {N} mm\s+v {N} mm/s", ["T", "L", "v"], "T"),
    "kpi3": (rf"F {N} px²\s+H {N} px²\s+R = .*?= {N} %", ["F", "H", "R"], "R"),
    "kpi4": (rf"교집합 {N}\s+과절단 {N}\s+미절단 {N} px²\s+IoU {N} %", ["교집합", "과절단", "미절단", "IoU"], "IoU"),
    "kpi6": (rf"θ용기 {N}°\s+θ등심 {N}°\s+Δθ {N}°", ["θ용기", "θ등심", "Δθ"], "Δθ"),
}


def last_summary_table(blocks, key: str) -> dict[int, dict]:
    """마지막으로 기록된 요약표(가장 많은 회차를 담고 있다)를 {회차: 행} 으로."""
    pat, names, _ = SUMMARY_PARSERS[key]
    for blk in reversed(blocks):
        table = {}
        for row in lp.find_summary_rows(blk.lines):
            m = re.search(pat, row["body"])
            if m:
                table[row["run"]] = {"details": dict(zip(names, map(float, m.groups()))),
                                     "note": row["note"]}
        if table:
            return table
    return {}


def build_generic(key: str, path: Path, cfg: dict, sub: Optional[str] = None,
                  unit: str = "s", metric_name: str = "평균") -> KpiResult:
    res = new_result(key, cfg, unit, metric_name, path)
    _, blocks = lp.split_blocks(lp.read_lines(path))
    table = last_summary_table(blocks, key)
    value_field = SUMMARY_PARSERS[key][2]
    cumul = None
    for blk in blocks:
        results = [r for r in lp.find_results(blk.lines) if r["sub"] == sub]
        cums = [c for c in lp.find_cumulative(blk.lines) if c["sub"] == sub]
        if not results:
            res.aborted_attempts.append(blk.attempt)
            continue
        r = results[-1]
        cumul = cums[-1] if cums else cumul
        markers = step_markers(blk.lines) + [("끝", r["ts"])]
        res.measures.append(Measure(run=r["run"], value=r["value"], attempt=blk.attempt,
                                    start=blk.start, end=r["ts"],
                                    captures=lp.find_captures(blk.lines),
                                    steps=segment_durations(markers)))
    res.measures, n_sessions = last_session(res.measures, lambda m: m.run)
    if n_sessions > 1:
        res.notes.append(SESSION_NOTE.format(n=n_sessions))
    have = {m.run for m in res.measures}
    for run, row in table.items():                 # 요약표에만 있는 회차
        if run not in have:
            res.measures.append(Measure(run=run, value=row["details"][value_field], has_block=False))
    res.measures.sort(key=lambda m: m.run)
    mismatch = 0
    for m in res.measures:
        row = table.get(m.run)
        if row:
            m.details, m.note = row["details"], row["note"]
            if not close(m.value, row["details"][value_field], rel=0, abs_tol=0.006):
                mismatch += 1
    res.extra["summary_mismatch"] = mismatch
    res.extra["log_cumulative"] = cumul
    return res


def check_against_log(res: KpiResult) -> None:
    """내가 다시 계산한 전체 통계와 로그에 적힌 누적 통계를 대조한다."""
    c = res.extra.get("log_cumulative")
    s = res.stats_all
    if not c or not s.get("n"):
        return
    add_check(res, "측정 횟수 n", c["n"], s["n"], abs_tol=0)
    add_check(res, "평균", c["mean"], s["mean"])
    add_check(res, "표준편차", c["std"], s["std"], rel=5e-3, abs_tol=5e-4)
    add_check(res, "최솟값", c["min"], s["min"], abs_tol=6e-3)
    add_check(res, "최댓값", c["max"], s["max"], abs_tol=6e-3)
    if res.extra.get("summary_mismatch") is not None:
        res.checks.append({"item": "회차 결과 줄과 요약표 값 불일치 건수", "log": 0,
                           "calc": res.extra["summary_mismatch"],
                           "ok": res.extra["summary_mismatch"] == 0})


def build_kpi1(path, cfg):
    res = build_generic("kpi1", path, cfg, unit="s", metric_name="평균 소요시간")
    apply_exclusions(res.measures, cfg, "kpi1")
    finish_mean_kpi(res, cfg)
    check_against_log(res)
    return [res]


def build_kpi2(path, cfg):
    res = build_generic("kpi2", path, cfg, unit="s", metric_name="평균 절단시간")
    apply_exclusions(res.measures, cfg, "kpi2")
    finish_mean_kpi(res, cfg)
    check_against_log(res)
    return [res]


def build_kpi3_4(path, cfg):
    k3 = build_generic("kpi3", path, cfg, sub="3", unit="%", metric_name="평균 제거율")
    k4 = build_generic("kpi4", path, cfg, sub="4", unit="%", metric_name="IoU 평균")
    notes = {m.run: m.note for m in k3.measures + k4.measures if m.note}
    for res in (k3, k4):                       # 주석은 KPI-4 표에만 붙어 있어도 같은 시료이므로 공유
        for m in res.measures:
            m.note = notes.get(m.run)
        apply_exclusions(res.measures, cfg, "kpi3_4")
        finish_mean_kpi(res, cfg)
        check_against_log(res)
    bad = 0
    for m in k3.measures:                      # 계산식 재현: R = min(100, 100·H/F)
        d = m.details
        if d and not close(min(100.0, 100 * d["H"] / d["F"]), m.value, rel=0, abs_tol=0.01):
            bad += 1
    k3.checks.append({"item": "R = 100×H/F 재계산 불일치 건수", "log": 0, "calc": bad, "ok": bad == 0})
    bad = 0
    for m in k4.measures:                      # IoU = 교집합 / (교집합+과절단+미절단)
        d = m.details
        if d:
            union = d["교집합"] + d["과절단"] + d["미절단"]
            if not close(100 * d["교집합"] / union, m.value, rel=0, abs_tol=0.01):
                bad += 1
    k4.checks.append({"item": "IoU 재계산 불일치 건수", "log": 0, "calc": bad, "ok": bad == 0})
    return [k3, k4]


def build_kpi6(path, cfg):
    res = build_generic("kpi6", path, cfg, unit="도", metric_name="배치 성공률")
    apply_exclusions(res.measures, cfg, "kpi6")
    flag_outliers(res.measures, cfg["outlier_modified_z"])
    limit = cfg["placement_angle_limit_deg"]

    def rate(ms):
        return 100 * sum(m.value <= limit for m in ms) / len(ms) if ms else None

    res.stats_all = describe([m.value for m in res.measures])
    res.stats_applied = describe([m.value for m in res.applied])
    res.metric_all, res.metric_applied = rate(res.measures), rate(res.applied)
    res.passed = judge(res.metric_applied, res.target, res.direction)
    res.extra["angle_limit"] = limit
    check_against_log(res)
    bad = 0
    for m in res.measures:                     # Δθ = |θ용기 − θ등심|, 90° 넘으면 180° − Δθ
        d = m.details
        if d:
            diff = abs(d["θ용기"] - d["θ등심"])
            diff = 180 - diff if diff > 90 else diff
            if not close(diff, m.value, rel=0, abs_tol=0.01):
                bad += 1
    res.checks.append({"item": "Δθ 재계산 불일치 건수", "log": 0, "calc": bad, "ok": bad == 0})
    return [res]


# ---------------------------------------------------------------- KPI-5 생산성

KPI5_EVENTS = [("시퀀스 시작", "자동 절단 시퀀스 시작"), ("절단 완료·복귀", "절단 완료"),
               ("종료 캡처 후 핸드오프 대기", "종료 캡처 —"), ("끝", "핸드오프 완료")]


def build_kpi5(path, cfg):
    res = new_result("kpi5", cfg, "s", "생산성", path)
    lines = lp.read_lines(path)
    _, blocks = lp.split_blocks(lines)
    all_lines = [l for b in blocks for l in b.lines]
    fat, grip = {}, {}
    found = lp.find_results(all_lines)
    for actor, store in (("지방제거", fat), ("파지배치", grip)):
        # 구형 로그는 'T지방/T파지' 대신 '측정' 이라고만 적으므로 줄 머리의 로봇 이름으로 구분한다.
        mine = [r for r in found if r["kind"] == ("T지방" if actor == "지방제거" else "T파지")
                or (r["kind"] == "측정" and r["actor"] == actor)]
        mine, n_sessions = last_session(mine, lambda r: r["run"])
        store.update({r["run"]: r for r in mine})
    if n_sessions > 1:
        res.notes.append(SESSION_NOTE.format(n=n_sessions))
    for run in sorted(set(fat) | set(grip)):
        f, g = fat.get(run), grip.get(run)
        if not (f and g):
            res.aborted_attempts.append(run)
            continue
        own = [l for l in all_lines if l.actor == "지방제거" and l.actor_no == f["actor_no"]]
        markers = step_markers(own, "지방제거")
        for label, needle in KPI5_EVENTS:
            hit = next((l for l in own if needle in l.text), None)
            if hit:
                markers.append((label, hit.ts))
        markers.sort(key=lambda x: x[1])
        states = lp.find_states(all_lines, "파지배치", g["actor_no"])
        gown = [l for l in all_lines if l.actor == "파지배치" and l.actor_no == g["actor_no"]]
        g0 = next((l.ts for l in gown if "계측 시작" in l.text), None)
        gm = [(s["to"], s["ts"]) for s in states if g0 and g0 <= s["ts"] <= g["ts"]] + [("끝", g["ts"])]
        m = Measure(run=run, value=max(f["value"], g["value"]), attempt=f["actor_no"],
                    start=own[0].ts if own else None, end=g["ts"],
                    captures=lp.find_captures(own + gown),
                    details={"T지방": f["value"], "T파지": g["value"]},
                    steps=segment_durations(markers))
        m.details["grip_steps"] = segment_durations(gm)
        res.measures.append(m)
    apply_exclusions(res.measures, cfg, "kpi5")
    flag_outliers(res.measures, cfg["outlier_modified_z"])

    def productivity(ms):
        """P(팩/hr) = 3600 × N / (Σ Tᵢ + 마지막 등심의 T파지)."""
        if not ms:
            return None
        return 3600 * len(ms) / (sum(m.value for m in ms) + ms[-1].details["T파지"])

    res.stats_all = describe([m.value for m in res.measures])
    res.stats_applied = describe([m.value for m in res.applied])
    res.metric_all, res.metric_applied = productivity(res.measures), productivity(res.applied)
    res.passed = judge(res.metric_applied, res.target, res.direction)
    logged = None
    for l in all_lines:                        # 로그의 '[생산성] … P = … = 1.031 팩/분'
        mm = re.search(rf"\[생산성\] N=(\d+).*=\s*{N} 팩/분", l.text)
        if mm:
            logged = (int(mm.group(1)), float(mm.group(2)))
    if logged:
        add_check(res, "처리 개수 N", logged[0], len(res.measures), abs_tol=0)
        add_check(res, "생산성 (팩/분)", logged[1], res.metric_all / 60, abs_tol=6e-4)
    for kind, key in (("T지방", "T지방"), ("T파지", "T파지")):
        cums = [c for c in lp.find_cumulative(all_lines) if c["kind"] == kind]
        if cums:
            add_check(res, f"{kind} 평균", cums[-1]["mean"], mean(m.details[key] for m in res.measures))
    return [res]


# ---------------------------------------------------------------- KPI-7 비전 인식 정확도

IMG_RE = re.compile(rf"^\s*(\S+\.(?:jpg|png))\s+라벨 {N} px²\s+추론 {N} px²\s+교집합 {N} px²\s+\(미검출 {N}, 과검출 {N}\)")


def build_kpi7(path, cfg):
    res = new_result("kpi7", cfg, "IoU", "지방 mIoU", path)
    _, blocks = lp.split_blocks(lp.read_lines(path))
    chosen, images = None, []
    for blk in reversed(blocks):               # 여러 번 돌렸으면 마지막 실행을 쓴다
        images = []
        for l in blk.lines:
            m = IMG_RE.match(l.text)
            if m:
                name, label, pred, inter, miss, over = m.group(1), *map(float, m.groups()[1:])
                images.append({"image": name, "label": label, "pred": pred, "inter": inter,
                               "miss": miss, "over": over,
                               "iou": inter / (label + pred - inter)})
        if images:
            chosen = blk
            break
    if len(blocks) > 1:
        res.notes.append(f"로그에 평가 실행이 {len(blocks)}번 기록되어 마지막 실행만 분석함")
    for i, im in enumerate(images, 1):
        res.measures.append(Measure(run=i, value=im["iou"], details=im))
    flag_outliers(res.measures, cfg["outlier_modified_z"])
    res.stats_all = res.stats_applied = describe([m.value for m in res.measures])
    res.metric_all = res.metric_applied = res.stats_all.get("mean")
    res.passed = judge(res.metric_applied, res.target, res.direction)
    if images:
        inter = sum(i["inter"] for i in images)
        union = sum(i["label"] + i["pred"] - i["inter"] for i in images)
        res.extra["pixel_iou"] = inter / union
        res.extra["miss_total"] = sum(i["miss"] for i in images)
        res.extra["over_total"] = sum(i["over"] for i in images)
        res.extra["miss_dominant"] = sum(i["miss"] > i["over"] for i in images)
    if chosen:
        for l in chosen.lines:
            m = re.search(rf"\[결과\] 이미지 (\d+)장\s+지방 mIoU {N}\s+\(최소 {N} / 최대 {N}\)", l.text)
            if m:
                add_check(res, "이미지 수", int(m.group(1)), len(images), abs_tol=0)
                add_check(res, "mIoU", float(m.group(2)), res.metric_all, abs_tol=6e-5)
                add_check(res, "최소 IoU", float(m.group(3)), res.stats_all["min"], abs_tol=6e-4)
                add_check(res, "최대 IoU", float(m.group(4)), res.stats_all["max"], abs_tol=6e-4)
            m = re.search(rf"픽셀 집계 IoU {N}", l.text)
            if m:
                add_check(res, "픽셀 집계 IoU", float(m.group(1)), res.extra["pixel_iou"], abs_tol=6e-5)
            m = re.search(r"모델 (\S+)", l.text)
            if m and "model" not in res.extra:
                res.extra["model"] = m.group(1)
    return [res]


BUILDERS = {"kpi1": build_kpi1, "kpi2": build_kpi2, "kpi3_4": build_kpi3_4,
            "kpi5": build_kpi5, "kpi6": build_kpi6, "kpi7": build_kpi7}


def analyze_dir(log_dir: str | Path, cfg: dict) -> tuple[list[KpiResult], list[str]]:
    """폴더 안의 KPI 로그를 모두 분석한다. (결과 목록, 경고 목록)."""
    log_dir = Path(log_dir)
    results, warnings = [], []
    for kind, pattern in LOG_PATTERNS.items():
        files = sorted(log_dir.glob(pattern))
        if not files:
            warnings.append(f"{kind}: '{pattern}' 로그 파일이 없어 건너뜀")
            continue
        if len(files) > 1:
            warnings.append(f"{kind}: 로그가 {len(files)}개라 첫 파일({files[0].name})만 사용")
        try:
            built = BUILDERS[kind](files[0], cfg)
        except Exception as exc:                     # 한 파일이 깨져도 나머지는 계속 분석
            warnings.append(f"{kind}: {files[0].name} 해석 실패 — {type(exc).__name__}: {exc}")
            continue
        for res in built:
            if not res.measures:
                warnings.append(f"{res.key}: 측정 결과를 찾지 못함 ({files[0].name})")
            results.append(res)
    return results, warnings
