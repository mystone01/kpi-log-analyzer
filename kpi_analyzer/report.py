"""보고서 생성: 문서 구조를 한 번 만들고 Markdown / DOCX / CSV 로 내보낸다."""
from __future__ import annotations

import csv
import os
from pathlib import Path

from .charts import mean_steps

KPI_ORDER = ["kpi1", "kpi2", "kpi3", "kpi4", "kpi5", "kpi6", "kpi7"]


def fmt(v, digits: int = 3) -> str:
    if v is None:
        return "-"
    if isinstance(v, int) or (isinstance(v, float) and v.is_integer()):
        return f"{int(v)}"
    return f"{v:.{digits}f}"


def verdict(passed) -> str:
    return "-" if passed is None else "달성" if passed else "미달"


def target_text(r) -> str:
    return f"{r.target:g} {r.metric_unit} {'이하' if r.direction == 'le' else '이상'}"


def detail_columns(r) -> list[str]:
    for m in r.measures:
        keys = [k for k, v in m.details.items() if isinstance(v, (int, float))]
        if keys:
            return keys
    return []


def test_period(results) -> str:
    stamps = [t for r in results for m in r.measures for t in (m.start, m.end) if t]
    if not stamps:
        return "-"
    a, b = min(stamps), max(stamps)
    if a.date() == b.date():
        return f"{a:%Y-%m-%d} {a:%H:%M} ~ {b:%H:%M}"
    return f"{a:%Y-%m-%d %H:%M} ~ {b:%Y-%m-%d %H:%M}"


def build_document(results, warnings, cfg, log_dir, charts: dict, photos: dict | None = None) -> list:
    """보고서 내용을 ('h1'|'h2'|'p'|'table'|'img', …) 목록으로 만든다."""
    results = sorted(results, key=lambda r: KPI_ORDER.index(r.key))
    doc: list = [("h1", cfg["title"])]
    done = [r for r in results if r.passed is not None]
    ok = sum(bool(r.passed) for r in done)
    doc.append(("p", f"로그 폴더: `{Path(log_dir).name}` · 시험 일시: {test_period(results)} · "
                     f"판정: {len(done)}개 지표 중 {ok}개 달성"))

    doc.append(("h2", "1. 종합 결과"))
    rows = []
    for r in results:
        rows.append([f"KPI-{r.key[3:]} {r.name}", r.metric_name, target_text(r),
                     fmt(r.metric_all), fmt(r.metric_applied),
                     f"{len(r.applied)} / {len(r.measures)}", verdict(r.passed)])
    doc.append(("table", ["지표", "판정 지표", "목표", "전체 회차", "제외 적용", "적용/전체 회차", "판정"], rows))
    doc.append(("p", "'전체 회차'는 로그에 기록된 모든 측정을, '제외 적용'은 아래 2절의 회차를 뺀 결과를 뜻한다. "
                     "판정은 '제외 적용' 값으로 한다."))
    if "runs" in charts:
        doc.append(("img", charts["runs"], "KPI 별 회차 측정값 (× = 제외 회차, 점선 = 목표 또는 성공 기준)"))

    doc.append(("h2", "2. 제외·중단 회차"))
    rows = [[f"KPI-{r.key[3:]}", str(m.run), fmt(m.value), m.exclude_reason]
            for r in results for m in r.measures if m.excluded]
    if rows:
        doc.append(("table", ["지표", "회차", "측정값", "제외 사유"], rows))
    else:
        doc.append(("p", "제외한 회차가 없다."))
    aborted = [f"KPI-{r.key[3:]}: {', '.join(str(a) + '차' for a in r.aborted_attempts)}"
               for r in results if r.aborted_attempts]
    if aborted:
        doc.append(("p", "결과 없이 끝난(중단된) 시도 — " + " / ".join(aborted)))

    doc.append(("h2", "3. 이상치"))
    rows = [[f"KPI-{r.key[3:]}", str(m.run) if r.key != "kpi7" else m.details["image"], fmt(m.value),
             fmt(r.stats_all.get("median")), "제외됨" if m.excluded else "포함됨"]
            for r in results for m in r.measures if m.outlier]
    if rows:
        doc.append(("p", f"중앙값에서 크게 벗어난 측정(수정 Z 점수 > {cfg['outlier_modified_z']:g}). "
                         "이상치는 표시만 하고 자동으로 제외하지 않는다."))
        doc.append(("table", ["지표", "회차", "측정값", "중앙값", "처리"], rows))
    else:
        doc.append(("p", "이상치로 표시된 측정이 없다."))

    doc.append(("h2", "4. 검산"))
    doc.append(("p", "회차 측정값으로 다시 계산한 통계를 로그에 기록된 누적 통계·계산식과 대조한 결과."))
    rows = [[f"KPI-{r.key[3:]}", str(len(r.checks)), str(sum(c["ok"] for c in r.checks)),
             str(sum(not c["ok"] for c in r.checks))] for r in results if r.checks]
    doc.append(("table", ["지표", "대조 항목 수", "일치", "불일치"], rows))
    bad = [[f"KPI-{r.key[3:]}", c["item"], fmt(c["log"], 4), fmt(c["calc"], 4)]
           for r in results for c in r.checks if not c["ok"]]
    if bad:
        doc.append(("table", ["지표", "불일치 항목", "로그 기록", "재계산"], bad))
    doc.append(("p", "항목별 값은 `csv/checks.csv` 에 있다."))

    doc.append(("h2", "5. 지표별 상세"))
    for r in results:
        doc.append(("h3", f"KPI-{r.key[3:]} {r.name} — {verdict(r.passed)}"))
        s, a = r.stats_all, r.stats_applied
        if a.get("n"):
            doc.append(("p", f"{r.metric_name} {fmt(r.metric_applied)} {r.metric_unit} (목표 {target_text(r)}). "
                             f"적용 {a['n']}회: 평균 {fmt(a['mean'])}, 표준편차 {fmt(a['std'])}, "
                             f"범위 {fmt(a['min'])} ~ {fmt(a['max'])} {r.unit}. "
                             f"전체 {s['n']}회: 평균 {fmt(s['mean'])}, 표준편차 {fmt(s['std'])}."))
        for note in r.notes:
            doc.append(("p", "참고: " + note))
        if r.key == "kpi7":
            e = r.extra
            doc.append(("p", f"픽셀 집계 IoU {fmt(e.get('pixel_iou'), 4)}. 이미지 {len(r.measures)}장 중 "
                             f"{e.get('miss_dominant', 0)}장에서 미검출 면적이 과검출보다 컸다 "
                             f"(미검출 합 {fmt(e.get('miss_total'))} px², 과검출 합 {fmt(e.get('over_total'))} px²)."))
            worst = sorted(r.measures, key=lambda m: m.value)[:5]
            doc.append(("table", ["IoU 낮은 이미지", "IoU", "라벨 px²", "추론 px²", "미검출 px²", "과검출 px²"],
                        [[m.details["image"], fmt(m.value), fmt(m.details["label"]), fmt(m.details["pred"]),
                          fmt(m.details["miss"]), fmt(m.details["over"])] for m in worst]))
            if "kpi7" in charts:
                doc.append(("img", charts["kpi7"], "KPI-7 이미지별 IoU 와 미검출·과검출 면적"))
            continue
        cols = detail_columns(r)
        head = ["회차", "차수", f"측정값 ({r.unit})"] + cols + ["이상치", "제외"]
        rows = []
        for m in r.measures:
            rows.append([str(m.run), "-" if m.attempt is None else str(m.attempt), fmt(m.value)]
                        + [fmt(m.details.get(c)) for c in cols]
                        + ["예" if m.outlier else "", m.exclude_reason if m.excluded else ""])
        doc.append(("table", head, rows))
        if r.key == "kpi4" and "kpi4" in charts:
            doc.append(("img", charts["kpi4"], "KPI-4 회차별 절단 영역 구성"))
        if r.key == "kpi5" and "kpi5_steps" in charts:
            doc.append(("img", charts["kpi5_steps"], "KPI-5 단계별 평균 소요시간"))
        steps = mean_steps(r.applied, lambda m: m.steps)
        steps = [s_ for s_ in steps if s_[1] >= 0.05]
        if steps:
            total = sum(x[1] for x in steps)
            doc.append(("table", ["단계", "평균 소요시간 (s)", "비중 (%)"],
                        [[lab, fmt(sec, 2), fmt(100 * sec / total, 1)] for lab, sec in steps]))
        for cap in (photos or {}).get(r.key, []):
            doc.append(("img", cap, cap.name))

    if warnings:
        doc.append(("h2", "6. 분석 중 경고"))
        for w in warnings:
            doc.append(("p", "- " + w))
    return doc


# ---------------------------------------------------------------- 내보내기

def md_cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def to_markdown(doc: list, out_path: Path) -> Path:
    lines = []
    for item in doc:
        kind = item[0]
        if kind in ("h1", "h2", "h3"):
            lines += ["#" * int(kind[1]) + " " + item[1], ""]
        elif kind == "p":
            lines += [item[1], ""]
        elif kind == "table":
            head, rows = item[1], item[2]
            lines.append("| " + " | ".join(map(md_cell, head)) + " |")
            lines.append("|" + "|".join(" --- " for _ in head) + "|")
            lines += ["| " + " | ".join(map(md_cell, row)) + " |" for row in rows]
            lines.append("")
        elif kind == "img":
            rel = os.path.relpath(item[1], out_path.parent).replace(os.sep, "/")
            lines += [f"![{item[2]}]({rel})", "", f"*{item[2]}*", ""]
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


def to_docx(doc: list, out_path: Path) -> Path | None:
    """python-docx 가 설치되어 있을 때만 DOCX 를 만든다."""
    try:
        from docx import Document
        from docx.shared import Cm, Pt
    except ImportError:
        return None
    d = Document()
    normal = d.styles["Normal"]
    normal.font.size = Pt(10)
    try:                                   # 한글이 맑은 고딕으로 나오도록 동아시아 글꼴 지정
        from docx.oxml.ns import qn
        normal.element.rPr.rFonts.set(qn("w:eastAsia"), "맑은 고딕")
    except Exception:
        pass
    for item in doc:
        kind = item[0]
        if kind in ("h1", "h2", "h3"):
            d.add_heading(item[1], level=int(kind[1]) - 1 if kind != "h1" else 0)
        elif kind == "p":
            d.add_paragraph(item[1].replace("`", ""))
        elif kind == "table":
            head, rows = item[1], item[2]
            t = d.add_table(rows=1, cols=len(head))
            t.style = "Light Grid Accent 1"
            for cell, text in zip(t.rows[0].cells, head):
                cell.text = str(text)
            for row in rows:
                for cell, text in zip(t.add_row().cells, row):
                    cell.text = str(text)
            d.add_paragraph()
        elif kind == "img":
            d.add_picture(str(item[1]), width=Cm(16))
            d.add_paragraph(item[2]).italic = True
    d.save(str(out_path))
    return out_path


def write_csv(path: Path, head: list, rows: list) -> Path:
    # 엑셀에서 한글이 깨지지 않도록 BOM 을 붙인 UTF-8 로 쓴다.
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(head)
        w.writerows(rows)
    return path


def export_csv(results, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    made = []
    results = sorted(results, key=lambda r: KPI_ORDER.index(r.key))
    made.append(write_csv(out_dir / "summary.csv",
                          ["kpi", "name", "metric", "unit", "target", "direction", "value_all",
                           "value_applied", "n_all", "n_applied", "passed"],
                          [[r.key, r.name, r.metric_name, r.metric_unit, r.target, r.direction,
                            r.metric_all, r.metric_applied, len(r.measures), len(r.applied), r.passed]
                           for r in results]))
    for r in results:
        cols = detail_columns(r)
        if r.key == "kpi7":
            head = ["no", "image", "iou", "label_px", "pred_px", "inter_px", "miss_px", "over_px", "outlier"]
            rows = [[m.run, m.details["image"], round(m.value, 6), m.details["label"], m.details["pred"],
                     m.details["inter"], m.details["miss"], m.details["over"], m.outlier] for m in r.measures]
        else:
            head = ["run", "attempt", "value", "unit"] + cols + ["start", "end", "has_block", "outlier",
                                                                 "excluded", "exclude_reason", "captures"]
            rows = [[m.run, m.attempt, m.value, r.unit] + [m.details.get(c) for c in cols]
                    + [m.start, m.end, m.has_block, m.outlier, m.excluded, m.exclude_reason,
                       ";".join(m.captures)] for m in r.measures]
        made.append(write_csv(out_dir / f"{r.key}_runs.csv", head, rows))
    step_rows = []
    for r in results:
        for m in r.measures:
            for label, sec in m.steps:
                step_rows.append([r.key, m.run, "main", label, round(sec, 3)])
            for label, sec in m.details.get("grip_steps", []):
                step_rows.append([r.key, m.run, "파지배치", label, round(sec, 3)])
    made.append(write_csv(out_dir / "steps.csv", ["kpi", "run", "actor", "step", "seconds"], step_rows))
    made.append(write_csv(out_dir / "checks.csv", ["kpi", "item", "log", "calc", "ok"],
                          [[r.key, c["item"], c["log"], c["calc"], c["ok"]] for r in results for c in r.checks]))
    return made


def compare_table(a_results, b_results, name_a: str, name_b: str) -> str:
    """두 시험(예: 설계 변경 전·후)의 판정 값을 나란히 놓은 Markdown 표."""
    a = {r.key: r for r in a_results}
    b = {r.key: r for r in b_results}
    lines = [f"| 지표 | 목표 | {name_a} | {name_b} | 변화 | 방향 |", "| --- | --- | --- | --- | --- | --- |"]
    for key in KPI_ORDER:
        ra, rb = a.get(key), b.get(key)
        r = ra or rb
        if not r:
            continue
        va = ra.metric_applied if ra else None
        vb = rb.metric_applied if rb else None
        if va is None or vb is None:
            change, trend = "-", "-"
        else:
            diff = vb - va
            better = diff < 0 if r.direction == "le" else diff > 0
            change = f"{diff:+.3f}"
            trend = "변화 없음" if abs(diff) < 1e-9 else "개선" if better else "악화"
        na = f" (n={len(ra.applied)})" if ra else ""
        nb = f" (n={len(rb.applied)})" if rb else ""
        lines.append(f"| KPI-{key[3:]} {r.name} | {target_text(r)} | {fmt(va)}{na} | {fmt(vb)}{nb} | {change} | {trend} |")
    return "\n".join(lines) + "\n"
