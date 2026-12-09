"""calibration — S0.0 靶点校准面板：对照 + 候选库背景 → 本靶点阈值表。

方法学（plugin protein-design-workflow §7.6，通用规则，不含任何场景数值）:
  S0.5 弃置线 ≈ 背景 P50–P60；复核线 ≈ P75–P85
  S1 聚类池下限 ≈ 背景 P40–P50
  轴二高置信门 ≈ max(背景 P80–P90, 阳性中位 + offset)
    其中「阳性 + offset」项仅在阳性对照与设计同骨架且同结合模式时可用（同型铁律）
  分离度校验: 阳性中位 − 背景中位 ≥ min_gap 且 阳性中位 ≥ 背景 P80
区间与 offset 均可由 scenario.yaml 的 calibration.rules 覆盖；缺省即上述规则。
"""
from __future__ import annotations

import datetime
import os
import statistics
from typing import Any, Dict, List, Optional

import numpy as np

from . import results as R
from .identity import finite
from .scenario import Scenario

# 阈值键 → (级联阶段, 场景 gates 下的字段名)。调度与打标共用，定义在此避免循环导入。
GATE_KEYS = {
    "s05_discard": ("s05", "discard"), "s05_review": ("s05", "review"),
    "s1_pool_floor": ("s1", "pool_floor"), "s1_axis2_highconf": ("s1", "axis2_highconf"),
    "s3_pair_gate": ("s3", "pair_gate"),
    # ipSAE 轴（可选）：分位规则不派生它——由 WT / 对照基线按引擎各自标定后人工写进场景 gates（source=manual）
    "s05_ipsae_discard": ("s05", "ipsae_discard"), "s05_ipsae_review": ("s05", "ipsae_review"),
}
# 调度（近门 / 晋级补种子）只看 ipTM 轴的键：ipSAE 是打标侧的第二轴，门线口径不同，不得拿去比 ipTM 中位数
SCHEDULING_GATE_KEYS = ("s05_discard", "s05_review", "s1_pool_floor", "s1_axis2_highconf")
IPSAE_KEYS = ("s05_ipsae_discard", "s05_ipsae_review")


def scenario_ipsae_values(scn: Any) -> set:
    """场景 gates 里出现过的全部 ipSAE 线（不分引擎的简写 + 按「引擎 × 体系」的嵌套形式）。"""
    gate = scn.get("gates", "s05") or {}
    vals = {gate.get("ipsae_discard"), gate.get("ipsae_review")}
    for per_asm in (gate.get("ipsae") or {}).values():
        for node in (per_asm or {}).values():
            if isinstance(node, dict):
                vals |= {node.get("discard"), node.get("review")}
    return {float(v) for v in vals if isinstance(v, (int, float)) and not isinstance(v, bool)}

DEFAULT_RULES: Dict[str, Any] = {
    "s05_discard": {"quantiles": [50, 60]},
    "s05_review": {"quantiles": [75, 85]},
    "s1_pool_floor": {"quantiles": [40, 50]},
    "s1_axis2_highconf": {"quantiles": [80, 90], "positive_offset": -0.10, "require_same_type": True},
    "separation": {"min_gap": 0.10, "require_pos_ge_p80": True},
}
METRIC = "iptm"


def quantile_summary(vals: List[float]) -> Dict[str, Any]:
    v = np.sort(np.asarray(vals, dtype=float))
    if not len(v):
        return {"n": 0}
    q = lambda p: round(float(np.percentile(v, p)), 4)  # noqa: E731
    return {"n": int(len(v)), "median": q(50), "mean": round(float(v.mean()), 4),
            "min": q(0), "max": q(100), "p10": q(10), "p25": q(25), "p40": q(40), "p50": q(50),
            "p60": q(60), "p75": q(75), "p80": q(80), "p85": q(85), "p90": q(90)}


def _rules(scn: Scenario) -> Dict[str, Any]:
    out = {k: dict(v) for k, v in DEFAULT_RULES.items()}
    for k, v in (scn.get("calibration", "rules") or {}).items():
        out.setdefault(k, {}).update(v)
    return out


def _mid(summary: Dict[str, Any], band: List[float]) -> float:
    lo, hi = f"p{int(band[0])}", f"p{int(band[1])}"
    return round((summary[lo] + summary[hi]) / 2, 3)


def _background(scn: Scenario, engine: Dict[str, Any], allowed: set, min_seeds: int):
    """背景构建。返回 (各层取值, 诊断信息)。

    重复测量处理（duplicate_policy）:
      pool_seeds  默认。同一 binder 序列在不同 job/层重复出现时，**合并全部读数**后取中位。
                  依据: 实测同一序列+同一受体+同一 MSA+同一 seed 在不同 job 读数不同
                  （Mol-1 跨运行/跨批不可复现，量级与单 seed 噪声同阶），因此重复条目是
                  同一设计的独立测量而非冗余副本；合并才是无偏且与遍历顺序无关的做法。
      keep_first  旧口径。重复条目只保留先遇到的一条（结果依赖遍历顺序，且丢弃测量信息）。
    """
    cal = scn.data["calibration"]
    dedup = cal["background"].get("dedup_by", "binder_sequence")
    policy = cal["background"].get("duplicate_policy", "pool_seeds")
    scope = cal["background"].get("dedup_scope", "global")
    strata = cal["background"]["strata"]

    if policy == "keep_first":
        bg: Dict[str, List[float]] = {}
        by_name: Dict[str, str] = {}
        seen: set = set()
        sds: List[float] = []
        for st in strata:
            sc = R.scan(st["results_glob"], engine, allowed_seeds=allowed,
                        exclude_globs=st.get("exclude_globs"))
            seqs = R.job_sequences(st["inputs_glob"]) if st.get("inputs_glob") else {}
            local_seen: set = set() if scope == "stratum" else seen
            vals: List[float] = []
            for job, sv in sorted(sc.items()):
                if job in by_name:
                    continue
                if dedup == "binder_sequence":
                    if job not in seqs or seqs[job] in local_seen:
                        continue
                    local_seen.add(seqs[job])
                by_name[job] = st["name"]
                v = [rec[METRIC] for rec in sv.values() if METRIC in rec]
                if not v:
                    continue
                vals.append(statistics.median(v))
                if len(v) >= min_seeds:
                    sds.append(statistics.pstdev(v))
            bg[st["name"]] = vals
        diag = {"duplicate_policy": policy, "dedup_scope": scope, "duplicate_designs": 0,
                "between_run_sd_median": None, "n_readings_pooled": 0}
        return bg, sds, diag

    # ---- pool_seeds（默认）----
    designs: Dict[str, Dict[str, Any]] = {}
    job_stratum: Dict[str, str] = {}
    for st in strata:
        sc = R.scan(st["results_glob"], engine, allowed_seeds=allowed,
                    exclude_globs=st.get("exclude_globs"))
        seqs = R.job_sequences(st["inputs_glob"]) if st.get("inputs_glob") else {}
        for job, sv in sorted(sc.items()):
            if job in job_stratum:
                continue
            job_stratum[job] = st["name"]
            if dedup == "binder_sequence":
                if job not in seqs:
                    continue
                key = seqs[job]
            elif dedup == "job":
                key = job
            else:
                key = job
            entry = designs.setdefault(key, {"readings": [], "jobs": [], "strata": []})
            v = [rec[METRIC] for rec in sv.values() if METRIC in rec]
            entry["readings"].extend(v)
            entry["jobs"].append(job)
            entry["strata"].append(st["name"])
            if len(v) >= min_seeds:
                entry.setdefault("_job_sds", []).append(statistics.pstdev(v))
            entry.setdefault("_job_medians", []).append(statistics.median(v) if v else None)
    bg = {st["name"]: [] for st in strata}
    sds = []
    between: List[float] = []
    n_readings = 0
    dup = 0
    for key, e in designs.items():
        if not e["readings"]:
            continue
        n_readings += len(e["readings"])
        if len(e["jobs"]) > 1:
            dup += 1
            jm = [m for m in e.get("_job_medians", []) if m is not None]
            if len(jm) > 1:
                between.append(statistics.pstdev(jm))
        bg[e["strata"][0]].append(statistics.median(e["readings"]))
        sds.extend(e.get("_job_sds", []))
    diag = {"duplicate_policy": policy, "dedup_scope": "global", "duplicate_designs": dup,
            "between_run_sd_median": round(statistics.median(between), 4) if between else None,
            "n_readings_pooled": n_readings}
    return bg, sds, diag


def derive(scn: Scenario, out_dir: str, *, engine_key: str = "primary", protocol: str = "s05",
           controls_root: Optional[str] = None, min_seeds: Optional[int] = None,
           today: Optional[str] = None) -> Dict[str, Any]:
    engine = scn.engine(engine_key)
    seeds = scn.protocol_seeds(protocol)
    allowed = set(seeds) if seeds else None
    cal = scn.data["calibration"]
    rules = _rules(scn)
    min_seeds = int(min_seeds if min_seeds is not None else cal["background"].get("min_seeds", 3))
    ctrl_min_seeds = int(min_seeds if min_seeds is not None else 4)

    # ---- 对照 ----
    # 先识别对照，再按每个对照**自身绑定协议的 seed 集合**过滤：对照的自定义 seed（如单 seed 冒烟）
    # 不能被协议 seeds 预过滤提前丢掉。
    root = controls_root or os.path.join(out_dir, f"{engine_key}_out")
    scanned_all = R.scan(root, engine) if os.path.exists(root) or "*" in root else {}
    ctrl: Dict[str, Any] = {}
    for c in cal["controls"]:
        picked = scn.control_seeds(c, protocol)
        c_allowed = set(picked["seeds"]) if picked["seeds"] else allowed
        sv = {s: rec[METRIC] for s, rec in scanned_all.get(c["name"], {}).items()
              if METRIC in rec and (c_allowed is None or s in c_allowed)}
        ctrl[c["name"]] = {**c, "n_seeds_found": len(sv), "seed_iptm": dict(sorted(sv.items())),
                           "seed_source": picked["source"],
                           "seeds_expected": sorted(c_allowed) if c_allowed else None,
                           "median": round(statistics.median(sv.values()), 4) if sv else None,
                           "sd": round(statistics.pstdev(sv.values()), 4) if len(sv) > 1 else None}
    missing = [n for n, c in ctrl.items() if c["n_seeds_found"] < ctrl_min_seeds]

    # ---- 背景 ----
    bg, sds, bg_diag = _background(scn, engine, allowed, min_seeds)
    dedup = cal["background"].get("dedup_by", "binder_sequence")
    dedup_scope = bg_diag.get("dedup_scope", "global")
    allv = [x for v in bg.values() for x in v]
    if not allv:
        raise RuntimeError("背景为空：请确认 calibration.background.strata 的 results_glob 下有结果")
    S = quantile_summary(allv)

    # ---- 阈值 ----
    pos_name = cal.get("positive_control") or next((n for n, c in ctrl.items() if c["role"] == "positive"), None)
    pos_ctrl = ctrl.get(pos_name) if pos_name else None
    pos = pos_ctrl["median"] if pos_ctrl else None
    design_scaffold = scn.data["scaffold"]["type"]
    same_type = bool(pos_ctrl) and (pos_ctrl.get("scaffold") == design_scaffold) and \
        bool(pos_ctrl.get("same_binding_mode"))
    if not rules["s1_axis2_highconf"].get("require_same_type", True):
        same_type = bool(pos_ctrl)
    axis2_bg = _mid(S, rules["s1_axis2_highconf"]["quantiles"])
    offset = float(rules["s1_axis2_highconf"].get("positive_offset", -0.10))
    pos_ref = round(pos + offset, 3) if pos is not None else None
    axis2_val = max(axis2_bg, pos_ref) if (same_type and pos_ref is not None) else axis2_bg

    thr: Dict[str, Any] = {
        "schema_version": 1,
        "scenario": scn.data["id"],
        "target": scn.data["target"]["name"],
        "engine": engine["name"],
        "engine_key": engine_key,
        "protocol": {"name": protocol, "seeds": seeds, "samples": scn.protocol_samples(protocol),
                     "templates": _templates_label(scn), "metric": f"{METRIC}（每设计 = seeds 中位）"},
        "date": today or datetime.date.today().isoformat(),
        "positive_control": pos_name,
        "background": {"n": S["n"], "strata": {k: quantile_summary(v) for k, v in bg.items()},
                       "pooled": S, "seed_sd_median": round(statistics.median(sds), 4) if sds else None,
                       "dedup_by": dedup, "dedup_scope": dedup_scope, "min_seeds": min_seeds,
                       **bg_diag},
        "controls": {n: {"role": c["role"], "label": c.get("label"), "median": c["median"],
                         "n_seeds_found": c["n_seeds_found"], "seed_source": c["seed_source"],
                         "seeds_expected": c["seeds_expected"], "seed_iptm": c["seed_iptm"],
                         "min": min(c["seed_iptm"].values()) if c["seed_iptm"] else None,
                         "max": max(c["seed_iptm"].values()) if c["seed_iptm"] else None,
                         "scaffold": c.get("scaffold"), "same_binding_mode": c.get("same_binding_mode")}
                     for n, c in ctrl.items()},
        "thresholds": {
            "s05_discard": {"value": _mid(S, rules["s05_discard"]["quantiles"]),
                            "rule": f"S0.5 弃置线 ≈ 背景 P{rules['s05_discard']['quantiles'][0]:g}–P{rules['s05_discard']['quantiles'][1]:g}（取中点）",
                            "band": [S[f"p{int(rules['s05_discard']['quantiles'][0])}"], S[f"p{int(rules['s05_discard']['quantiles'][1])}"]]},
            "s05_review": {"value": _mid(S, rules["s05_review"]["quantiles"]),
                           "rule": f"S0.5 复核线 ≈ 背景 P{rules['s05_review']['quantiles'][0]:g}–P{rules['s05_review']['quantiles'][1]:g}（取中点）",
                           "band": [S[f"p{int(rules['s05_review']['quantiles'][0])}"], S[f"p{int(rules['s05_review']['quantiles'][1])}"]]},
            "s1_pool_floor": {"value": _mid(S, rules["s1_pool_floor"]["quantiles"]),
                              "rule": f"S1 聚类池下限 ≈ 背景 P{rules['s1_pool_floor']['quantiles'][0]:g}–P{rules['s1_pool_floor']['quantiles'][1]:g}（取中点）",
                              "band": [S[f"p{int(rules['s1_pool_floor']['quantiles'][0])}"], S[f"p{int(rules['s1_pool_floor']['quantiles'][1])}"]]},
            "s1_axis2_highconf": {
                "value": axis2_val,
                "reference_true_binder_level": pos_ref,
                "same_type_control": same_type,
                "rule": ("轴二高置信门 ≈ max(背景 P80–P90, 阳性中位 + offset)；"
                         "「阳性 + offset」项仅在阳性对照与设计同骨架且同结合模式时可用，否则主用背景项"),
                "inputs": {"bg_band_mid": axis2_bg, "positive_plus_offset": pos_ref, "offset": offset,
                           "control_scaffold": pos_ctrl.get("scaffold") if pos_ctrl else None,
                           "design_scaffold": design_scaffold,
                           "same_binding_mode": pos_ctrl.get("same_binding_mode") if pos_ctrl else None}},
            "s3_pair_gate": {"value": scn.get("gates", "s3", "pair_gate"),
                             "rule": "S3 pair 门由三元对照面板给出（见 gates.s3）；未产出则为空"},
        },
        "checks": {},
        "missing_controls": missing,
    }
    if pos is not None:
        gap = round(pos - S["median"], 4)
        sep = rules["separation"]
        ok = gap >= float(sep.get("min_gap", 0.10)) and (pos >= S["p80"] or not sep.get("require_pos_ge_p80", True))
        thr["checks"]["separation"] = {
            "pos_minus_bg_median": gap, "pos_ge_bg_p80": pos >= S["p80"], "pass": ok,
            "rule": (f"阳性中位 − 背景中位 ≥ {sep.get('min_gap', 0.10)} 且 阳性中位 ≥ 背景 P80；"
                     "不达标 = 引擎对该靶点读数弱，须注记并降置信措辞，不得静默放行")}
    negs = {n: c["median"] for n, c in ctrl.items() if c["role"] == "negative" and c["median"] is not None}
    if negs:
        d_line = thr["thresholds"]["s05_discard"]["value"]
        thr["checks"]["negatives"] = {
            "medians": negs, "all_below_bg_median": all(v < S["median"] for v in negs.values()),
            "below_discard": {n: v < d_line for n, v in negs.items()}}
    d_line = thr["thresholds"]["s05_discard"]["value"]
    r_line = thr["thresholds"]["s05_review"]["value"]
    thr["background"]["strata_pass_rates"] = {
        k: {"below_discard": round(float(np.mean(np.asarray(v) < d_line)), 3) if v else None,
            "review_band": round(float(np.mean((np.asarray(v) >= d_line) & (np.asarray(v) < r_line))), 3) if v else None,
            "pass": round(float(np.mean(np.asarray(v) >= r_line)), 3) if v else None}
        for k, v in bg.items()}
    # ---- 状态与接受 ----
    # provisional = 缺对照 / 分离度未通过 / 门值非有限数：只能看，不能驱动补种子或打标。
    # accepted 由人决定：calibrate --update-gates 写回场景后为 true；或人工在表中标记。
    separation = thr["checks"].get("separation")
    nonfinite = [k for k, v in thr["thresholds"].items()
                 if (v.get("value") is not None and not _is_finite(v["value"]))]
    provisional_causes = ([] if not missing else [f"对照 seed 数不足: {missing}"]) + \
        ([] if not (separation is not None and not separation.get("pass")) else ["分离度校验未通过"]) + \
        ([] if not nonfinite else [f"门值非有限数: {nonfinite}"])
    thr["status"] = "provisional" if provisional_causes else "ready"
    thr["provisional_causes"] = provisional_causes
    thr["accepted"] = False  # 机器派生不能自我接受；--update-gates 写回场景或人工标记后为 true
    thr["acceptance_rule"] = ("accepted=true，或表中全部已给门值与场景 gates（source=s00/manual）一致；"
                              "否则只能作分布诊断，不得驱动补种子或打标")
    return thr


def _is_finite(value: Any) -> bool:
    try:
        finite(value, "value")
        return True
    except ValueError:
        return False


def threshold_status(scn: Scenario, protocol: str, engine_keys: List[str],
                     thresholds: Dict[str, Any]) -> Dict[str, Any]:
    """阈值表元数据核验（调度与打标共用）。不抛错，返回判定细节。

    reasons          硬性问题：口径不符 / 临时表 / 门值非有限数 → 任何用途都拒绝。
    acceptance_reason 软性问题：未被接受 → 仅当调用方要求接受时拒绝。
    values           表中已给的门值（有限数值）。
    """
    hard: List[str] = []
    if not isinstance(thresholds, dict):
        return {"ok": False, "reasons": ["阈值表不是 JSON 对象"], "acceptance_reason": None, "values": {}}
    if thresholds.get("scenario") != scn.data["id"]:
        hard.append(f"阈值表 scenario={thresholds.get('scenario')!r} 与当前场景 {scn.data['id']!r} 不一致")
    noted_engine = thresholds.get("engine_key")
    if noted_engine and set(engine_keys) != {noted_engine}:
        hard.append(f"阈值表来自引擎 {noted_engine!r}，与本次引擎 {sorted(engine_keys)} 不一致")
    noted_protocol = (thresholds.get("protocol") or {}).get("name")
    if noted_protocol and noted_protocol != protocol:
        hard.append(f"阈值表来自协议 {noted_protocol!r}，与本次协议 {protocol!r} 不一致")
    status = thresholds.get("status")
    if status is None:
        sep = (thresholds.get("checks") or {}).get("separation")
        status = "provisional" if (thresholds.get("missing_controls")
                                   or (sep is not None and not sep.get("pass"))) else "ready"
    if status != "ready":
        hard.append(f"阈值表状态为 {status!r}（{thresholds.get('provisional_causes') or '缺对照/分离度未通过'}），"
                    "不得用于补种子或打标；先补齐对照并重跑 calibrate")
    values: Dict[str, float] = {}
    for key in GATE_KEYS:
        node = (thresholds.get("thresholds") or {}).get(key)
        v = node.get("value") if isinstance(node, dict) else node
        if v is None:
            continue
        try:
            values[key] = finite(v, f"阈值 {key}")
        except ValueError as e:
            hard.append(str(e))
    acceptance_reason = None
    if thresholds.get("accepted") is not True:
        mismatch = []
        for key, v in values.items():
            if key in IPSAE_KEYS and v in scenario_ipsae_values(scn):
                continue  # ipSAE 线可写成「引擎 × 体系」的嵌套形式：与场景里任一条一致即视为与正式门一致
            stage, field = GATE_KEYS[key]
            gate = (scn.get("gates", stage) or {})
            gate_v = gate.get(field)
            if gate.get("source") not in ("s00", "manual") or gate_v is None or abs(float(gate_v) - v) > 1e-9:
                mismatch.append(f"{key}={v}（场景 gates.{stage}.{field}={gate_v!r}, source={gate.get('source')!r}）")
        if mismatch:
            acceptance_reason = ("阈值表未被接受（accepted≠true）且与场景正式门不一致: " + "; ".join(mismatch)
                                 + "。用 calibrate --update-gates 写回场景，或人工确认后标 accepted=true")
    return {"ok": not hard, "reasons": hard, "acceptance_reason": acceptance_reason,
            "status": status, "values": values}


def check_thresholds(scn: Scenario, protocol: str, engine_keys: List[str],
                     thresholds: Dict[str, Any], *, require_accepted: bool = True,
                     purpose: str = "调度") -> Dict[str, Any]:
    """调度/打标共用的阈值表入口校验：硬性问题一律拒绝；按需要求已接受。"""
    st = threshold_status(scn, protocol, engine_keys, thresholds)
    problems = list(st["reasons"])
    if require_accepted and st["acceptance_reason"]:
        problems.append(st["acceptance_reason"])
    if problems:
        raise ValueError(f"{purpose}拒绝该阈值表: " + " | ".join(problems))
    return st


def scenario_thresholds(scn: Scenario, protocol: str, engine_keys: List[str]) -> Optional[Dict[str, Any]]:
    """从场景 gates 组装一份「已接受的正式门」阈值表；门值全空则返回 None。

    只带**调度用**的 ipTM 轴门（SCHEDULING_GATE_KEYS）——ipSAE 是打标侧的第二轴，由 `labeling.ipsae_lines`
    按引擎 × 体系解析，不进调度表。
    """
    values: Dict[str, Any] = {}
    for key in SCHEDULING_GATE_KEYS:
        stage, field = GATE_KEYS[key]
        gate = scn.get("gates", stage) or {}
        if gate.get("source") in ("s00", "manual") and gate.get(field) is not None:
            values[key] = {"value": gate[field], "rule": f"scenario gates.{stage}.{field}（source={gate['source']}）"}
    if not values:
        return None
    return {"scenario": scn.data["id"], "engine_key": engine_keys[0] if len(engine_keys) == 1 else None,
            "protocol": {"name": protocol, "seeds": scn.protocol_seeds(protocol), "source": "scenario_gates"},
            "thresholds": values, "status": "ready", "accepted": True, "source": "scenario_gates"}


def _templates_label(scn: Scenario) -> str:
    t = scn.get("target", "templates") or {}
    names = list(t.get("binary") or []) + list(t.get("ternary") or [])
    return ", ".join(names) if names else "none"


def write_outputs(scn: Scenario, thr: Dict[str, Any], out_dir: str) -> Dict[str, str]:
    from . import report
    os.makedirs(out_dir, exist_ok=True)
    out = scn.get("calibration", "output") or {}
    t_path = os.path.join(out_dir, out.get("thresholds", "s00_thresholds.json"))
    r_path = os.path.join(out_dir, out.get("report", "s00_report.md"))
    import json
    with open(t_path, "w", encoding="utf-8") as fh:
        json.dump(thr, fh, indent=1, ensure_ascii=False)
    report.calibration_report(scn, thr, r_path)
    return {"thresholds": t_path, "report": r_path}


def apply_gates(scn: Scenario, thr: Dict[str, Any]) -> Dict[str, Any]:
    """把阈值表写回场景的 gates（仅覆盖 source=s00 的项）。返回被覆盖的键。"""
    changed: Dict[str, Any] = {}
    g = scn.data.setdefault("gates", {})
    t = thr["thresholds"]
    if g.get("s05", {}).get("source") == "s00":
        g["s05"]["discard"] = t["s05_discard"]["value"]
        g["s05"]["review"] = t["s05_review"]["value"]
        changed["s05"] = dict(g["s05"])
    if g.get("s1", {}).get("source") == "s00":
        g["s1"]["pool_floor"] = t["s1_pool_floor"]["value"]
        g["s1"]["axis2_highconf"] = t["s1_axis2_highconf"]["value"]
        changed["s1"] = dict(g["s1"])
    return changed
