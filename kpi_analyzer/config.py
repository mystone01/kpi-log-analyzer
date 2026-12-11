"""분석 설정: KPI 목표치, 제외 회차, 이상치 기준."""
from __future__ import annotations

import copy
import json
from pathlib import Path

DEFAULT_CONFIG = {
    "title": "KPI 시험 결과 보고서",
    # direction: 'le' = 목표 이하이면 달성, 'ge' = 목표 이상이면 달성
    "kpis": {
        "kpi1": {"name": "정위치배열속도", "unit": "s", "target": 20, "direction": "le"},
        "kpi2": {"name": "절단속도", "unit": "s", "target": 5, "direction": "le"},
        "kpi3": {"name": "지방제거율", "unit": "%", "target": 90, "direction": "ge"},
        "kpi4": {"name": "절단 정확도", "unit": "%", "target": 90, "direction": "ge"},
        "kpi5": {"name": "생산성", "unit": "팩/hr", "target": 60, "direction": "ge"},
        "kpi6": {"name": "용기배치정확도", "unit": "%", "target": 95, "direction": "ge"},
        "kpi7": {"name": "인식정확도", "unit": "mIoU", "target": 0.85, "direction": "ge"},
    },
    "placement_angle_limit_deg": 15,     # KPI-6: 이 각도 이내면 배치 성공
    "outlier_modified_z": 3.5,           # 이상치 판정 기준 (MAD 기반 수정 Z 점수)
    "use_log_annotations": True,         # 로그 요약표의 '-> 삭제' 같은 주석을 제외로 반영
    "exclude_runs_without_evidence": True,  # 요약표에만 있고 시험 블록이 없는 회차 제외
    # 제외할 회차. 키: kpi1, kpi2, kpi3_4(KPI-3·4 공통), kpi5, kpi6
    # 예) "kpi3_4": [{"run": 1, "reason": "절단 미완료"}]
    "exclusions": {},
}


def load_config(path: str | Path | None) -> dict:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    if path:
        with open(path, encoding="utf-8-sig") as fh:
            user = json.load(fh)
        for key, value in user.items():
            if key == "kpis":
                for k, v in value.items():
                    cfg["kpis"].setdefault(k, {}).update(v)
            else:
                cfg[key] = value
    return cfg
