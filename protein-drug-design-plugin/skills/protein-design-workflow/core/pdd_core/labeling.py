"""labeling — 用阈值表给一批引擎结果打标签（S0.5 DROP/REVIEW/PASS + S1 双门）。"""
from __future__ import annotations

import collections
import csv
import statistics
from typing import Any, Dict, List, Optional

from . import results as R
from .scenario import Scenario


def label(scn: Scenario, thresholds: Dict[str, Any], results_globs: List[str], *,
          engine_key: str = "primary", csv_path: Optional[str] = None,
          metric: str = "iptm") -> List[Dict[str, Any]]:
    engine = scn.engine(engine_key)
    proto_seeds = thresholds["protocol"].get("seeds")
    allowed = set(proto_seeds) if proto_seeds else None
    t = thresholds["thresholds"]
    d_line = t["s05_discard"]["value"]
    r_line = t["s05_review"]["value"]
    floor = t["s1_pool_floor"]["value"]
    axis2 = t["s1_axis2_highconf"]["value"]
    rows: List[Dict[str, Any]] = []
    for pat in results_globs:
        for job, sv in R.scan(pat, engine, allowed_seeds=allowed).items():
            vals = [rec[metric] for rec in sv.values() if metric in rec]
            if not vals:
                continue
            med = statistics.median(vals)
            rows.append({
                "job": job, "n_seeds": len(vals), "median_iptm": round(med, 4),
                "s05": "DROP" if med < d_line else ("REVIEW" if med < r_line else "PASS"),
                "s1_in_pool": med >= floor if floor is not None else None,
                "s1_axis2_highconf": med >= axis2 if axis2 is not None else None,
            })
    if csv_path and rows:
        with open(csv_path, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(sorted(rows, key=lambda r: -r["median_iptm"]))
    return rows


def summarize_labels(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    c = collections.Counter(r["s05"] for r in rows)
    low = [r["job"] for r in rows if r["n_seeds"] < 3]
    return {"n": len(rows), "DROP": c["DROP"], "REVIEW": c["REVIEW"], "PASS": c["PASS"],
            "low_seed_jobs": low}
