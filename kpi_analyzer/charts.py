"""그래프 생성 (matplotlib, PNG)."""
from __future__ import annotations

from collections import OrderedDict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")                      # 화면 없는 환경(서버, CI)에서도 그리기
import matplotlib.pyplot as plt
from matplotlib import font_manager

# 색: 계열 구분용 3색 + 중립색. 제외·이상치는 색만이 아니라 표식 모양과 글자로도 구분한다.
BLUE, ORANGE, AQUA = "#2a78d6", "#eb6834", "#1baf7a"
INK, MUTED, GRID, SURFACE = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
# 리눅스의 Noto CJK 는 글꼴 묶음(.ttc)이라 matplotlib 에는 첫 글꼴 이름인 'Noto Sans CJK JP' 로만
# 등록된다. 이름은 JP 지만 한글 글리프가 들어 있으므로 후보에 넣는다.
KOREAN_FONTS = ["Malgun Gothic", "AppleGothic", "NanumGothic", "Noto Sans CJK KR", "Noto Sans KR",
                "NanumBarunGothic", "Gulim", "Noto Sans CJK JP"]
_has_korean = False


def setup_fonts() -> bool:
    """한글 글꼴을 찾아 설정한다. 없으면 그래프 글자를 영어로 바꾼다."""
    global _has_korean
    installed = {f.name for f in font_manager.fontManager.ttflist}
    found = next((f for f in KOREAN_FONTS if f in installed), None)
    if found:
        plt.rcParams["font.family"] = [found, "DejaVu Sans"]
    _has_korean = found is not None
    plt.rcParams.update({
        "axes.unicode_minus": False, "figure.facecolor": SURFACE, "axes.facecolor": SURFACE,
        "savefig.facecolor": SURFACE, "axes.edgecolor": GRID, "axes.labelcolor": MUTED,
        "xtick.color": MUTED, "ytick.color": MUTED, "text.color": INK,
        "axes.spines.top": False, "axes.spines.right": False,
        "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
        "axes.titlesize": 11, "axes.titleweight": "bold", "axes.titlelocation": "left",
        "font.size": 9, "legend.frameon": False,
    })
    return _has_korean


def T(ko: str, en: str) -> str:
    return ko if _has_korean else en


EN_NAMES = {"kpi1": "Positioning time", "kpi2": "Cutting time", "kpi3": "Fat removal rate",
            "kpi4": "Cutting accuracy (IoU)", "kpi5": "Cycle time", "kpi6": "Placement angle error",
            "kpi7": "Fat IoU"}
EN_UNITS = {"도": "deg", "팩/hr": "packs/hr"}


def _save(fig, path: Path) -> Path:
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return path


def _unit(u: str) -> str:
    return u if _has_korean else EN_UNITS.get(u, u)


def runs_overview(results, out: Path, cfg: dict) -> Path | None:
    """KPI 별 회차 측정값. 한 KPI 가 한 칸(축 눈금이 서로 달라 한 축에 겹치지 않는다)."""
    shown = [r for r in results if r.key != "kpi7" and r.measures]
    if not shown:
        return None
    cols = 3 if len(shown) > 4 else 2 if len(shown) > 1 else 1
    rows = -(-len(shown) // cols)
    fig, axes = plt.subplots(rows, cols, figsize=(4.3 * cols, 3.1 * rows), squeeze=False)
    for ax, r in zip(axes.flat, shown):
        used = [m for m in r.measures if not m.excluded]
        skipped = [m for m in r.measures if m.excluded]
        ax.plot([m.run for m in used], [m.value for m in used], color=BLUE, lw=2, marker="o",
                ms=6, mec=SURFACE, mew=1.5, label=T("적용 회차", "Used run"))
        if skipped:
            ax.plot([m.run for m in skipped], [m.value for m in skipped], ls="none", marker="x",
                    ms=8, mew=2, color=MUTED, label=T("제외 회차", "Excluded run"))
        for m in r.measures:
            if m.outlier and not m.excluded:       # 제외 회차는 이미 × 로 표시된다
                ax.annotate(T("이상치", "outlier"), (m.run, m.value), textcoords="offset points",
                            xytext=(6, 6), fontsize=8, color=MUTED)
        # 목표선: 회차 값과 같은 단위일 때만 긋는다 (KPI-5·6 은 판정 지표의 단위가 다르다)
        limit = r.target if r.key in ("kpi1", "kpi2", "kpi3", "kpi4") else \
            cfg["placement_angle_limit_deg"] if r.key == "kpi6" else None
        vals = [m.value for m in r.measures]
        if limit is not None:
            lo, hi = min(vals + [limit]), max(vals + [limit])
            if hi - lo <= 6 * max(max(vals) - min(vals), 1e-9) or r.key in ("kpi3", "kpi4", "kpi6"):
                ax.axhline(limit, color=ORANGE, lw=1.5, ls="--")
                word = T("목표", "target") if r.key != "kpi6" else T("성공 기준", "limit")
                ax.annotate(f"{word} {limit:g}", (0, limit), xycoords=("axes fraction", "data"),
                            xytext=(3, 4), textcoords="offset points", ha="left",
                            fontsize=8, color=MUTED)
        name = r.name if _has_korean else EN_NAMES[r.key]
        if r.key == "kpi5":
            name = T("생산성 — 사이클 시간", "Productivity — cycle time")
        ax.set_title(f"KPI-{r.key[3:]} {name}")
        ax.set_ylabel(_unit(r.unit))
        ax.set_xlabel(T("회차", "Run"))
        ax.set_xticks([m.run for m in r.measures])
        ax.margins(x=0.08, y=0.25)
    for ax in list(axes.flat)[len(shown):]:
        ax.set_visible(False)
    handles, labels = axes.flat[0].get_legend_handles_labels()
    for ax in axes.flat:                       # 제외 표식이 있는 칸의 범례를 대표로 쓴다
        h, l = ax.get_legend_handles_labels()
        if len(l) > len(labels):
            handles, labels = h, l
    fig.legend(handles, labels, loc="upper right", ncol=2, fontsize=9)
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    return _save(fig, out / "runs_overview.png")


def mean_steps(measures, getter) -> list[tuple[str, float]]:
    """회차별 단계 소요시간의 평균. 단계 번호(예: '5/8')가 같으면 같은 단계로 본다."""
    acc: "OrderedDict[str, list]" = OrderedDict()
    for m in measures:
        for label, sec in getter(m):
            key = label.split(" ")[0] if "/" in label.split(" ")[0] else label
            acc.setdefault(key, [label, []])[1].append(sec)
    return [(v[0], sum(v[1]) / len(v[1])) for v in acc.values()]


def steps_chart(result, out: Path) -> Path | None:
    """KPI-5 단계별 평균 소요시간 (지방제거 로봇 / 파지배치 로봇)."""
    used = result.applied
    if not used:
        return None
    panels = [(T("지방제거 로봇 (T지방)", "Fat-removal robot"), mean_steps(used, lambda m: m.steps)),
              (T("파지배치 로봇 (T파지)", "Pick-and-place robot"),
               mean_steps(used, lambda m: m.details.get("grip_steps", [])))]
    panels = [(t, [s for s in steps if s[1] >= 0.05]) for t, steps in panels]
    panels = [p for p in panels if p[1]]
    if not panels:
        return None
    height = sum(len(p[1]) for p in panels) * 0.32 + 1.6
    fig, axes = plt.subplots(len(panels), 1, figsize=(8, height), squeeze=False,
                             gridspec_kw={"height_ratios": [len(p[1]) for p in panels]})
    for ax, (title, steps) in zip(axes.flat, panels):
        labels = [s[0] for s in steps][::-1]
        secs = [s[1] for s in steps][::-1]
        total = sum(secs)
        bars = ax.barh(labels, secs, color=BLUE, height=0.62)
        for b, s in zip(bars, secs):
            ax.text(b.get_width(), b.get_y() + b.get_height() / 2, f"  {s:.1f} s ({100 * s / total:.0f}%)",
                    va="center", fontsize=8, color=MUTED)
        ax.set_title(f"{title} — {T('합계', 'total')} {total:.1f} s")
        ax.set_xlabel(T("평균 소요시간 (s)", "Mean duration (s)"))
        ax.set_xlim(0, max(secs) * 1.25)
        ax.grid(axis="y", visible=False)
    fig.tight_layout()
    return _save(fig, out / "kpi5_steps.png")


def kpi4_composition(result, out: Path) -> Path | None:
    """KPI-4 회차별 절단 영역 구성: 교집합 / 과절단 / 미절단 (px²)."""
    ms = [m for m in result.measures if m.details]
    if not ms:
        return None
    fig, ax = plt.subplots(figsize=(max(6, 0.6 * len(ms) + 2.5), 3.6))
    x = list(range(len(ms)))
    bottom = [0.0] * len(ms)
    parts = [("교집합", T("교집합 (정확히 절단)", "Intersection"), BLUE),
             ("과절단", T("과절단 (지방 밖)", "Over-cut"), ORANGE),
             ("미절단", T("미절단 (남은 지방)", "Under-cut"), AQUA)]
    for key, label, color in parts:
        vals = [m.details[key] for m in ms]
        ax.bar(x, vals, bottom=bottom, color=color, width=0.62, label=label,
               edgecolor=SURFACE, linewidth=1.5)
        bottom = [b + v for b, v in zip(bottom, vals)]
    for i, m in enumerate(ms):
        mark = " ×" if m.excluded else ""
        ax.text(i, bottom[i], f"{m.value:.0f}%{mark}", ha="center", va="bottom", fontsize=8, color=MUTED)
    ax.set_xticks(x, [str(m.run) for m in ms])
    ax.set_xlabel(T("회차 (막대 위: IoU, × = 제외 회차)", "Run (label: IoU, × = excluded)"))
    ax.set_ylabel("px²")
    ax.set_title(T("KPI-4 절단 영역 구성", "KPI-4 cut-area composition"))
    ax.grid(axis="x", visible=False)
    ax.legend(loc="upper left", bbox_to_anchor=(1.0, 1.0))
    ax.margins(y=0.12)
    return _save(fig, out / "kpi4_composition.png")


def kpi7_charts(result, out: Path) -> Path | None:
    """KPI-7: 이미지별 IoU 분포와 미검출·과검출 면적."""
    ms = result.measures
    if not ms:
        return None
    fig, (a, b) = plt.subplots(1, 2, figsize=(10, 3.6))
    vals = sorted(m.value for m in ms)
    # 값이 0.8~0.9 에 몰려 있어 축을 0 에서 시작하지 않는다. 그래서 막대가 아니라 점으로 그린다.
    a.axhline(result.target, color=ORANGE, lw=1.5, ls="--")
    a.plot(range(1, len(vals) + 1), vals, ls="none", marker="o", ms=6, color=BLUE, mec=SURFACE, mew=1)
    a.annotate(f"{T('목표', 'target')} {result.target:g}", (0, result.target),
               xycoords=("axes fraction", "data"), xytext=(4, 4), textcoords="offset points",
               ha="left", fontsize=8, color=MUTED)
    a.margins(y=0.15)
    a.set_title(T(f"이미지별 지방 IoU (낮은 순, {len(vals)}장)", f"Fat IoU per image (sorted, n={len(vals)})"))
    a.set_xlabel(T("이미지 (IoU 오름차순)", "Image (ascending IoU)"))
    a.set_ylabel("IoU")
    miss = [m.details["miss"] for m in ms]
    over = [m.details["over"] for m in ms]
    top = max(miss + over) * 1.08
    b.plot([0, top], [0, top], color=MUTED, lw=1, ls=":")
    b.scatter(over, miss, s=36, color=BLUE, edgecolor=SURFACE, linewidth=1.2)
    b.text(top * 0.05, top * 0.93, T("미검출이 더 큼", "more missed"), fontsize=8, color=MUTED)
    b.text(top * 0.95, top * 0.05, T("과검출이 더 큼", "more over-detected"), fontsize=8, color=MUTED, ha="right")
    b.set_xlim(0, top)
    b.set_ylim(0, top)
    b.set_xlabel(T("과검출 면적 (px²)", "Over-detected area (px²)"))
    b.set_ylabel(T("미검출 면적 (px²)", "Missed area (px²)"))
    b.set_title(T("미검출 대 과검출", "Missed vs over-detected"))
    fig.tight_layout()
    return _save(fig, out / "kpi7_iou.png")


def make_all(results, out_dir: Path, cfg: dict) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    setup_fonts()
    by = {r.key: r for r in results}
    made = {"runs": runs_overview(results, out_dir, cfg)}
    if "kpi5" in by:
        made["kpi5_steps"] = steps_chart(by["kpi5"], out_dir)
    if "kpi4" in by:
        made["kpi4"] = kpi4_composition(by["kpi4"], out_dir)
    if "kpi7" in by:
        made["kpi7"] = kpi7_charts(by["kpi7"], out_dir)
    return {k: v for k, v in made.items() if v}
