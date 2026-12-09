"""labeling — 用阈值表给一批引擎结果打标签（S0.5 DROP/REVIEW/PASS/PENDING/INCOMPLETE + S1 双门）。

聚合口径（用户 2026-12-09 定稿，v0.9.7 收紧）: 以「候选 × 输入版本」为单位，不以作业名为单位。
- schedule 按 seed 拆作业、首轮与补跑又是不同作业名 → 按作业名分组会把一个候选的 5 个 seed 打成 5 条标签。
- 同一候选 ID 改过输入后重新排期 → 两版输入的 base_fingerprint 不同 → **必须分别输出**，
  不得把不同输入的读数合并成一个中位数（混用两轮清单曾把 0.90/PASS 与 0.20/DROP 混成 0.55/REVIEW）。
- 读数聚合与调度**共用**「同 seed 先取中位，再对 seed 取中位」（results.median_of_seed_medians）：
  一个 seed 重复跑 3 次 0.90、另两个各 0.20 → 0.20，不会因重复运行次数多而误判。

给 --requests 时：按请求清单把作业名映射回候选与输入指纹，按「候选 × 引擎 × 协议 × 体系 × base_fingerprint」
归并，seed 是统计单位。清单同时是**预期结果集合**（v0.9.7）：
- 已排期但没有任何结果文件 → INCOMPLETE（附原因），不会从结果里消失；
- 排了多个 seed 只返回一部分 → **PENDING**（补跑未齐，不下结论；首轮单 seed 分诊保留原口径）；
- 有结果但读数非有限 → INCOMPLETE；
- 整批没有匹配结果 → 命令返回 1，`--csv` 只写表头覆盖旧文件。
不给 --requests：保留「一文件一作业」的既有多 seed 单作业入口（按作业名分组，base_fingerprint 为空）。
**显式传入空清单 ≠ 省略 --requests**：空清单只报告「无计划作业」，不退回按作业名扫描目录中的其他作业。
"""
from __future__ import annotations

import csv
import json
import os
import statistics
from typing import Any, Dict, List, Optional, Set, Tuple

from . import results as R
from .calibration import check_thresholds
from .identity import file_sha256, finite
from .scenario import Scenario

INCOMPLETE = "INCOMPLETE"
PENDING = "PENDING"
NO_RESULT = "已排期但无结果文件"


def _iter_requests(request_paths: List[str]):
    for path in request_paths:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    yield json.loads(line)


ManifestKey = Tuple[str, str, str, Optional[int]]  # (engine_key, protocol, job_name, seed)


def _req_seed(req: Dict[str, Any]) -> Optional[int]:
    s = req.get("seed")
    return int(s) if s is not None else None


def load_request_map(request_paths: List[str]) -> Dict[ManifestKey, Dict[str, Any]]:
    """requests.jsonl / evaluation.jsonl → {(engine_key, protocol, job_name, seed): 清单行}。

    **索引键是四元组**（引擎 / 协议 / 作业名 / seed），与结果归属的核对维度一致：
    - 新式作业名自带输入指纹短标识，且一作业一 seed；
    - 历史作业（经 `cache --inputs-glob` 登记后被复用）常常**一个作业名下有多个 seed**
      （如一份 modelSeeds 含 100 个 seed 的对照输入），其 fingerprint 逐 seed 不同。
    指纹冲突只在**同一四元组**对应不同 fingerprint 时才算——不能因为作业名下有多个 seed 就拒绝整份清单。
    seed 缺失的清单行以 None 占位（旧清单兼容）。
    """
    out: Dict[ManifestKey, Dict[str, Any]] = {}
    for req in _iter_requests(request_paths):
        name = req.get("job_name")
        if not name:
            raise ValueError(f"请求清单缺少 job_name: {req.get('id')!r}")
        seed = _req_seed(req)
        mk = (req.get("engine_key"), req.get("protocol"), name, seed)
        prev = out.get(mk)
        if prev and prev.get("fingerprint") != req.get("fingerprint"):
            raise ValueError(f"请求清单中作业 {name!r}（seed {seed}）对应多个输入指纹，拒绝归并："
                             f"{str(prev.get('fingerprint'))[:12]}… 与 {str(req.get('fingerprint'))[:12]}…")
        out[mk] = {"id": req["id"], "protocol": req["protocol"], "engine_key": req["engine_key"],
                   "assembly": req.get("assembly"), "fingerprint": req.get("fingerprint"),
                   "base_fingerprint": req.get("base_fingerprint"), "seed": seed,
                   "reused": bool(req.get("reused")),
                   "result_path": req.get("result_path"), "result_sha256": req.get("result_sha256")}
    return out


def lookup_meta(job_map: Dict[ManifestKey, Dict[str, Any]], *, engine_key: str, protocol: Optional[str],
                job: str, seed: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """按 (引擎, 协议, 作业名, seed) 取清单行；seed 精确优先，其次回退到该作业名下 seed 缺失的旧式行。"""
    if protocol is not None:
        hit = job_map.get((engine_key, protocol, job, seed))
        if hit is not None:
            return hit
        return job_map.get((engine_key, protocol, job, None))
    for (ekey, proto, name, s), meta in job_map.items():
        if ekey == engine_key and name == job and (s == seed or s is None):
            return meta
    return None


def iter_manifest(request_paths: Optional[List[str]]) -> List[Dict[str, Any]]:
    """清单全部行（去重后），供按引擎/协议遍历。"""
    return list(load_request_map(request_paths or []).values())


def reused_results(request_paths: List[str], *, engine_key: Optional[str] = None) -> List[Tuple[str, Optional[str]]]:
    """评估清单里**历史复用**作业的结果文件（按规范化路径去重）：[(绝对路径, sha256)]。

    schedule 的 evaluation.jsonl 把已复用的历史作业也列进来，并带上登记缓存时核验过的 result_path /
    result_sha256。label / geometry **只从这些已登记的路径读取**历史复用结果。
    engine_key 给定时只取该引擎的复用作业（评估清单可能同时含双引擎作业）。
    """
    out: List[Tuple[str, Optional[str]]] = []
    seen: Set[str] = set()
    for meta in iter_manifest(request_paths):
        if not meta["reused"] or not meta.get("result_path"):
            continue
        if engine_key is not None and meta["engine_key"] != engine_key:
            continue
        p = os.path.abspath(os.path.expanduser(meta["result_path"]))
        if p in seen:
            continue
        seen.add(p)
        out.append((p, meta.get("result_sha256")))
    return out


def reused_result_inputs(request_paths: Optional[List[str]], *,
                         engine_key: Optional[str] = None) -> List[str]:
    """历史复用结果中**当前存在且内容未变**的文件路径；用于并入 label / geometry 的读取输入。

    文件已不在 → 不纳入（该 seed 按缺结果处理，进入 PENDING / INCOMPLETE）；
    内容与登记时不同 → 报错（须重新 cache 登记后再 schedule）。
    """
    inputs: List[str] = []
    for p, sha in reused_results(request_paths or [], engine_key=engine_key):
        if not os.path.isfile(p):
            continue
        if sha and file_sha256(p) != sha:
            raise ValueError(f"历史复用结果内容已改变：{p}；须用原始输入重新 cache 登记后再 schedule")
        inputs.append(p)
    return inputs


def registered_reused_paths(request_paths: Optional[List[str]], *,
                            engine_key: Optional[str] = None) -> Set[str]:
    """评估清单里历史复用作业**已登记**的结果文件（规范化绝对路径）。

    清单模式下，凡是被清单认领为「历史复用」的 (作业, seed)，其结果**必须**是这里登记过的文件；
    扫描范围里出现同名同 seed 的其他文件（未登记、内容未核验）一律不认领、不顶替。
    """
    return {p for p, _ in reused_results(request_paths or [], engine_key=engine_key)}


def planned_jobs(request_paths: List[str], *, engine_key: str, protocol: Optional[str] = None) -> List[Dict[str, Any]]:
    """清单中属于本引擎（和协议）的计划作业；用于区分「空清单」与「无匹配结果」。"""
    return [m for m in iter_manifest(request_paths)
            if m["engine_key"] == engine_key and (protocol is None or m["protocol"] == protocol)]


def _median(vals: List[float]) -> Optional[float]:
    return statistics.median(vals) if vals else None


def _seeds_text(seeds) -> str:
    return ",".join(str(s) for s in sorted(seeds)) or "-"


def label(scn: Scenario, thresholds: Dict[str, Any], results_globs: List[str], *,
          engine_key: str = "primary", csv_path: Optional[str] = None,
          metric: str = "iptm", requests: Optional[List[str]] = None,
          allow_unaccepted: bool = False, protocol: Optional[str] = None) -> List[Dict[str, Any]]:
    """返回按「候选 × 输入版本」聚合的标签行。缺结果/部分完成/缺有限读数 → 明确状态，不静默放行。"""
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
    # 显式传入清单文件（哪怕为空）= 清单模式；省略 = 按作业名的兼容口径
    use_manifest = bool(requests)
    job_map = load_request_map(requests) if use_manifest else {}
    # 历史复用作业只接受清单里已登记（并核验过内容）的文件：扫描范围里的同名同 seed 未登记文件不认领、不顶替
    registered = registered_reused_paths(requests, engine_key=engine_key) if use_manifest else set()

    # key = (candidate, engine_key, protocol, assembly, base_fingerprint) → {seed: [readings]}
    groups: Dict[Tuple[str, str, str, str, Optional[str]], Dict[int, List[float]]] = {}
    jobs_of: Dict[Tuple[str, str, str, str, Optional[str]], set] = {}
    bad: Dict[Tuple[str, str, str, str, Optional[str]], int] = {}
    misplaced: Dict[Tuple[str, str, str, str, Optional[str]], int] = {}
    unregistered: Dict[Tuple[str, str, str, str, Optional[str]], int] = {}
    expected: Dict[Tuple[str, str, str, str, Optional[str]], Set[int]] = {}
    scanned: Dict[Tuple[str, str, str, str, Optional[str]], Set[int]] = {}
    if use_manifest:
        # 清单即预期结果集合：先把本引擎/协议的全部 (作业, seed) 登记为空组，没结果也要出行
        for (ekey_m, proto_m, job, seed), meta in sorted(job_map.items(), key=lambda kv: tuple(str(x) for x in kv[0])):
            if meta["engine_key"] != engine_key or meta["protocol"] != protocol:
                continue
            key = (meta["id"], engine_key, protocol, meta["assembly"] or default_assembly,
                   meta["base_fingerprint"])
            groups.setdefault(key, {})
            jobs_of.setdefault(key, set()).add(job)
            if seed is not None:
                expected.setdefault(key, set()).add(int(seed))
    seen_paths: Set[str] = set()
    # 历史复用结果（评估清单带 result_path）直接并入读取：不在本轮 --results 范围内也不漏算
    inputs: List[str] = list(results_globs) + reused_result_inputs(requests, engine_key=engine_key)
    for pat in inputs:
        for rec in R.scan_records(pat, engine, allowed_seeds=allowed, sample=0):
            # 重叠的 --results glob：同一结果文件（规范化路径）只计一次；不同文件的同 seed 读数是独立重复测量，保留
            sp = os.path.abspath(os.path.expanduser(rec["summary_path"]))
            if sp in seen_paths:
                continue
            seen_paths.add(sp)
            job = rec["job"]
            if use_manifest:
                # 结果归属按引擎 / 协议 / 作业名 / seed 四重核对
                meta = lookup_meta(job_map, engine_key=engine_key, protocol=protocol, job=job,
                                   seed=int(rec["seed"]))
                if meta is None:
                    misplaced_groups = [k for k in groups
                                        if k[1] == engine_key and k[2] == protocol
                                        and any(j == job for j in jobs_of.get(k, set()))]
                    if misplaced_groups:
                        # 作业名在清单里，但该 seed 不在（放错目录的结果）→ 不认领，记到该候选名下
                        misplaced[misplaced_groups[0]] = misplaced.get(misplaced_groups[0], 0) + 1
                    continue
                key = (meta["id"], engine_key, protocol, meta["assembly"] or default_assembly,
                       meta["base_fingerprint"])
                # 历史复用作业：结果必须是清单登记过的那个文件；同名同 seed 的未登记文件不认领
                if meta["reused"] and sp not in registered:
                    unregistered[key] = unregistered.get(key, 0) + 1
                    continue
                scanned.setdefault(key, set()).add(int(rec["seed"]))
            else:
                key = (job, engine_key, protocol, default_assembly, None)
            v = rec.get(metric)
            try:
                fv = finite(v, metric)
            except ValueError:
                bad[key] = bad.get(key, 0) + 1
                continue
            groups.setdefault(key, {}).setdefault(int(rec["seed"]), []).append(fv)
            jobs_of.setdefault(key, set()).add(job)

    rows: List[Dict[str, Any]] = []
    for key in sorted(groups.keys() | bad.keys(), key=lambda k: tuple(str(x) for x in k)):
        cand, ekey, proto, asm, base_fp = key
        seed_readings = groups.get(key, {})
        per_seed = {s: _median(v) for s, v in seed_readings.items()}
        vals = [v for v in per_seed.values() if v is not None]
        n_readings = sum(len(v) for v in seed_readings.values())
        n_bad = bad.get(key, 0)
        n_misplaced = misplaced.get(key, 0)
        expected_seeds = expected.get(key, set())
        missing_files = sorted(expected_seeds - scanned.get(key, set()))       # 连结果文件都没有
        incomplete_seeds = sorted(expected_seeds - set(per_seed))              # 缺文件或读数非有限
        n_unregistered = unregistered.get(key, 0)
        notes = (f"；{n_bad} 条非有限读数被拒" if n_bad else "") + \
                (f"；{n_misplaced} 份结果 seed 与清单不符（放错目录，已忽略）" if n_misplaced else "") + \
                (f"；{n_unregistered} 份同名同 seed 但未登记的结果文件被忽略（历史复用只认清单登记过的文件）"
                 if n_unregistered else "")
        row: Dict[str, Any] = {"candidate": cand, "engine_key": ekey, "protocol": proto, "assembly": asm,
                               "base_fingerprint": base_fp, "n_seeds": len(vals),
                               "n_expected_seeds": len(expected_seeds) or None,
                               "n_readings": n_readings, "n_bad_readings": n_bad,
                               "n_misplaced": n_misplaced, "n_unregistered": n_unregistered,
                               "missing_seeds": _seeds_text(missing_files),
                               "jobs": ";".join(sorted(jobs_of.get(key, set())))}
        if not vals:
            reason = NO_RESULT if (n_readings == 0 and base_fp is not None) else "无非有限读数"
            if missing_files:
                reason += f"；缺 seed {missing_files}（已排期未返回）"
            row.update({"median_iptm": None, "s05": INCOMPLETE, "s1_in_pool": None,
                        "s1_axis2_highconf": None, "status": INCOMPLETE, "reason": reason + notes})
        else:
            med = R.median_of_seed_medians(seed_readings)
            gates = {"s1_in_pool": (med >= floor) if floor is not None else None,
                     "s1_axis2_highconf": (med >= axis2) if axis2 is not None else None}
            # PENDING / INCOMPLETE 不给 S1 晋级信号：下游若只筛 s1_* 两列，不能提前推进未完成/无法判定的候选
            no_gates = {"s1_in_pool": None, "s1_axis2_highconf": None}
            if incomplete_seeds and len(expected_seeds) > 1:
                if missing_files:
                    # 排了多个 seed 只回来一部分：补跑未齐，不下结论（首轮单 seed 分诊不走此分支）
                    row.update({"median_iptm": round(med, 6), "s05": PENDING, **no_gates, "status": PENDING,
                                "reason": f"缺 seed {missing_files}（已排期未返回，补跑未齐，不下结论）" + notes})
                else:
                    row.update({"median_iptm": round(med, 6), "s05": INCOMPLETE, **no_gates, "status": INCOMPLETE,
                                "reason": f"seed {incomplete_seeds} 有结果但读数非有限数，无法判定" + notes})
            else:
                row.update({"median_iptm": round(med, 6),
                            "s05": "DROP" if med < d_line else ("REVIEW" if med < r_line else "PASS"),
                            **gates,
                            "status": "LOW_SEEDS" if len(vals) < 3 else "OK",
                            "reason": ("seed 数 <3，标签不可靠" if len(vals) < 3 else "") + notes})
        rows.append(row)
    if csv_path:
        _write_csv(csv_path, rows)
    return rows


def _sort_key(r: Dict[str, Any]) -> Tuple[int, float]:
    return (1, 0.0) if r["median_iptm"] is None else (0, -r["median_iptm"])


def _write_csv(path: str, rows: List[Dict[str, Any]]) -> None:
    """即使本轮无行也写表头：旧 CSV 会被覆盖，不会被当成本轮产物。"""
    fields = ["candidate", "base_fingerprint", "engine_key", "protocol", "assembly", "n_seeds",
              "n_expected_seeds", "n_readings", "n_bad_readings", "n_misplaced", "n_unregistered", "missing_seeds",
              "median_iptm",
              "s05", "s1_in_pool", "s1_axis2_highconf", "status", "reason", "jobs"]
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(sorted(rows, key=_sort_key))


def summarize_labels(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    import collections
    c = collections.Counter(r["s05"] for r in rows)
    low = [r["candidate"] for r in rows if r["s05"] not in (INCOMPLETE, PENDING) and r["n_seeds"] < 3]
    incomplete = [r["candidate"] for r in rows if r["s05"] == INCOMPLETE]
    pending = [r["candidate"] for r in rows if r["s05"] == PENDING]
    no_result = [r["candidate"] for r in rows if NO_RESULT in (r.get("reason") or "")]
    misplaced = [r["candidate"] for r in rows if r.get("n_misplaced")]
    unregistered = [r["candidate"] for r in rows if r.get("n_unregistered")]
    versions: Dict[str, set] = collections.defaultdict(set)
    for r in rows:
        if r.get("base_fingerprint"):
            versions[r["candidate"]].add(r["base_fingerprint"])
    multi = {cand: sorted(v) for cand, v in versions.items() if len(v) > 1}
    return {"n": len(rows), "DROP": c["DROP"], "REVIEW": c["REVIEW"], "PASS": c["PASS"],
            "PENDING": c[PENDING], "INCOMPLETE": c[INCOMPLETE],
            "low_seed_jobs": low, "incomplete_jobs": incomplete, "pending_jobs": pending,
            "no_result_jobs": no_result, "misplaced_jobs": misplaced, "unregistered_jobs": unregistered,
            "multi_version_candidates": multi}
