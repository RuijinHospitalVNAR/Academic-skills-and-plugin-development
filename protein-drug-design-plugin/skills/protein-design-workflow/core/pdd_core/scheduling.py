"""提交前序列去重、已验证缓存复用，以及近门/晋级候选的按需补种子。"""
from __future__ import annotations

import csv
import glob
import hashlib
import json
import os
import re
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

from . import engine_inputs as E
from . import results as R
from .calibration import GATE_KEYS, SCHEDULING_GATE_KEYS, check_thresholds, scenario_thresholds  # noqa: F401  (GATE_KEYS 再导出)
from .identity import file_key, fingerprints, fingerprints_for_seeds, job_fingerprint_tag, load_cache
from .scenario import Scenario
from .seqio import check_protein, read_fasta


def isolation_tag(entries: List[Dict[str, Any]]) -> str:
    """补跑运行标识：同一批被隔离的登记记录 → 同一个 6 位标识。

    由「缓存文件 + 行号 + 结果路径 + 登记哈希」决定：缓存状态不变时重跑 plan 不会改名（作业名稳定），
    被隔离的记录变了（又坏了一条）才会换标识——每次补跑都能与被替代的旧文件区分开。
    """
    ident = sorted({f"{e.get('cache')}|{e.get('line')}|{e.get('result_path')}|{e.get('result_sha256')}"
                    for e in entries})
    return hashlib.sha256("\n".join(ident).encode("utf-8")).hexdigest()[:6]


def gate_value(thresholds: Dict[str, Any], name: str) -> Optional[float]:
    value = (thresholds.get("thresholds") or {}).get(name, {}).get("value")
    return float(value) if value is not None else None


def _num(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{what} 不是有效数值: {value!r}")
    v = float(value)
    if v != v or v in (float("inf"), float("-inf")):
        raise ValueError(f"{what} 不是有限数值: {value!r}")
    return v


def resolve_thresholds(scn: Scenario, protocol: str, engines: List[str],
                       thresholds: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """调度用阈值表：显式 --thresholds 优先；否则读场景 gates 里已声明的正式门。

    两者都没有而场景又配置了近门/晋级规则 → 报错而不是静默不补种子。
    """
    adaptive = any(cfg is not None for cfg in (
        (scn.data.get("scheduling", {}).get("protocols", {}) or {}).get(protocol, {}).get(k)
        for k in ("near_gate", "promotion_gate")))
    if thresholds is None:
        thresholds = scenario_thresholds(scn, protocol, engines)
        if thresholds is None and adaptive:
            raise ValueError(f"协议 {protocol} 配置了近门/晋级补种子，但场景 gates 未声明正式门且未提供 "
                             "--thresholds；请先 calibrate --update-gates 或移除补种子规则")
        if thresholds is None:
            return None
    check_thresholds(scn, protocol, engines, thresholds, require_accepted=True, purpose="调度")
    return thresholds


def read_candidates(path: str) -> List[Dict[str, str]]:
    if path.lower().endswith((".fa", ".fasta", ".faa")):
        rows = [{"id": h.split()[0], "sequence": s} for h, s in read_fasta(path)]
    else:
        with open(path, encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            fields = set(reader.fieldnames or [])
            id_col = next((k for k in ("id", "binder", "name") if k in fields), None)
            seq_col = next((k for k in ("sequence", "seq") if k in fields), None)
            if not id_col or not seq_col:
                raise ValueError("候选 CSV 必须有 id（或 binder/name）与 sequence（或 seq）列")
            rows = [{"id": r[id_col], "sequence": r[seq_col]} for r in reader]
    if not rows:
        raise ValueError("候选列表为空")
    out, ids = [], set()
    for row in rows:
        name = row["id"].strip()
        if not name or name in ids:
            raise ValueError(f"候选 id 为空或重复: {name!r}")
        ids.add(name)
        out.append({"id": name, "sequence": check_protein(row["sequence"], name)})
    return out


def config(scn: Scenario, protocol: str) -> Dict[str, Any]:
    raw = (scn.data.get("scheduling", {}).get("protocols", {}) or {}).get(protocol, {})
    seeds = scn.protocol_seeds(protocol)
    for k in ("near_gate", "promotion_gate"):
        if raw.get(k) and raw[k] not in SCHEDULING_GATE_KEYS:
            raise ValueError(f"scheduling.protocols.{protocol}.{k}={raw[k]!r} 不是 ipTM 轴的门：调度（近门 / "
                             "晋级补种子）只看 ipTM 轴；ipSAE 是打标侧的第二轴，不驱动补种子")
    return {"enabled": raw.get("enabled", True),
            "initial_seeds": raw.get("initial_seeds", len(seeds) if seeds else None),
            "near_gate": raw.get("near_gate"), "near_margin": raw.get("near_margin"),
            "near_gate_seeds": raw.get("near_gate_seeds"),
            "promotion_gate": raw.get("promotion_gate"),
            "promotion_seeds": raw.get("promotion_seeds"),
            "seed_list": raw.get("seed_list") or seeds,
            "note": raw.get("note", "")}


def _write_csv(path: str, rows: List[Dict[str, Any]], fields: List[str]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def plan(scn: Scenario, candidates_path: str, out_dir: str, *, protocol: str,
         engine_keys: Optional[List[str]] = None, cache_paths: Optional[List[str]] = None,
         thresholds: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    cfg = config(scn, protocol)
    if not cfg["enabled"]:
        raise ValueError(f"协议 {protocol} 的 scheduling.enabled=false，核心不为该协议生成作业计划"
                         + (f"：{cfg['note']}" if cfg["note"] else "；请先按场景说明补齐前提"))
    if not cfg["seed_list"]:
        raise ValueError(f"协议 {protocol} 的 seeds_mode=any；须在 scheduling.protocols.{protocol}.seed_list 显式给种子")
    pool = [int(s) for s in cfg["seed_list"]]
    if len(set(pool)) != len(pool):
        raise ValueError("scheduling.seed_list 不允许重复")
    engines = engine_keys or scn._protocol_engines(scn.protocol(protocol))
    for key in engines:
        if key not in scn._protocol_engines(scn.protocol(protocol)):
            raise ValueError(f"引擎 {key} 不在协议 {protocol} 中")
    thresholds = resolve_thresholds(scn, protocol, engines, thresholds)
    threshold_source = (thresholds or {}).get("source") or ("thresholds_file" if thresholds else None)
    # 旧缓存只读体检（v0.9.33 P2；v0.9.34 P2 单趟扫描）：可恢复问题（结果文件缺失 / 行格式损坏 / 登记的
    # full_data 与结构缺失 · 哈希变化 · 无效 · 不是当前布局会认领的文件、作业名错配）**只隔离这一条**，
    # 正常缓存继续复用；必须中止的问题（来源冲突、结果内容变化）由 load_cache 抛错。
    cache_audit: List[Dict[str, Any]] = []
    engines_map = {k: scn.engine(k) for k in scn.engines()}
    cache = load_cache(cache_paths or [], problems=cache_audit, engines=engines_map) if cache_paths else {}
    # 被隔离的记录按 (base_fingerprint, seed) 归到补跑作业名下；归属不到（行损坏 / 缺字段）的记录无法排除
    # 它属于本轮某个补跑 seed——保守起见本轮全部新提交都带运行标识
    superseded_by_seed: Dict[Tuple[str, int], List[Dict[str, Any]]] = defaultdict(list)
    # v0.9.37 P2-§3：身份未核实的记录（untrusted_identity：seed / 作业名被改、未知引擎、布局无法解析等）
    # 不得用于指定补跑 seed 归属，但仍按输入指纹（base_fingerprint）把已知的异常路径写进同 base 新提交行
    # 的 superseded——打标 / 几何按路径排除旧文件，补跑结果回来前旧文件不能顶替
    isolated_by_base: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    unattributed: List[Dict[str, Any]] = []
    for p in cache_audit:
        if p.get("kind") == "fatal":
            continue
        if p.get("duplicate_of_verified"):
            # 坏副本（v0.9.38 P2-§2）：其路径另有已核验的完整登记——只隔离这一条，既不归属也不写进任何
            # 补跑行的 superseded（修复前同一路径既复用又被排除，打标 / 几何跳过已核验的读数，新作业全部
            # 收齐后仍 4/5）
            continue
        seed_v = p.get("seed")
        # 归属必须**正面核实**（v0.9.38 P1）：身份未经核验是默认状态，只有 identity_verified（按当前布局
        # 核实登记的作业名与 seed 一致）且 seed 是整数的记录才可按 seed 精确归属。修复前用「没有
        # untrusted_identity」代替核实——结构损坏 / 类型异常（seed 改错且 pae_sha256=null、iptm 存成字符串、
        # engine_key=[]）的早退分支不带该标记，被按自报 seed 归属，真正要补的 seed 沿用旧作业名且无补跑
        # 标识，旧文件在补跑前就能让三个入口通过
        if p.get("base_fingerprint") and isinstance(seed_v, int) and not isinstance(seed_v, bool) \
                and p.get("result_path") and p.get("identity_verified"):
            superseded_by_seed[(str(p["base_fingerprint"]), int(seed_v))].append(p)
        else:
            # 只有非空合法路径才进入按路径排除的集合（v0.9.39 P2-§5）：result_path 为数字 / 数组 / 对象的
            # 损坏行仍保留在 cache_audit（原值 + 行号）并让本轮新提交带补跑标识，但不写进 superseded——
            # 修复前原类型被原样写入清单，验收 1/1 之后 label / geometry 在路径函数上抛 TypeError
            if p.get("base_fingerprint") and isinstance(p.get("result_path"), str) and p["result_path"]:
                isolated_by_base[str(p["base_fingerprint"])].append(p)
            unattributed.append(p)
    fallback_tag = isolation_tag(unattributed) if unattributed else None
    by_base: Dict[str, Dict[int, List[Dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for readings in cache.values():
        for row in readings:
            by_base[row["base_fingerprint"]][int(row["seed"])].append(row)
    candidates = read_candidates(candidates_path)
    representatives: Dict[str, Dict[str, str]] = {}
    aliases: List[Dict[str, str]] = []
    unique = []
    for row in candidates:
        if row["sequence"] in representatives:
            aliases.append({**row, "representative": representatives[row["sequence"]]["id"]})
        else:
            representatives[row["sequence"]] = row
            unique.append(row)
    for key in engines:
        seen: Dict[str, str] = {}
        for candidate in unique:
            cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", candidate["id"])
            if cleaned in seen:
                raise ValueError(f"候选 ID 规范化后冲突: {seen[cleaned]!r} 与 {candidate['id']!r} "
                                 f"都会生成 job 名 {cleaned!r}")
            seen[cleaned] = candidate["id"]
    os.makedirs(out_dir, exist_ok=True)
    # requests   = 仅新提交作业 → 运行端派单、cache --requests 登记
    # evaluation = 已复用的历史作业 + 新提交作业 → label / geometry 的完整预期结果集合
    #              （只拿 requests 打标会把复用的 seed 漏掉：目标 5 个 seed、复用 1 个、提交 4 个 → 4/4）
    decisions, submissions, requests, evaluation = [], [], [], []
    pending_inputs: List[Tuple[str, Dict[str, Any], Dict[str, Any]]] = []
    n_reused_rows = 0
    # PAE 政策：引擎声明 pae_required_min_seeds 且协议 seed 数达到阈值 → 该协议全部作业必须带 PAE 计算
    #（ipSAE 第二轴的原料；缺 PAE 的结果在 cache --requests 登记时会被拒绝）
    def _pae_policy(key: str) -> Tuple[bool, str]:
        eng = scn.engine(key)
        pae_min = eng.get("pae_required_min_seeds")
        if not pae_min or len(pool) < int(pae_min):
            return False, ""
        return True, eng.get("pae_run_flag") or "--need_atom_confidence true"

    pae_policies = {key: _pae_policy(key) for key in engines}
    pae_required_n = 0
    n_resubmitted = 0
    for candidate in unique:
        for key in engines:
            engine = scn.engine(key)
            asm_name = scn.protocol(protocol).get("assembly", "binary")
            job = E.build_job(scn, name=candidate["id"], engine_key=key, assembly_name=asm_name,
                              seeds=[pool[0]], design_sequence=candidate["sequence"],
                              msa_dir=os.path.join(out_dir, "msa"))
            ids = fingerprints(scn, job, key, protocol, pool[0])
            base = ids["base_fingerprint"]
            observed = dict(by_base.get(base, {}))
            # **第二道检查**（v0.9.39 P1-§3）：把缓存用于本轮候选之前，用当前输入与对应 seed 重算预期
            # 指纹，只接受一致的记录——登记的 base_fingerprint 与本候选一致、但 fingerprint / 作业名 /
            # 结果路径仍属于另一候选的记录不得计入（修复前 B 由 PENDING 4/5 变 OK / PASS 5/5）。输入只
            # 规范化一次（不按 seed 重复读取 MSA 等大文件）；不一致的记录隔离并明确补跑。
            exp_fp = fingerprints_for_seeds(scn, job, key, protocol, sorted(set(pool) | set(observed)))
            misfit = [(seed, row) for seed, readings in observed.items() for row in readings
                      if row.get("fingerprint") != exp_fp.get(str(seed))]
            if misfit:
                observed = {seed: [r for r in readings if r.get("fingerprint") == exp_fp.get(str(seed))]
                            for seed, readings in observed.items()}
                observed = {seed: readings for seed, readings in observed.items() if readings}
                for seed, row in misfit:
                    rec = {"cache": row.get("_cache"), "line": row.get("_line"),
                           "job_name": row.get("job_name"), "seed": int(seed),
                           "result_path": row.get("result_path"), "result_sha256": row.get("result_sha256"),
                           "fingerprint": row.get("fingerprint"), "base_fingerprint": row.get("base_fingerprint"),
                           "kind": "recoverable",
                           "reason": (f"登记指纹与当前候选 {candidate['id']!r} 的输入 × seed {seed} 重算结果不一致"
                                      f"（登记 fingerprint {str(row.get('fingerprint'))[:12]}…，重算 "
                                      f"{exp_fp.get(str(seed), '?')[:12]}…）——该结果不属于本候选的这个 seed，"
                                      "隔离该记录并补跑；对来源可疑的缓存请用原始提交清单重新登记"),
                           "untrusted_identity": False, "identity_verified": True}
                    cache_audit.append(rec)
                    superseded_by_seed[(base, int(seed))].append(rec)
            # 与打标共用「同 seed 先取中位，再对 seed 取中位」：重复运行次数不参与统计
            per_seed = {seed: [_num(row["iptm"], f"缓存 iptm（{row['job_name']} seed {row['seed']}）")
                               for row in readings]
                        for seed, readings in observed.items() if seed in pool}
            # 评估清单纳入协议种子池内**全部**已核验读数（含 extra_cached_seeds，与上面的中位数同口径）
            for seed in sorted(per_seed):
                for row in observed[seed]:
                    evaluation.append({
                        "id": candidate["id"], "engine_key": key, "protocol": protocol, "assembly": asm_name,
                        "seed": seed, "job_name": row["job_name"], "fingerprint": row["fingerprint"],
                        "base_fingerprint": row["base_fingerprint"], "reused": True,
                        "result_path": row["result_path"], "result_sha256": row["result_sha256"],
                        "cached_iptm": row["iptm"],
                        **({"pae_path": row["pae_path"], "pae_sha256": row.get("pae_sha256"),
                            "structure_path": row["structure_path"], "structure_sha256": row.get("structure_sha256")}
                           if row.get("pae_path") and row.get("structure_path") else {})})
                    n_reused_rows += 1
            median = R.median_of_seed_medians(per_seed)
            n_readings = sum(len(v) for v in per_seed.values())
            target = int(cfg["initial_seeds"])
            decision = "initial"
            near_value = gate_value(thresholds, cfg["near_gate"]) if thresholds and cfg["near_gate"] else None
            promote_value = gate_value(thresholds, cfg["promotion_gate"]) if thresholds and cfg["promotion_gate"] else None
            if thresholds:
                for gate_name in (cfg["near_gate"], cfg["promotion_gate"]):
                    if gate_name and gate_value(thresholds, gate_name) is None:
                        raise ValueError(f"阈值表缺少调度所需的有效门值: {gate_name}")
            if median is not None and near_value is not None and cfg["near_margin"] is not None \
                    and abs(median - near_value) <= float(cfg["near_margin"]):
                target = max(target, int(cfg["near_gate_seeds"]))
                decision = "near_gate_topup"
            if median is not None and promote_value is not None and median >= promote_value:
                target = max(target, int(cfg["promotion_seeds"]))
                decision = "promotion_topup"
            selected = pool[:target]
            missing = [s for s in selected if s not in observed]
            reused = [s for s in selected if s in observed]
            extra_cache = [s for s in observed if s in pool and s not in selected]
            if not missing:
                decision = "reuse_complete" if not extra_cache else "reuse_extra_observations"
            # ipSAE 门启用的引擎 × 体系：复用 seed 的读数行全部缺原料（旧格式缓存只登记了 summary）时，
            # 打标会按缺原料 INCOMPLETE——排期即提示哪些 seed 需要补跑 / 重新登记（不改变提交判定）
            from .labeling import ipsae_lines
            ipsae_rerun = []
            if any(v is not None for v in ipsae_lines(scn, {}, engine_key=key, assembly=asm_name)):
                ipsae_rerun = [s for s in reused
                               if observed.get(s) and not any(r.get("pae_path") for r in observed[s])]
            job_dir = os.path.join(out_dir, "jobs", key)
            resubmitted: List[int] = []
            for seed in missing:
                # 作业名携带输入指纹短标识：候选 id 相同但输入改变时不会与旧结果同名。
                raw_name = f"{candidate['id']}--{protocol}--{key}--seed{seed}--{job_fingerprint_tag(base)}"
                sup = superseded_by_seed.get((base, int(seed)), [])
                iso = isolated_by_base.get(base, [])
                entries: List[Dict[str, Any]] = []
                seen_sup = set()
                for e in sup + iso:
                    k = (str(e.get("cache")), str(e.get("line")), str(e.get("job_name")), str(e.get("seed")),
                         str(e.get("result_path")))
                    if k not in seen_sup:
                        seen_sup.add(k)
                        entries.append(e)
                tag = isolation_tag(sup) if sup else fallback_tag
                if tag:
                    # 补跑与被替代的旧文件可区分（v0.9.34 P1）：作业名带运行标识，旧作业名的结果不会再被
                    # 同名同 seed 认领——补跑结果回来之前，旧文件填不上这个空缺。输入指纹不含作业名，
                    # 仍是同一输入；被隔离记录的身份写进清单行（superseded）供打标 / 几何排除与追溯。
                    raw_name += f"--r{tag}"
                    resubmitted.append(int(seed))
                name = re.sub(r"[^A-Za-z0-9_.-]+", "_", raw_name)
                job = E.build_job(scn, name=name, engine_key=key, assembly_name=asm_name,
                                  seeds=[seed], design_sequence=candidate["sequence"],
                                  msa_dir=os.path.join(out_dir, "msa"))
                ids = fingerprints(scn, job, key, protocol, seed)
                input_path = os.path.join(job_dir, name + ".json")
                pending_inputs.append((input_path, job, engine))   # 清单外旧任务检查通过后再写（v0.9.39 P2-§4）
                row = {"id": candidate["id"], "sequence": candidate["sequence"],
                       "engine_key": key, "protocol": protocol, "assembly": asm_name,
                       "seed": seed, "job_name": name, "input": os.path.abspath(input_path), **ids}
                if tag:
                    row["resubmit_tag"] = tag
                if entries:
                    # v0.9.37 P1-§1：保留被替代记录的 fingerprint / base_fingerprint（不同输入的记录不可相互
                    # 替代；打标 / 几何按记录核对替代关系，只排除确实被替代的那个结果路径）
                    row["superseded"] = [{"job_name": e.get("job_name"),
                                          "result_path": e.get("result_path") if isinstance(e.get("result_path"), str)
                                          and e.get("result_path") else None,
                                          "result_sha256": e.get("result_sha256"),
                                          "fingerprint": e.get("fingerprint"),
                                          "base_fingerprint": e.get("base_fingerprint"),
                                          "cache": e.get("cache"), "line": e.get("line"),
                                          "reason": e.get("reason")} for e in entries]
                if pae_policies[key][0]:
                    row["pae_required"] = True
                    row["pae_run_flag"] = pae_policies[key][1]
                    pae_required_n += 1
                submissions.append(row)
                requests.append(row)
                evaluation.append({**row, "reused": False})
            n_resubmitted += len(resubmitted)
            decisions.append({"id": candidate["id"], "sequence": candidate["sequence"], "engine_key": key,
                              "protocol": protocol, "decision": decision, "base_fingerprint": base,
                              "n_cached": n_readings, "n_seeds_cached": len(per_seed),
                              "n_reused": sum(len(observed[s]) for s in reused),
                              "n_submit": len(missing),
                              "target_seeds": target, "cached_iptm_median": round(median, 6) if median is not None else None,
                              "reused_seeds": json.dumps(reused), "extra_cached_seeds": json.dumps(extra_cache),
                              "submitted_seeds": json.dumps(missing),
                              "resubmitted_seeds": json.dumps(resubmitted),
                              "ipsae_rerun_seeds": json.dumps(ipsae_rerun),
                              "available_pool_seeds": len(pool), "note": cfg["note"]})
    for alias in aliases:
        decisions.append({**alias, "engine_key": "", "protocol": protocol,
                          "decision": "duplicate_sequence", "n_cached": 0, "n_reused": 0,
                          "n_submit": 0, "target_seeds": 0, "note": "复用 representative 的全部同协议结果"})
    # 写计划前核对：有效复用路径与被隔离路径（superseded）的交集必须为空（v0.9.38 P2-§2）——同一路径既被
    # 复用又被排除时，打标 / 几何会跳过已核验的读数，补跑齐了仍缺 1 份；这种计划不能交给运行端
    # 判定用物理文件身份（软链接 / 硬链接别名与真实路径是同一个文件，v0.9.39 P1-§2）
    _reuse_paths = {file_key(r["result_path"]): r["result_path"] for r in evaluation
                    if r.get("reused") and isinstance(r.get("result_path"), str) and r["result_path"]}
    _excluded: Dict[Tuple[Any, ...], str] = {}
    _excluded_paths: Dict[Tuple[Any, ...], str] = {}
    for r in submissions:
        for e in r.get("superseded") or []:
            path = e.get("result_path") if isinstance(e, dict) else None
            if isinstance(path, str) and path:
                k = file_key(path)
                _excluded.setdefault(k, r["job_name"])
                _excluded_paths.setdefault(k, path)
    _both = sorted(set(_reuse_paths) & set(_excluded))
    if _both:
        raise ValueError("计划内部冲突：以下结果（物理同一文件）既是有效复用路径又被写进补跑行的 superseded"
                         "（排除路径）："
                         + "；".join(f"{_reuse_paths[k]}（补跑作业 {_excluded[k]!r}，排除登记 "
                                     f"{_excluded_paths[k]}）" for k in _both[:5])
                         + "——请核对原始登记并重新生成计划；仅缩小扫描范围不能解决这种冲突")
    # **复用输出目录时的清单外旧任务检查**（v0.9.39 P2-§4）：--out 已存在时，作业目录里不在本轮清单内的
    # 旧输入文件会随整目录同步混入派单——修复前覆盖清单后旧文件仍留在目录（清单 0 份、目录 5 份）。
    # 遇到清单外任务直接拒绝并说明位置，保留历史文件、不自动清空用户目录；请为每次计划使用新的 --out。
    planned = {os.path.abspath(p) for p, _, _ in pending_inputs}
    stray: List[str] = []
    for key in engines:
        jd = os.path.join(out_dir, "jobs", key)
        if not os.path.isdir(jd):
            continue
        for f in glob.glob(os.path.join(jd, "**", "*.json"), recursive=True):
            if os.path.abspath(f) not in planned:
                stray.append(os.path.abspath(f))
    if stray:
        raise ValueError(f"输出目录 {out_dir} 的作业目录含本轮清单之外的旧任务输入文件 {len(stray)} 份（如 "
                         + "；".join(stray[:5]) + "）——复用输出目录会混入旧任务；请为本次计划使用新的 --out "
                         "目录，或核对后手动移走旧文件（本轮未写入清单与输入）")
    for input_path, job_, engine_ in pending_inputs:
        E.dump_job(job_, engine_, input_path)
    _write_csv(os.path.join(out_dir, "decisions.csv"), decisions,
               ["id", "sequence", "representative", "engine_key", "protocol", "decision",
                "n_cached", "n_seeds_cached", "n_reused", "n_submit", "target_seeds", "cached_iptm_median",
                "reused_seeds", "extra_cached_seeds", "submitted_seeds", "resubmitted_seeds",
                "ipsae_rerun_seeds", "available_pool_seeds", "base_fingerprint", "note"])
    _write_csv(os.path.join(out_dir, "submissions.csv"), submissions,
               ["id", "engine_key", "protocol", "seed", "job_name", "input", "fingerprint", "base_fingerprint"])
    request_path = os.path.join(out_dir, "requests.jsonl")
    with open(request_path, "w", encoding="utf-8") as fh:
        for row in requests:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    evaluation_path = os.path.join(out_dir, "evaluation.jsonl")
    with open(evaluation_path, "w", encoding="utf-8") as fh:
        for row in evaluation:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    info = {"scenario": scn.data["id"], "protocol": protocol, "candidates": len(candidates),
            "unique_sequences": len(unique), "duplicate_sequences": len(aliases),
            "cached_results": sum(int(r["n_reused"]) for r in decisions),
            "submissions": len(submissions), "requests": request_path,
            "evaluation": evaluation_path, "evaluation_jobs": len(evaluation),
            "evaluation_reused_jobs": n_reused_rows,
            "decisions": os.path.join(out_dir, "decisions.csv"), "jobs": os.path.join(out_dir, "jobs"),
            "adaptive_enabled": bool(thresholds and (cfg["near_margin"] is not None or cfg["promotion_gate"])),
            "threshold_source": threshold_source,
            "threshold_status": (thresholds or {}).get("status"),
            "pae_required_jobs": pae_required_n,
            # 旧缓存只读体检（v0.9.33 P2 / v0.9.34）：这些登记记录已隔离、不参与复用，本轮按新提交处理；
            # 保留缓存文件名 / 行号 / 结果路径，合并多个缓存时仍能定位来源
            "cache_audit": [{"cache": p.get("cache"), "line": p.get("line"), "job_name": p.get("job_name"),
                             "seed": p.get("seed"), "result_path": p.get("result_path"),
                             "kind": p.get("kind"), "reason": p.get("reason"),
                             "identity_verified": bool(p.get("identity_verified")),
                             **({"duplicate_of_verified": True} if p.get("duplicate_of_verified") else {})}
                            for p in cache_audit],
            # 补跑作业（作业名带运行标识 --r<tag>，与被替代的旧文件可区分）
            "resubmitted_jobs": n_resubmitted,
            "pae_run_flag": next((f for on, f in pae_policies.values() if on), None),
            "note": cfg["note"]}
    # 旧格式缓存（只登记 summary）的复用 seed：启用 ipSAE 的引擎 × 体系下打标会按缺原料 INCOMPLETE
    rerun_seeds = {}
    for r in decisions:
        seeds = json.loads(r.get("ipsae_rerun_seeds") or "[]")
        if seeds:
            rerun_seeds[f"{r['id']}/{r['engine_key']}"] = seeds
    if rerun_seeds:
        n_seeds = sum(len(v) for v in rerun_seeds.values())
        info["ipsae_rerun_seeds"] = rerun_seeds
        info["ipsae_rerun_hint"] = (f"{len(rerun_seeds)} 个候选的 {n_seeds} 个复用 seed 来自旧格式缓存"
                                    "（登记时无 PAE/结构）：ipSAE 门已启用，打标将按缺原料 INCOMPLETE——"
                                    "有原始 PAE 的请用原始输入重新 cache 登记，确实缺 PAE 的 seed 须带开关补跑")
    with open(os.path.join(out_dir, "plan.json"), "w", encoding="utf-8") as fh:
        json.dump(info, fh, indent=2, ensure_ascii=False)
    return info
