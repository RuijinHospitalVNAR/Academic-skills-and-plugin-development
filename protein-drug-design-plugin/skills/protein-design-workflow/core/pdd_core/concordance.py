"""S1 双引擎同向判定（concordance）— 跨引擎候选级 join + tier + 回归守卫。

为什么需要独立模块（2026-12-28，GPCR 激动剂 binder 战役复盘）：
  `labeling.label` 是**单引擎逐行**打标（primary / orthogonal 各跑一次），三列 s1_in_pool /
  s1_axis2_highconf / s1_ipsae 全是本引擎自身口径，没有任何跨引擎 join。该战役里
  strict_hi 曾只检主引擎 iptm/ipSAE，正交引擎只要求姿态收敛 → 一个 OD 中位落在三阴性上限的候选
  与两个 OD 象限 C 候选一路进 P6，靠人工审计才拦下。协议「主引擎与正交引擎同向」此前从未被算法化。

输入（三选二即可，缺一方则相应列留空并在 summary 标 NOT_EVALUATED，不静默放行）：
  --primary-csv    `pdd label --engine primary     --csv` 的输出（candidate, median_iptm, s1_in_pool, s1_axis2_highconf, s1_ipsae, status）
  --orthogonal-csv `pdd label --engine orthogonal --csv` 的输出（同列）
  --dualaxis-csv   官方 af3_dualaxis_postprocess 的 per-design 表（job, mol1_median_iptm, od_median_iptm,
                   mol1_posdom_lb/od_posdom_lb, mol1_quadrant_af3/od_quadrant_af3,
                   mol1_frac_hi_af3/od_frac_hi_af3, mol1_ipsae_asym_med/od_ipsae_asym_med, both_strict）
  若不给 dualaxis，则 posdom/quadrant 由 label 表的 s1_in_pool / s1_axis2_highconf 近似：
    quadrant ≈ A 当且仅当 s1_in_pool ∧ s1_axis2_highconf ∧ status OK（标注 approx=True）。

判定（scenario gates.s1）：
  pose_converged   = 双轴表 both_strict（posdom_lb ≥ 0.8 强收敛，战役口径）；无列时 = 双引擎 posdom_lb ≥ geometry.pose.posdom_lb_min（默认 0.8）；再无 = 双引擎 s1_in_pool（近似，标 approx）
  od_pool          = OD 设计中位 ipTM ≥ gates.s1.od_pool_floor（无门线 → None）
  od_quad_a        = OD 象限 == 'A'（require_od_quadrant_a=true 时参与 tier；否则只用 od_pool）
  engines_concordant = pose_converged ∧ (od_quad_a if require_od_quadrant_a else od_pool)
  tier: strict_od_fail   = pose_converged ∧ od_pool is False
        strict_od_partial = pose_converged ∧ od_pool ∧ not od_quad_a（仅 require_od_quadrant_a）
        strict_hi         = pose_converged ∧ concordant ∧ 主引擎 s1_in_pool ∧ s1_axis2_highconf ∧ s1_ipsae != DROP
        strict_mid / strict_lo = pose_converged ∧ concordant ∧ 主引擎 ipTM/ipSAE 未达 hi
        other             = 其余
回归守卫（--assert-guard，默认开）：strict_hi/mid/lo 行必须 od_pool != False 且（require 时）OD 象限 A；
  违反即抛 ValueError 列出候选——防 OD 轴再次漏检。
"""
from __future__ import annotations

import csv
import os
from typing import Any, Dict, List, Optional, Tuple

POSE_LB_DEFAULT = 0.8   # 强收敛口径（posdom_lb ≥ 0.8，与历次战役 both_strict 同口径）；场景 geometry.pose.posdom_lb_min 可覆盖


def _f(v: Any) -> Optional[float]:
    try:
        if v in (None, "", "nan", "NA", "None"):
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _b(v: Any) -> Optional[bool]:
    if isinstance(v, bool):
        return v
    if v in ("True", "true", "1", 1):
        return True
    if v in ("False", "false", "0", 0):
        return False
    return None


def _read_csv(path: str) -> List[Dict[str, Any]]:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def gates(scn) -> Dict[str, Any]:
    g = scn.get("gates", "s1", default={}) or {}
    return {
        "pool_floor": _f((g.get("pool_floor") or {}).get("value") if isinstance(g.get("pool_floor"), dict) else g.get("pool_floor")),
        "axis2_highconf": _f((g.get("axis2_highconf") or {}).get("value") if isinstance(g.get("axis2_highconf"), dict) else g.get("axis2_highconf")),
        "axis2_frac_min": _f((g.get("axis2_frac_min") or {}).get("value") if isinstance(g.get("axis2_frac_min"), dict) else g.get("axis2_frac_min")) or 0.5,
        "od_pool_floor": _f((g.get("od_pool_floor") or {}).get("value") if isinstance(g.get("od_pool_floor"), dict) else g.get("od_pool_floor")),
        "require_od_quadrant_a": bool(g.get("require_od_quadrant_a", False)),
        "pose_lb_min": _f(scn.get("geometry", "pose", "posdom_lb_min", default=POSE_LB_DEFAULT)) or POSE_LB_DEFAULT,
    }


def judge(scn, primary_csv: str, orthogonal_csv: Optional[str] = None,
          dualaxis_csv: Optional[str] = None) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    G = gates(scn)
    prim = {r["candidate"]: r for r in _read_csv(primary_csv)}
    orth = {r["candidate"]: r for r in _read_csv(orthogonal_csv)} if orthogonal_csv else {}
    da: Dict[str, Dict[str, Any]] = {}
    approx = True
    if dualaxis_csv:
        da = {r["job"]: r for r in _read_csv(dualaxis_csv)}
        approx = False
    rows: List[Dict[str, Any]] = []
    for cand, p in prim.items():
        o = orth.get(cand)
        d = da.get(cand)
        p_med, o_med = _f(p.get("median_iptm")), (_f(o.get("median_iptm")) if o else None)
        p_pool, p_a2 = _b(p.get("s1_in_pool")), _b(p.get("s1_axis2_highconf"))
        p_ips = p.get("s1_ipsae") or None
        p_ok = (p.get("status") == "OK")
        o_pool_lbl, o_a2 = (_b(o.get("s1_in_pool")), _b(o.get("s1_axis2_highconf"))) if o else (None, None)
        o_ok = (o.get("status") == "OK") if o else False
        if d:
            p_lb, o_lb = _f(d.get("mol1_posdom_lb")), _f(d.get("od_posdom_lb"))
            p_quad, o_quad = d.get("mol1_quadrant_af3") or None, d.get("od_quadrant_af3") or None
            both_strict = _b(d.get("both_strict"))
            if o_med is None:
                o_med = _f(d.get("od_median_iptm"))
            p_ips_med, o_ips_med = _f(d.get("mol1_ipsae_asym_med")), _f(d.get("od_ipsae_asym_med"))
            o_frac_hi = _f(d.get("od_frac_hi_af3"))
        else:
            p_lb = o_lb = None
            p_quad = ("A" if (p_pool and p_a2 and p_ok) else ("C" if p_pool else None))
            o_quad = ("A" if (o_pool_lbl and o_a2 and o_ok) else ("C" if o_pool_lbl else None)) if o else None
            both_strict = None
            p_ips_med, o_ips_med, o_frac_hi = None, None, None
        # 姿态收敛：优先双轴表 both_strict 列（项目口径 lb≥0.8），其次双 posdom_lb ≥ pose_lb_min，
        # 否则退化为「主引擎入池」（近似）
        if both_strict is not None:
            pose = bool(both_strict)
        elif p_lb is not None and o_lb is not None:
            pose = (p_lb >= G["pose_lb_min"]) and (o_lb >= G["pose_lb_min"])
        elif p_pool is not None and o_pool_lbl is not None:
            pose = bool(p_pool and o_pool_lbl)
        else:
            pose = None
        od_pool = (o_med >= G["od_pool_floor"]) if (o_med is not None and G["od_pool_floor"] is not None) else None
        od_quad_a = (o_quad == "A") if o_quad else None
        if pose is None or od_pool is None:
            concordant = None
        elif G["require_od_quadrant_a"]:
            concordant = bool(pose and od_quad_a)
        else:
            concordant = bool(pose and od_pool)
        hi_ok = bool(p_pool and p_a2 and p_ok and p_ips != "DROP")
        # 判定优先级：OD 读数阴性（< od_pool_floor）→ strict_od_fail 优先于 other
        # （近似模式下 pose 由「双引擎入池」退化得到，低分 OD 会让 pose=False；此时"阴性"比"不收敛"更有诊断价值）
        if pose is False and od_pool is not False:
            tier = "other"
        elif pose is None or o_med is None:
            tier = "NOT_EVALUATED"
        elif od_pool is False:
            tier = "strict_od_fail"
        elif pose is False:
            tier = "other"
        elif G["require_od_quadrant_a"] and concordant is False:
            tier = "strict_od_partial"
        elif concordant and hi_ok:
            tier = "strict_hi"
        elif concordant:
            tier = "strict_mid" if (p_pool or p_a2) else "strict_lo"
        else:
            tier = "other"
        rows.append({
            "candidate": cand, "tier": tier,
            "primary_median_iptm": p_med, "orthogonal_median_iptm": o_med,
            "primary_quadrant": p_quad, "orthogonal_quadrant": o_quad,
            "primary_posdom_lb": p_lb, "orthogonal_posdom_lb": o_lb,
            "orthogonal_frac_hi": o_frac_hi,
            "primary_ipsae_med": p_ips_med, "orthogonal_ipsae_med": o_ips_med,
            "primary_s1_ipsae": p_ips,
            "pose_converged": pose, "od_pool": od_pool, "od_quadrant_a": od_quad_a,
            "engines_concordant": concordant,
            "primary_status": p.get("status"), "orthogonal_status": o.get("status") if o else "MISSING",
            "approx_quadrant": int(approx),
            "od_pool_floor": G["od_pool_floor"], "require_od_quadrant_a": G["require_od_quadrant_a"],
        })
    rows.sort(key=lambda r: (-(r["primary_median_iptm"] or -1)))
    summ = _summarize(rows, G, approx, all(r["orthogonal_median_iptm"] is None for r in rows))
    return rows, summ


def _summarize(rows, G, approx, no_orth) -> Dict[str, Any]:
    from collections import Counter
    c = Counter(r["tier"] for r in rows)
    return {"n": len(rows), "tiers": dict(c), "od_pool_floor": G["od_pool_floor"],
            "require_od_quadrant_a": G["require_od_quadrant_a"],
            "orthogonal_missing_all": no_orth, "approx_quadrant": approx,
            "strict_hi_without_concordance": [r["candidate"] for r in rows
                                              if r["tier"] == "strict_hi" and r["engines_concordant"] is not True],
            "strict_tier_without_od_pool": [r["candidate"] for r in rows
                                            if r["tier"] in ("strict_hi", "strict_mid", "strict_lo") and r["od_pool"] is not True],
            "strict_tier_od_quad_not_a": [r["candidate"] for r in rows
                                          if r["tier"] in ("strict_hi", "strict_mid", "strict_lo")
                                          and G["require_od_quadrant_a"] and r["od_quadrant_a"] is not True]}


def assert_guard(rows: List[Dict[str, Any]], summ: Dict[str, Any]) -> None:
    bad = summ["strict_hi_without_concordance"] + summ["strict_tier_without_od_pool"] + summ["strict_tier_od_quad_not_a"]
    if bad:
        raise ValueError("REGRESSION（S1 双引擎同向守卫）: 以下候选进了 strict_* 却不满足 OD 同向: "
                         + ", ".join(sorted(set(bad))))


FIELDS = ["candidate", "tier", "primary_median_iptm", "orthogonal_median_iptm", "primary_quadrant",
          "orthogonal_quadrant", "primary_posdom_lb", "orthogonal_posdom_lb", "orthogonal_frac_hi",
          "primary_ipsae_med", "orthogonal_ipsae_med", "primary_s1_ipsae", "pose_converged", "od_pool",
          "od_quadrant_a", "engines_concordant", "primary_status", "orthogonal_status", "approx_quadrant",
          "od_pool_floor", "require_od_quadrant_a"]


def write_csv(path: str, rows: List[Dict[str, Any]]) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
