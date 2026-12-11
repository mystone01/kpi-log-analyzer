"""샘플 로그로 파서와 계산을 확인하는 테스트.

    python -m unittest discover -s tests -v      (또는 pytest)
"""
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kpi_analyzer import logparse as lp                      # noqa: E402
from kpi_analyzer.__main__ import main                       # noqa: E402
from kpi_analyzer.config import load_config                  # noqa: E402
from kpi_analyzer.kpis import analyze_dir, describe, flag_outliers, last_session, Measure  # noqa: E402

SAMPLE = ROOT / "sample_data"


class ParserTest(unittest.TestCase):
    def test_timestamp(self):
        self.assertEqual(lp.parse_ts("261016-102007-485"), datetime(2026, 10, 16, 10, 20, 7, 485000))

    def test_line_with_actor(self):
        m = lp.TS_RE.match("261016-145143-985 [지방제거01] (1/8) 카메라 변환 캡처 완료")
        self.assertEqual(m.group(2), "지방제거")
        self.assertEqual(m.group(3), "01")

    def test_result_variants(self):
        cases = {
            "[결과] 제 1 회 측정 :  7.90943 s": (None, 1, 7.90943, "s"),
            "[KPI-3 결과] 제 11 회 측정 :  제거율 96.1162 %": ("3", 11, 96.1162, "%"),
            "[KPI-4 결과] 제 13 회 측정 :  절단영역 IoU 80.9 %": ("4", 13, 80.9, "%"),
            "[결과] 제 10 회 T지방 :  56.8761 s": (None, 10, 56.8761, "s"),
            "[결과] 제 14 회 측정 :  28.2782 도": (None, 14, 28.2782, "도"),
        }
        for text, (sub, run, value, unit) in cases.items():
            m = lp.RESULT_RE.search(text)
            self.assertIsNotNone(m, text)
            self.assertEqual((m.group(1), int(m.group(2)), float(m.group(4)), m.group(5)), (sub, run, value, unit))

    def test_summary_annotation(self):
        line = lp.Line(1, datetime(2026, 1, 1), None, None,
                       "       제 06 회   교집합 5025   과절단 11238   미절단 0 px²   IoU 30.90 %  -> 삭제", "")
        row = lp.find_summary_rows([line])[0]
        self.assertEqual((row["run"], row["note"]), (6, "삭제"))

    def test_formula_arrow_is_not_annotation(self):
        # 'R = 100 × H / F = 12.75 %' 같은 계산식은 주석이 아니다.
        line = lp.Line(1, datetime(2026, 1, 1), None, None,
                       "       제 01 회   F 6753.70 px²   H 861 px²   R = 100 × H / F = 12.75 %", "")
        self.assertIsNone(lp.find_summary_rows([line])[0]["note"])


class StatsTest(unittest.TestCase):
    def test_sample_std(self):
        s = describe([7.90943, 7.95926, 7.8093, 7.85962, 7.90949, 7.80925, 7.90943, 7.70901, 7.81258, 7.75902])
        self.assertAlmostEqual(s["mean"], 7.84464, places=5)
        self.assertAlmostEqual(s["std"], 0.0783292, places=6)       # 로그와 같은 n-1 표준편차

    def test_outlier_flag(self):
        ms = [Measure(run=i, value=v) for i, v in enumerate([91.9, 82.5, 85.4, 93.4, 12.35, 87.8, 89.8], 1)]
        flag_outliers(ms, 3.5)
        self.assertEqual([m.run for m in ms if m.outlier], [5])

    def test_last_session(self):
        runs, n = last_session([1, 2, 1, 2, 3], lambda r: r)
        self.assertEqual((runs, n), ([1, 2, 3], 2))


class SampleDataTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = load_config(SAMPLE / "kpi_config.json")
        results, cls.warnings = analyze_dir(SAMPLE, cls.cfg)
        cls.res = {r.key: r for r in results}

    def test_all_kpis_found(self):
        self.assertEqual(sorted(self.res), ["kpi1", "kpi2", "kpi3", "kpi4", "kpi5", "kpi6", "kpi7"])
        self.assertEqual(self.warnings, [])

    def test_every_check_matches_log(self):
        for r in self.res.values():
            self.assertTrue(r.checks, r.key)
            for c in r.checks:
                self.assertTrue(c["ok"], f"{r.key}: {c}")

    def test_kpi1_mean(self):
        self.assertAlmostEqual(self.res["kpi1"].metric_applied, 7.88942, places=4)

    def test_kpi2_run_without_block_is_excluded(self):
        r = self.res["kpi2"]
        first = r.measures[0]
        self.assertEqual((first.run, first.has_block, first.excluded), (1, False, True))
        self.assertEqual(len(r.applied), 5)

    def test_kpi3_4_share_exclusion(self):
        for key in ("kpi3", "kpi4"):
            self.assertEqual([m.run for m in self.res[key].measures if m.excluded], [1])

    def test_kpi5_productivity_formula(self):
        r = self.res["kpi5"]
        cycles = [max(m.details["T지방"], m.details["T파지"]) for m in r.measures]
        expected = 3600 * len(cycles) / (sum(cycles) + r.measures[-1].details["T파지"])
        self.assertAlmostEqual(r.metric_all, expected, places=9)

    def test_kpi6_success_rate(self):
        r = self.res["kpi6"]
        self.assertAlmostEqual(r.metric_all, 60.0)          # 5회 중 3회가 15도 이내
        self.assertAlmostEqual(r.metric_applied, 100.0)     # 측정 에러 2회 제외

    def test_kpi7_miou(self):
        r = self.res["kpi7"]
        self.assertEqual(len(r.measures), 50)
        self.assertAlmostEqual(r.metric_all, 0.8664, places=4)

    def test_step_durations_are_non_negative(self):
        for r in self.res.values():
            for m in r.measures:
                for label, sec in m.steps:
                    self.assertGreaterEqual(sec, 0, f"{r.key} {m.run} {label}")


class CliTest(unittest.TestCase):
    def test_analyze_writes_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = main(["analyze", str(SAMPLE), "-o", tmp, "--no-docx"])
            self.assertEqual(code, 0)
            out = Path(tmp)
            self.assertTrue((out / "report.md").stat().st_size > 1000)
            self.assertTrue((out / "csv" / "summary.csv").exists())
            self.assertTrue((out / "charts" / "runs_overview.png").exists())

    def test_missing_folder(self):
        self.assertEqual(main(["analyze", str(ROOT / "no_such_folder")]), 1)


if __name__ == "__main__":
    unittest.main()
