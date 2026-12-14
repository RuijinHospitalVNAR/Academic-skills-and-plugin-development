"""results — 引擎结果解析（输出布局与读数键名适配）。

布局是引擎特定的目录约定，核心通过 layout 名（或 custom 正则）适配，不硬编码某战役路径：
  mol1 / opendde : .../<job>/seed_<seed>/predictions/<job>_summary_confidence_sample_<n>.json
  af3            : .../<job>/seed-<seed>_sample-<n>/<job>_summary_confidences.json
读数键名同样可适配（mol/OD 用 token_pair_pae，AF3 用 pae）。
"""
from __future__ import annotations

import collections
import glob
import json
import os
import re
from typing import Any, Dict, Iterable, List, Optional

LAYOUT_REGEX = {
    "mol1": r"(?P<job>[^/]+)/seed_(?P<seed>\d+)/predictions/[^/]*summary_confidence_sample_(?P<sample>\d+)\.json$",
    "opendde": r"(?P<job>[^/]+)/seed_(?P<seed>\d+)/predictions/[^/]*summary_confidence_sample_(?P<sample>\d+)\.json$",
    "af3": r"(?P<job>[^/]+)/seed-(?P<seed>\d+)_sample-(?P<sample>\d+)/[^/]*summary_confidences\.json$",
}
DEFAULT_METRIC_KEYS = {"iptm": "iptm", "ptm": "ptm", "chain_pair_iptm": "chain_pair_iptm",
                       "ranking_score": "ranking_score", "pae": "pae"}


def _regex_for(engine: Dict[str, Any]) -> re.Pattern:
    res = engine.get("results") or {}
    layout = res.get("layout", "mol1")
    pat = res.get("path_regex") or LAYOUT_REGEX.get(layout)
    if not pat:
        raise ValueError(f"layout={layout} 需要 path_regex")
    return re.compile(pat)


def extract_metrics(summary: Dict[str, Any], metric_keys: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    keys = dict(DEFAULT_METRIC_KEYS)
    keys.update(metric_keys or {})
    out: Dict[str, Any] = {}
    for logical, actual in keys.items():
        if actual in summary:
            out[logical] = summary[actual]
    return out


_SAMPLE_IDX = re.compile(r"_sample_(\d+)")
_SAMPLE_IDX_TAIL = re.compile(r"_sample_(\d+)\.[^.]+$")      # 文件名**末尾**的样本编号（v0.9.32）
_SUMMARY_NAME = re.compile(r"^(?P<job>.+)_summary_confidence_sample_(?P<sample>\d+)\.json$")
_STRUCT_NAME = re.compile(r"^(?P<job>.+)_sample_(?P<sample>\d+)\.cif$")


def _sample_index(name: str) -> Optional[int]:
    """从文件名提取完整样本编号（`_sample_N` → N）；无编号返回 None。

    **取末尾那一个**（v0.9.32 P1）：候选名本身可以含 `_sample_42`，如 `cand_sample_42_sample_0.cif`
    的样本编号是 0——取首个会把 42 当编号、误报缺结构。
    """
    m = _SAMPLE_IDX_TAIL.search(name) or _SAMPLE_IDX.search(name)
    return int(m.group(1)) if m else None


def _standard_layout(res: Dict[str, Any]) -> bool:
    """mol1 / opendde 标准布局（CIF = `<job>_sample_N.cif`、summary = `<job>_summary_confidence_sample_N.json`）。

    自定义 `path_regex` 与 af3 布局不适用作业名交叉核对（文件名约定不同），保持既有行为。
    """
    return res.get("layout", "mol1") in ("mol1", "opendde") and not res.get("path_regex")


def full_data_path(summary_path: str, engine: Dict[str, Any], sample: Optional[int] = None) -> Optional[str]:
    """summary 同目录下含 PAE 的 full_data JSON（ipSAE 的原料）；引擎没输出时返回 None。

    缺省由 summary 文件名推得（`summary_confidence` → `full_data`），覆盖 Mol-1 / OpenDDE 的
    `<job>_full_data_sample_<n>.json` 与 AF3 的 `<...>_full_data_<n>.json`；引擎配置
    `results.full_data_glob` 可覆盖（相对 summary 所在目录，支持 `{sample}` 占位——如实验室 AF3 布局的
    `<name>_confidences.json`）。
    **不猜**: 带样本编号的记录只认自己的 full_data——本样本缺了就返回 None，绝不拿同目录别的样本的 PAE 顶替；
    文件名不带编号的目录（如 AF3 的单样本目录）才允许兜底 glob，且只在**唯一命中**时采用。
    """
    d = os.path.dirname(summary_path)
    base = os.path.basename(summary_path)
    res = engine.get("results") or {}
    pats: List[str] = []
    g = res.get("full_data_glob")
    if g:
        pats.append(g.replace("{sample}", str(sample)) if sample is not None else g)
    derived = base.replace("summary_confidence", "full_data")
    if derived != base and derived not in pats:
        pats.append(derived)
    # 兜底 glob 只用于文件名不带样本编号的目录（如 AF3 的单样本目录）
    pats += ["*full_data*.json", "confidences.json"] if sample is None else []
    for p in pats:
        hits = sorted(f for f in glob.glob(os.path.join(d, p))
                      if os.path.isfile(f) and "summary_confidence" not in os.path.basename(f))
        if len(hits) == 1:
            return hits[0]
        if hits:
            return None  # 多个候选（典型的：多样本目录里没按样本编号精确匹配）→ 不猜
    return None


def scan_records(root: str, engine: Dict[str, Any], allowed_seeds: Optional[Iterable[int]] = None,
                 summary_glob: Optional[str] = None, sample: Optional[int] = None,
                 exclude_globs: Optional[Iterable[str]] = None) -> List[Dict[str, Any]]:
    """扁平记录列表：每个 (job, seed, sample) 一条。

    sample=None 收全部样本（几何门用）；sample=0 只收 sample 0（校准/打标用，与
    「seeds × sample 1」协议一致——多样本输出若不限定会互相覆盖）。

    root 也可以是**单个结果文件的显式路径**（评估清单里历史复用结果的 result_path）。
    结构文件按**完整样本编号**匹配：目录里存在带样本编号的结构（`_sample_N`）时，只认与本样本编号
    一致的 CIF；找不到就保留空值（几何评估进入 INCOMPLETE），**绝不回退到别的样本的结构**。
    目录本身是单样本（如 AF3 的 `seed-<s>_sample-<n>/`，CIF 文件名不带编号）时直接取。
    """
    import fnmatch
    res = engine.get("results") or {}
    rx = _regex_for(engine)
    sglob = summary_glob or res.get("summary_glob", "*summary_confidence*.json")
    st_glob = res.get("structure_glob", "*.cif")
    allowed = set(int(s) for s in allowed_seeds) if allowed_seeds is not None else None
    excl = list(exclude_globs or [])
    out: List[Dict[str, Any]] = []
    root_exp = os.path.expanduser(root)
    if os.path.isfile(root_exp):
        files = [root_exp]
    else:
        has_glob = any(ch in root for ch in "*?[")
        if has_glob:
            entries = glob.glob(root, recursive=True)
            direct = [f for f in sorted(entries) if os.path.isfile(f)]
            # 目录级 glob（如 <root>/<job>*）展开后是目录；其中混入的非结果文件（如运行脚本落在作业目录旁的汇总 CSV）
            # 不能让扫描静默为空 → 只要展开结果里有目录（或没有直接命中的文件），就按 **/summary_glob 展开；
            # 非结果文件随后被布局正则过滤掉
            if any(os.path.isdir(e) for e in entries) or not direct:
                nested = [f for f in sorted(glob.glob(os.path.join(root, "**", sglob), recursive=True))
                          if os.path.isfile(f)]
                files = sorted(set(direct) | set(nested))
            else:
                files = direct
        else:
            pattern = os.path.join(root, "**", sglob)
            files = [f for f in sorted(glob.glob(pattern, recursive=True)) if os.path.isfile(f)]
    for f in files:
        norm = f.replace(os.sep, "/")
        if excl and any(fnmatch.fnmatch(norm, p) for p in excl):
            continue
        m = rx.search(norm)
        if not m:
            continue
        seed = int(m.group("seed"))
        if allowed is not None and seed not in allowed:
            continue
        smp = int(m.group("sample")) if m.groupdict().get("sample") else None
        if sample is not None and smp is not None and smp != sample:
            continue
        name_mismatch = None
        if _standard_layout(res):
            # 标准布局：summary 文件名必须带**本作业名**前缀（v0.9.32 P1）。
            # 修复前只从目录取作业名、不看文件名——目录 J 里放一套 `J_rerun_*` 文件（重跑后缀 / 拷错位置 /
            # 合并目录）会被当成 J 的结果，一路登记进缓存并复用。这里**不认领**并记下两边的名字，由调用方
            # 报告（登记 / 打标 / 几何 / 校准一律跳过；历史「放错目录」流程因此保持连续）。
            dir_job = m.groupdict().get("job")
            mm = _SUMMARY_NAME.match(os.path.basename(f))
            file_job = mm.group("job") if mm else None
            if file_job != dir_job:
                name_mismatch = {"path": f, "dir_job": dir_job, "file_job": file_job}
        try:
            summary = json.load(open(f, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        d = os.path.dirname(f)
        structs = sorted(glob.glob(os.path.join(d, st_glob)))
        struct = None
        if structs:
            # 目录里若存在带样本编号的结构（_sample_N），必须按**末尾**完整样本编号匹配；找不到本样本的
            # 结构就保留空值，绝不把别的样本 / 别的作业的 CIF 分配给本样本。
            indexed = [(s, _sample_index(os.path.basename(s))) for s in structs]
            indexed = [(s, i) for s, i in indexed if i is not None]
            if smp is not None and indexed:
                hit = [s for s, i in indexed if i == smp]
                job_name = m.groupdict().get("job")
                if job_name:
                    # 带作业名的布局只认**精确**匹配 `<job>_sample_<n>.cif`（v0.9.32 P1）：
                    # startswith(job_name + "_") 会把 `J_rerun_sample_0.cif` 算作 `J` 的；
                    # 作业名从文件名末尾那一个 `_sample_<n>` 之前解析（候选名本身可含 `_sample_42`）
                    exact = []
                    for s in hit:
                        sm = _STRUCT_NAME.match(os.path.basename(s))
                        if sm and sm.group("job") == job_name and int(sm.group("sample")) == smp:
                            exact.append(s)
                    hit = exact
                struct = hit[0] if len(hit) == 1 else None
            elif indexed:
                struct = None  # summary 不带样本编号却面对多样本目录：无法确定对应哪个结构，不猜
            elif _standard_layout(res):
                # 标准布局（mol1 / opendde）下目录里没有任何带编号的结构：唯一合法的 CIF 是
                # `<job>_sample_<n>.cif`，没有它就是缺结构——即使目录里躺着一份无编号的 `other.cif`
                # （v0.9.33 P1：修复前走「单样本目录」回退、取排序首个，本地直读 / 历史目录会认领别家结构）。
                # AF3 单样本目录与显式自定义布局不受此规则约束，保持各自行为。
                struct = None
            else:
                struct = structs[0]  # 单样本目录（如 AF3 的 seed-<s>_sample-<n>/）
        out.append({"job": m.group("job"), "seed": seed, "sample": smp, "summary_path": f,
                    "structure": struct, "full_data": full_data_path(f, engine, smp), "summary": summary,
                    "name_mismatch": name_mismatch,
                    **extract_metrics(summary, res.get("metric_keys"))})
    return out


def scan(root: str, engine: Dict[str, Any], allowed_seeds: Optional[Iterable[int]] = None,
         summary_glob: Optional[str] = None, sample: Optional[int] = 0,
         exclude_globs: Optional[Iterable[str]] = None) -> Dict[str, Dict[int, Dict[str, Any]]]:
    """返回 {job: {seed: 记录}}（默认只取 sample 0，与 seeds×sample 1 协议一致）。"""
    out: Dict[str, Dict[int, Dict[str, Any]]] = collections.defaultdict(dict)
    for rec in scan_records(root, engine, allowed_seeds=allowed_seeds, summary_glob=summary_glob,
                            sample=sample, exclude_globs=exclude_globs):
        if rec.get("name_mismatch"):
            continue  # 作业名错配（目录 ≠ 文件名）：不参与任何按作业名聚合的口径（背景 / 对照 / 池）
        out[rec["job"]][rec["seed"]] = rec
    return dict(out)


def read_input_sequence(path: str, chain_index: int = 0) -> Optional[str]:
    """从引擎输入 json 取某条链的序列（用于按序列去重/核验身份）。"""
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    d0 = d[0] if isinstance(d, list) else d
    seqs = d0.get("sequences") or []
    if chain_index >= len(seqs):
        return None
    node = seqs[chain_index]
    for key in ("proteinChain", "protein"):
        if key in node:
            return node[key].get("sequence")
    return None


def job_sequences(inputs_glob: str, chain_index: int = 0) -> Dict[str, str]:
    """{job 名: 序列}。兼容「一文件一 job」与「一文件多 job（顶层 list 多条）」两种输入形态。"""
    out: Dict[str, str] = {}
    for f in glob.glob(inputs_glob):
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        entries = d if isinstance(d, list) else [d]
        for d0 in entries:
            if not isinstance(d0, dict):
                continue
            name = d0.get("name") or os.path.splitext(os.path.basename(f))[0]
            seqs = d0.get("sequences") or []
            if chain_index >= len(seqs):
                continue
            node = seqs[chain_index]
            for key in ("proteinChain", "protein"):
                if key in node and node[key].get("sequence"):
                    out[name] = node[key]["sequence"]
                    break
    return out


def pair_value(rec: Dict[str, Any], a: int, b: int) -> Optional[float]:
    """chain_pair_iptm[a][b]（容忍 list/dict 两种形态）。"""
    cp = rec.get("chain_pair_iptm")
    if cp is None:
        return None
    try:
        if isinstance(cp, list):
            return float(cp[a][b])
        return float(cp[str(a)][str(b)])
    except Exception:  # noqa: BLE001
        return None


def median_of_seed_medians(per_seed_readings: Dict[int, List[float]]) -> Optional[float]:
    """seed 为统计单位的读数聚合：同 seed 多次读数先取中位，再对 seed 取中位。

    调度（晋级/近门判断）与打标**共用**本函数——否则同一输入「一个 seed 重复跑 3 次 0.90、
    另两个 seed 各 0.20」会在调度端按全部读数取中位得 0.90（误晋级），在打标端按 seed 得 0.20。
    重复运行次数由调用方另行记录（n_readings / n_cached），不参与统计。
    """
    import statistics
    per = [statistics.median(v) for v in per_seed_readings.values() if v]
    return statistics.median(per) if per else None


def summarize_seeds(vals: List[float]) -> Dict[str, Optional[float]]:
    import statistics
    if not vals:
        return {"n": 0, "median": None, "mean": None, "sd": None, "min": None, "max": None}
    return {"n": len(vals), "median": round(statistics.median(vals), 4),
            "mean": round(statistics.fmean(vals), 4),
            "sd": round(statistics.pstdev(vals), 4) if len(vals) > 1 else 0.0,
            "min": round(min(vals), 4), "max": round(max(vals), 4)}
