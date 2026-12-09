"""labeling — 用阈值表给一批引擎结果打标签（S0.5 DROP/REVIEW/PASS + S1 双门）。

聚合口径（用户 2026-12-09 定稿）: 以**候选**为单位，不以作业名为单位。
schedule 按 seed 拆成独立作业、首轮与补跑又是不同作业，若按作业名分组会把一个候选的 5 个 seed
打成 5 条标签。给 --requests 时按「候选 × 引擎 × 协议 × 体系」归并，seed 是统计单位（同 seed 多次
读数先取中位，再对 seed 取中位）；不给 --requests 则保留「一文件一作业」的既有多 seed 单作业入口。
"""
from __future__ import annotations

import csv
import json
import os
import statistics
from typing import Any, Dict, List, Optional, Tuple

from . import results as R
from .calibration import check_thresholds
from .identity import finite
from .scenario import Scenario

INCOMPLETE = "INCOMPLETE"


def load_request_map(request_paths: List[str]) -> Dict[str, Dict[str, Any]]:
    """requests.jsonl → {job_name: {id, protocol, engine_key, assembly, base_fingerprint}}。

    作业名携带输入指纹短标识，因此一个作业名只对应一个候选的一种完整输入；
    改过输入的同名新计划会产生新的作业名，不会被误归到旧候选记录。
    """
    out: Dict[str, Dict[str, Any]] = {}
    for path in request_paths:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                req = json.loads(line)
                name = req.get("job_name")
                if not name:
                    raise ValueError(f"请求清单缺少 job_name: {path}")
                prev = out.get(name)
                if prev and prev.get("fingerprint") != req.get("fingerprint"):
                    raise ValueError(f"请求清单中作业名 {name!r} 对应多个输入指纹，拒绝归并")
                out[name] = {"id": req["id"], "protocol": req["protocol"], "engine_key": req["engine_key"],
                             "assembly": req.get("assembly"), "fingerprint": req.get("fingerprint"),
                             "base_fingerprint": req.get("base_fingerprint")}
    return out


def _median(vals: List[float]) -> Optional[float]:
    return statistics.median(vals) if vals else None


def label(scn: Scenario, thresholds: Dict[str, Any], results_globs: List[str], *,
          engine_key: str = "primary", csv_path: Optional[str] = None,
          metric: str = "iptm", requests: Optional[List[str]] = None,
          allow_unaccepted: bool = False, protocol: Optional[str] = None) -> List[Dict[str, Any]]:
    """返回按候选聚合的标签行。缺有限读数 → INCOMPLETE（附原因），不静默当 PASS/DROP。"""
    protocol = protocol or (thresholds.get("protocol") or {}).get("name")
    if not protocol:
        raise ValueError("阈值表缺 protocol.name，且未指定 --protocol")
    check_thresholds(scn, protocol, [engine_key], thresholds,
                     require_accepted=not allow_unaccepted, purpose="打标")
    engine = scn.engine(engine_key)
    proto_seeds = (thresholds.get("protocol") or {}).get("seeds")
    allowed = set(int(s) for s in proto_seeds) if proto_seeds else None
    t = thresholds["thresholds"]
    d_line = finite(t["s05_discard"]["value"], "s05_discard")
    r_line = finite(t["s05_review"]["value"], "s05_review")
    floor_raw, axis2_raw = t.get("s1_pool_floor", {}).get("value"), t.get("s1_axis2_highconf", {}).get("value")
    floor = finite(floor_raw, "s1_pool_floor") if floor_raw is not None else None
    axis2 = finite(axis2_raw, "s1_axis2_highconf") if axis2_raw is not None else None
    default_assembly = scn.protocol(protocol).get("assembly", "binary")
    job_map = load_request_map(requests) if requests else {}

    # key = (candidate, engine_key, protocol, assembly) → {seed: [readings]}
    groups: Dict[Tuple[str, str, str, str], Dict[int, List[float]]] = {}
    jobs_of: Dict[Tuple[str, str, str, str], set] = {}
    bad: Dict[Tuple[str, str, str, str], int] = {}
    for pat in results_globs:
        for rec in R.scan_records(pat, engine, allowed_seeds=allowed, sample=0):
            job = rec["job"]
            if job_map:
                meta = job_map.get(job)
                if meta is None or meta["engine_key"] != engine_key or meta["protocol"] != protocol:
                    continue  # 不属于本计划（含改过输入前的旧作业名）
                cand, proto, asm = meta["id"], meta["protocol"], meta["assembly"] or default_assembly
            else:
                cand, proto, asm = job, protocol, default_assembly
            key = (cand, engine_key, proto, asm)
            v = rec.get(metric)
            try:
                fv = finite(v, metric)
            except ValueError:
                bad[key] = bad.get(key, 0) + 1
                continue
            groups.setdefault(key, {}).setdefault(int(rec["seed"]), []).append(fv)
            jobs_of.setdefault(key, set()).add(job)

    rows: List[Dict[str, Any]] = []
    for key in sorted(groups.keys() | bad.keys()):
        cand, ekey, proto, asm = key
        seed_readings = groups.get(key, {})
        per_seed = {s: _median(v) for s, v in seed_readings.items()}
        vals = [v for v in per_seed.values() if v is not None]
        n_readings = sum(len(v) for v in seed_readings.values())
        n_bad = bad.get(key, 0)
        row: Dict[str, Any] = {"candidate": cand, "engine_key": ekey, "protocol": proto, "assembly": asm,
                               "n_seeds": len(vals), "n_readings": n_readings, "n_bad_readings": n_bad,
                               "jobs": ";".join(sorted(jobs_of.get(key, set())))}
        if not vals:
            row.update({"median_iptm": None, "s05": INCOMPLETE, "s1_in_pool": None, "s1_axis2_highconf": None,
                        "status": INCOMPLETE,
                        "reason": ("无非有限读数" if n_readings == 0 else "全部读数非有限数（NaN/inf/非数值）")
                                 + (f"；{n_bad} 条非有限读数被拒" if n_bad else "")})
        else:
            med = statistics.median(vals)
            row.update({"median_iptm": round(med, 6),
                        "s05": "DROP" if med < d_line else ("REVIEW" if med < r_line else "PASS"),
                        "s1_in_pool": (med >= floor) if floor is not None else None,
                        "s1_axis2_highconf": (med >= axis2) if axis2 is not None else None,
                        "status": "LOW_SEEDS" if len(vals) < 3 else "OK",
                        "reason": ("seed 数 <3，标签不可靠" if len(vals) < 3 else "")
                                 + (f"；{n_bad} 条非有限读数被拒" if n_bad else "")})
        rows.append(row)
    if csv_path and rows:
        _write_csv(csv_path, rows)
    return rows


def _sort_key(r: Dict[str, Any]) -> Tuple[int, float]:
    return (1, 0.0) if r["median_iptm"] is None else (0, -r["median_iptm"])


def _write_csv(path: str, rows: List[Dict[str, Any]]) -> None:
    fields = ["candidate", "engine_key", "protocol", "assembly", "n_seeds", "n_readings", "n_bad_readings",
              "median_iptm", "s05", "s1_in_pool", "s1_axis2_highconf", "status", "reason", "jobs"]
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(sorted(rows, key=_sort_key))


def summarize_labels(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    import collections
    c = collections.Counter(r["s05"] for r in rows)
    low = [r["candidate"] for r in rows if r["s05"] != INCOMPLETE and r["n_seeds"] < 3]
    incomplete = [r["candidate"] for r in rows if r["s05"] == INCOMPLETE]
    return {"n": len(rows), "DROP": c["DROP"], "REVIEW": c["REVIEW"], "PASS": c["PASS"],
            "INCOMPLETE": c[INCOMPLETE], "low_seed_jobs": low, "incomplete_jobs": incomplete}
