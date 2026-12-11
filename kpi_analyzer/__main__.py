"""명령행 진입점.

    python -m kpi_analyzer analyze sample_data -o output
    python -m kpi_analyzer compare <이전 로그 폴더> <이후 로그 폴더>
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__, charts, report
from .config import load_config
from .kpis import analyze_dir


def pick_config(arg: str | None, log_dir: Path) -> Path | None:
    """--config 가 없으면 로그 폴더 안의 kpi_config.json 을 쓴다."""
    if arg:
        return Path(arg)
    auto = log_dir / "kpi_config.json"
    return auto if auto.exists() else None


def find_photos(results, log_dir: Path) -> dict:
    """로그에 적힌 캡처 파일 중 로그 폴더에 실제로 있는 것(지표별 첫 적용 회차의 것)."""
    out = {}
    for r in results:
        for m in r.applied:
            hits = [log_dir / c for c in m.captures if (log_dir / c).exists()]
            if hits:
                out[r.key] = hits[:2]
                break
    return out


def cmd_analyze(args) -> int:
    log_dir = Path(args.log_dir)
    if not log_dir.is_dir():
        print(f"오류: 로그 폴더가 없습니다 — {log_dir}", file=sys.stderr)
        return 1
    cfg_path = pick_config(args.config, log_dir)
    cfg = load_config(cfg_path)
    results, warnings = analyze_dir(log_dir, cfg)
    if not results:
        print("오류: 분석할 KPI 로그(kpi*_log.txt)를 찾지 못했습니다.", file=sys.stderr)
        return 1
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    made = charts.make_all(results, out / "charts", cfg)
    photos = find_photos(results, log_dir) if args.photos else None
    doc = report.build_document(results, warnings, cfg, log_dir, made, photos)
    md = report.to_markdown(doc, out / "report.md")
    docx = None if args.no_docx else report.to_docx(doc, out / "report.docx")
    report.export_csv(results, out / "csv")

    print(f"설정: {cfg_path if cfg_path else '기본값'}")
    print(f"{'지표':<8}{'판정 값':>12}  {'목표':<18}{'회차':>8}  판정")
    for r in sorted(results, key=lambda r: r.key):
        value = "-" if r.metric_applied is None else f"{r.metric_applied:.3f}"
        print(f"KPI-{r.key[3:]:<4}{value:>12}  {report.target_text(r):<18}"
              f"{len(r.applied):>4}/{len(r.measures):<3}  {report.verdict(r.passed)}")
    checks = [c for r in results for c in r.checks]
    bad = [c for c in checks if not c["ok"]]
    print(f"검산: {len(checks)}개 항목 중 {len(checks) - len(bad)}개 일치")
    for w in warnings:
        print("경고:", w)
    print(f"보고서: {md}" + (f", {docx}" if docx else ""))
    if not args.no_docx and docx is None:
        print("참고: python-docx 가 없어 DOCX 는 만들지 않았습니다 (pip install python-docx).")
    print(f"그래프 {len(made)}개: {out / 'charts'} · CSV: {out / 'csv'}")
    return 2 if bad else 0


def cmd_compare(args) -> int:
    sides = []
    for d in (args.before, args.after):
        d = Path(d)
        if not d.is_dir():
            print(f"오류: 로그 폴더가 없습니다 — {d}", file=sys.stderr)
            return 1
        results, _ = analyze_dir(d, load_config(pick_config(args.config, d)))
        sides.append((d.name, results))
    text = report.compare_table(sides[0][1], sides[1][1], sides[0][0], sides[1][0])
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        print(f"비교표: {args.output}")
    else:
        print(text)
    return 0


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):        # 윈도우 콘솔(cp949)에서 한글·기호 출력 오류 방지
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="kpi_analyzer", description="KPI 시험 로그 분석 및 성적 리포트 자동 생성기")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", required=True)
    a = sub.add_parser("analyze", help="로그 폴더를 분석해 보고서·그래프·CSV 를 만든다")
    a.add_argument("log_dir", help="kpi*_log.txt 가 들어 있는 폴더")
    a.add_argument("-o", "--output", default="output", help="결과 폴더 (기본: output)")
    a.add_argument("-c", "--config", help="설정 JSON (기본: 로그 폴더의 kpi_config.json)")
    a.add_argument("--photos", action="store_true", help="로그 폴더에 캡처 사진이 있으면 보고서에 넣는다")
    a.add_argument("--no-docx", action="store_true", help="DOCX 보고서를 만들지 않는다")
    a.set_defaults(func=cmd_analyze)
    c = sub.add_parser("compare", help="두 시험의 판정 값을 비교한다")
    c.add_argument("before")
    c.add_argument("after")
    c.add_argument("-c", "--config")
    c.add_argument("-o", "--output", help="비교표를 저장할 Markdown 파일")
    c.set_defaults(func=cmd_compare)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
