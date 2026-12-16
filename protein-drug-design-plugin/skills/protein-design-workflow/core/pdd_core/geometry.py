"""geometry — 几何硬门（接触 / 埋藏面积 / 表位一致性 / 漂移 / 穿插 / 叠合 RMSD）。

为什么需要: 多链 pair 分数只是**必要条件**——门控过的姿态仍可能是取向错误或链间碰撞；
几何量才是**充分条件**。因此任何 pair/ipTM 判读必须伴随几何核验（具体数值与实证见各场景 README）。

判定状态（三态，不静默放行）:
  PASS         全部启用的判据都有读数且全部满足
  FAIL         任一启用判据有读数且不满足，或存在穿插
  INCOMPLETE   无 FAIL，但至少一条「已启用且对该角色适用」的判据缺读数（附 geometry_missing 原因）
  显式关闭（null）/ 仅报告 / 对当前角色不适用（如参照类判据不在 applies_to 内）的指标不参与判定。

实现约束: 一律用 Biopython 官方 API（MMCIFParser / Superimposer / ShrakeRupley），
不手写 Kabsch、不手写 SASA。判据全部来自 scenario.yaml 的 geometry 段，核心不写死数值。
"""
from __future__ import annotations

import copy
import os
import warnings
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from . import results as R
from .identity import file_key
from .scenario import Scenario

warnings.filterwarnings("ignore")

_CHUNK = 512


# ---------------- 结构解析 ----------------
def parse_structure(path: str, numbering: str = "auth"):
    from Bio.PDB import MMCIFParser, PDBParser
    if path.lower().endswith((".cif", ".mmcif")):
        parser = MMCIFParser(QUIET=True, auth_residues=(numbering != "label"))
    else:
        parser = PDBParser(QUIET=True)
    return parser.get_structure("x", path)[0]


def polymer_residues(chain) -> List[Any]:
    return [r for r in chain if r.id[0] == " "]


def heavy_atoms(residues: Iterable[Any]) -> np.ndarray:
    pts = [a.coord for r in residues for a in r if (a.element or "").upper() != "H"]
    return np.asarray(pts, dtype=float) if pts else np.zeros((0, 3))


def _min_dist(a: np.ndarray, b: np.ndarray) -> float:
    if not len(a) or not len(b):
        return float("nan")
    best = float("inf")
    for i in range(0, len(a), _CHUNK):
        blk = a[i:i + _CHUNK]
        d = np.sqrt(((blk[:, None, :] - b[None, :, :]) ** 2).sum(-1))
        best = min(best, float(d.min()))
    return best


def chain_min_dist(ch1, ch2) -> float:
    return _min_dist(heavy_atoms(polymer_residues(ch1)), heavy_atoms(polymer_residues(ch2)))


def contact_residues(ch1, ch2, cutoff: float) -> Tuple[set, set]:
    """返回 (ch1 上被接触的残基, ch2 上被接触的残基)，残基以 (chain_id, resseq) 表示。"""
    r2 = polymer_residues(ch2)
    c2 = heavy_atoms(r2)
    hit1, hit2 = set(), set()
    if not len(c2):
        return hit1, hit2
    for r1 in polymer_residues(ch1):
        a1 = heavy_atoms([r1])
        if not len(a1):
            continue
        d = _min_dist(a1, c2)
        if d <= cutoff:
            hit1.add((ch1.id, r1.id[1]))
            for r in r2:
                if _min_dist(a1, heavy_atoms([r])) <= cutoff:
                    hit2.add((ch2.id, r.id[1]))
    return hit1, hit2


def residue_numbers(chain, numbering: str, nmap: Dict[int, int]) -> set:
    """把链上残基号统一到配置声明的口径（auth / label / construct）。"""
    ids = {r.id[1] for r in polymer_residues(chain)}
    if numbering == "construct" and nmap:
        return {nmap.get(i, i) for i in ids}
    return ids


def buried_sasa(model, chain_ids: Sequence[str]) -> Optional[float]:
    """界面埋藏面积 = Σ 各链单独 SASA − 复合物 SASA（ShrakeRupley，官方实现）。"""
    try:
        from Bio.PDB.SASA import ShrakeRupley
        from Bio.PDB.Structure import Structure
        from Bio.PDB.Model import Model
    except Exception:  # noqa: BLE001
        return None
    sr = ShrakeRupley()
    m = copy.deepcopy(model)
    sr.compute(m, level="A")
    complex_sasa = sum(a.sasa for ch in m for r in ch for a in r)
    isolated = 0.0
    for cid in chain_ids:
        if cid not in [c.id for c in model]:
            continue
        s = Structure("iso")
        mm = Model(0)
        s.add(mm)
        mm.add(copy.deepcopy(model[cid]))
        sr.compute(s, level="A")
        isolated += sum(a.sasa for ch in s for r in ch for a in r)
    return round(isolated - complex_sasa, 2)


def ca_atoms(chain, numbers: Optional[set] = None) -> Dict[int, np.ndarray]:
    out: Dict[int, np.ndarray] = {}
    for r in polymer_residues(chain):
        if numbers is not None and r.id[1] not in numbers:
            continue
        if "CA" in r:
            out[r.id[1]] = r["CA"].coord
    return out


_AA3 = {"ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C", "GLN": "Q", "GLU": "E",
        "GLY": "G", "HIS": "H", "ILE": "I", "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F",
        "PRO": "P", "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V"}


def chain_seq(chain) -> List[Tuple[int, str]]:
    return [(r.id[1], _AA3.get(r.resname.strip(), "X")) for r in polymer_residues(chain)]


def align_pairs(mobile_chain, ref_chain) -> List[Tuple[int, int]]:
    """按**序列比对**配对残基（官方 PairwiseAligner）。

    为什么不能按残基号配对: 设计构建体与实验结构的编号体系常常不同（构建体 1..N vs 实验 auth
    编号，且嵌合构建体在不同区段偏移不同），按号配对会静默配到错误残基。
    """
    from Bio.Align import PairwiseAligner
    ms, rs = chain_seq(mobile_chain), chain_seq(ref_chain)
    if not ms or not rs:
        return []
    aligner = PairwiseAligner()
    aligner.mode = "global"
    aligner.match_score = 1.0
    aligner.mismatch_score = 0.0
    aligner.open_gap_score = -1.0
    aligner.extend_gap_score = -0.5
    aln = aligner.align("".join(a for _, a in ms), "".join(a for _, a in rs))[0]
    pairs: List[Tuple[int, int]] = []
    for (s1, e1), (s2, e2) in zip(*aln.aligned):
        for i, j in zip(range(s1, e1), range(s2, e2)):
            pairs.append((ms[i][0], rs[j][0]))
    return pairs


def superpose_on_target(mobile_model, mobile_target: str, ref_model, ref_target: str) -> Optional[float]:
    """用官方 Superimposer 按靶点链 CA 叠合（序列比对配对）；返回叠合 RMSD（Å）。"""
    from Bio.PDB import Superimposer
    mt = ca_atoms(mobile_model[mobile_target])
    rt = ca_atoms(ref_model[ref_target])
    pairs = [(m, r) for m, r in align_pairs(mobile_model[mobile_target], ref_model[ref_target])
             if m in mt and r in rt]
    if len(pairs) < 10:
        return None
    sup = Superimposer()
    sup.set_atoms([ref_model[ref_target][(" ", r, " ")]["CA"] for _, r in pairs],
                  [mobile_model[mobile_target][(" ", m, " ")]["CA"] for m, _ in pairs])
    sup.apply(mobile_model.get_atoms())
    return round(float(sup.rms), 3)


def binder_rmsd(mobile_model, mobile_binder: str, ref_model, ref_binder: str) -> Optional[float]:
    """叠合靶点后，binder CA RMSD（序列比对配对；仅对同序列 binder 有意义）。"""
    mb = ca_atoms(mobile_model[mobile_binder])
    rb = ca_atoms(ref_model[ref_binder])
    pairs = [(m, r) for m, r in align_pairs(mobile_model[mobile_binder], ref_model[ref_binder])
             if m in mb and r in rb]
    if len(pairs) < 10:
        return None
    d = np.asarray([mb[m] - rb[r] for m, r in pairs])
    return round(float(np.sqrt((d ** 2).sum(-1).mean())), 3)


def centroid(coords: np.ndarray) -> Optional[np.ndarray]:
    return coords.mean(0) if len(coords) else None


def cys_pairs(chain, bond_cutoff: float = 2.5, ambiguous_cutoff: float = 4.0) -> Dict[str, Any]:
    """binder 二硫键配对核查（SG–SG 距离；成键 ≤ bond，可疑 (bond, ambiguous]，其余记游离）。

    口径与项目既有 cys_pair_check.py 一致：逐对 SG 距离贪心配对。残基号是**结构自身**的编号，
    不依赖任何外部编号方案。
    """
    sgs = [(r.id[1], r["SG"].coord) for r in polymer_residues(chain)
           if r.resname.strip() == "CYS" and "SG" in r]
    dists = []
    for i, (na, ca) in enumerate(sgs):
        for nb, cb in sgs[i + 1:]:
            dists.append((float(np.linalg.norm(ca - cb)), na, nb))
    dists.sort()
    used: set = set()
    bonded: List[Tuple[int, int, float]] = []
    for d, na, nb in dists:
        if na in used or nb in used or d > bond_cutoff:
            continue
        bonded.append((na, nb, round(d, 2)))
        used |= {na, nb}
    free, ambiguous = [], []
    for n, _ in sgs:
        if n in used:
            continue
        others = [d for d, na, nb in dists if (na == n or nb == n)]
        if others and min(others) <= ambiguous_cutoff:
            ambiguous.append(n)
        else:
            free.append(n)
    return {"n_cys": len(sgs), "n_bond": len(bonded),
            "bonded": ";".join(f"{a}-{b}({d})" for a, b, d in bonded) or "-",
            "free": " ".join(map(str, free)) or "-",
            "ambiguous": " ".join(map(str, ambiguous)) or "-",
            "n_free": len(free), "n_ambiguous": len(ambiguous)}


# ---------------- 单结构评估 ----------------
def evaluate_structure(scn: Scenario, path: str, *, assembly: str = "binary",
                       summary: Optional[Dict[str, Any]] = None,
                       ref_model=None, ref_contacts: Optional[set] = None,
                       custom_metrics: Optional[Dict[str, Any]] = None,
                       role: str = "candidate", full_data: Optional[str] = None) -> Dict[str, Any]:
    """评估一个结构。full_data 是该样本的 PAE JSON（引擎输出了才有）；给了且启用 ipSAE 时计算接口置信度。"""
    geo = scn.get("geometry") or {}
    crit = geo.get("criteria") or {}
    cutoff = float(geo.get("contact_cutoff", 5.0))
    asm = scn.assembly(assembly)
    binder_id = next(c["id"] for c in asm["chains"] if c["role"] == "binder")
    target_id = next(c["id"] for c in asm["chains"] if c["role"] == "target")
    numbering = scn.get("target", "pocket", "numbering", default="auth")
    nmap = scn.numbering_map() if numbering == "construct" else {}

    row: Dict[str, Any] = {"structure": path, "role": role}
    model = parse_structure(path, numbering=numbering)
    present = [c.id for c in model]
    row["chains"] = ",".join(present)
    for cid in (binder_id, target_id):
        if cid not in present:
            row["err"] = f"缺链 {cid}（结构含 {present}）"
            return row
    binder, target = model[binder_id], model[target_id]

    # 链间最小重原子距 + 穿插
    pair_mins: Dict[str, float] = {}
    ids = [c.id for c in model]
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            pair_mins[f"min_{a}{b}"] = round(chain_min_dist(model[a], model[b]), 2)
    row.update(pair_mins)
    inter_cut = crit.get("interpenetration_cutoff", 2.2)
    finite = [v for v in pair_mins.values() if v == v]
    row["min_interchain"] = round(min(finite), 2) if finite else None
    row["interpenetration"] = (int(min(finite) < float(inter_cut))
                               if (finite and inter_cut is not None) else None)

    # 接触
    hit_b, hit_t = contact_residues(binder, target, cutoff)
    row["n_contacts_binder"] = len(hit_b)
    row["n_contacts_target"] = len(hit_t)

    # 口袋
    pocket = scn.get("target", "pocket", "residues") or []
    if pocket:
        pnums = set(pocket)
        if numbering == "construct" and nmap:
            pnums = {nmap.get(i, i) for i in pocket}
        pres = [r for r in polymer_residues(target) if r.id[1] in pnums]
        pc = heavy_atoms(pres)
        bc = heavy_atoms(polymer_residues(binder))
        row["pocket_min_dist"] = round(_min_dist(bc, pc), 2) if len(pc) else None
        cb, cp = centroid(bc), centroid(pc)
        row["pocket_centroid_dist"] = round(float(np.linalg.norm(cb - cp)), 2) if (cb is not None and cp is not None) else None

    # 表位一致性
    epi = scn.get("target", "epitope") or {}
    core = set(epi.get("core") or [])
    ext = set(epi.get("extended") or [])
    if core or ext:
        enum = scn.get("target", "epitope", "numbering", default=numbering)
        emap = scn.numbering_map() if enum == "construct" else {}
        tnums = residue_numbers(target, enum, emap)
        pred = {n for (_, n) in hit_t}
        if emap:
            pred = {emap.get(n, n) for n in pred}
        pred &= tnums or pred
        ref_set = core | ext
        inter = len(pred & ref_set)
        union = len(pred | ref_set)
        row["epitope_jaccard"] = round(inter / union, 3) if union else None
        row["epitope_core_coverage"] = round(len(pred & core) / len(core), 3) if core else None

    # 埋藏面积
    if crit.get("min_buried_sasa") is not None:
        row["buried_sasa"] = buried_sasa(model, [binder_id, target_id])

    # 骨架二硫键 QC
    qc = scn.get("scaffold", "qc") or {}
    if qc.get("cys_pair_check"):
        row.update(cys_pairs(binder, float(qc.get("cys_bond_cutoff", 2.5)),
                             float(qc.get("cys_ambiguous_cutoff", 4.0))))

    # 参照叠合
    if ref_model is not None:
        ref_cfg = geo.get("reference") or {}
        rt, rb = ref_cfg.get("target_chain"), ref_cfg.get("binder_chain")
        applies = ref_cfg.get("applies_to", ["control", "candidate"])
        ref_ids = [c.id for c in ref_model]
        if rt and rt in ref_ids:
            row["target_superpose_rmsd"] = superpose_on_target(model, target_id, ref_model, rt)
        if rb and rb in ref_ids and role in applies:
            row["binder_rmsd_vs_ref"] = binder_rmsd(model, binder_id, ref_model, rb)
        # 实验接触复现（表位一致性的参照版）：预测的靶点接触残基 vs 参照结构的接触残基
        if rt and rt in ref_ids and ref_contacts is not None:
            p2r = dict(align_pairs(target, ref_model[rt]))
            pred_ref = {p2r[n] for (_, n) in hit_t if n in p2r}
            inter = len(pred_ref & ref_contacts)
            row["ref_contacts_target"] = len(ref_contacts)
            row["contact_reproduced"] = inter
            row["contact_recall"] = round(inter / len(ref_contacts), 3) if ref_contacts else None
            union = len(pred_ref | ref_contacts)
            row["contact_jaccard"] = round(inter / union, 3) if union else None

    # pair 分数（必要条件）
    if summary is not None:
        cp = summary.get("chain_pair_iptm")
        bi, ti = ids.index(binder_id), ids.index(target_id)
        row["pair_binder_target"] = R.pair_value({"chain_pair_iptm": cp}, bi, ti) if cp else None
        row["iptm"] = summary.get("iptm")

    # 接口置信度 ipSAE（官方 ipsae.py，需要引擎输出 full_data PAE）：判门（criteria.min_ipsae）或只报告（ipsae.report）
    ipsae_cfg = geo.get("ipsae") or {}
    if crit.get("min_ipsae") is not None or ipsae_cfg.get("report"):
        _add_ipsae(row, path, full_data, binder_id, target_id, str(ipsae_cfg.get("variant") or "max"))

    # 场景特定指标
    if custom_metrics:
        ctx = {"scenario": scn, "model": model, "binder": binder, "target": target,
               "binder_id": binder_id, "target_id": target_id, "row": row,
               "contact_cutoff": cutoff, "numbering": numbering, "numbering_map": nmap}
        for name, fn in custom_metrics.items():
            try:
                row[name] = fn(ctx)
            except Exception as e:  # noqa: BLE001
                row[f"{name}_err"] = str(e)[:120]

    row.update(_verdict(scn, row, crit, role))
    return row


def _finite(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and val == val \
        and val not in (float("inf"), float("-inf"))


def _add_ipsae(row: Dict[str, Any], path: str, full_data: Optional[str], binder_id: str, target_id: str,
               variant: str) -> None:
    """ipSAE 读数写入行；缺 full_data / 官方脚本失败 → 不编数，记 ipsae_missing（判门时进入 INCOMPLETE）。"""
    from . import ipsae
    if not full_data:
        row["ipsae_missing"] = "no_full_data(引擎未输出 PAE)"
        return
    try:
        vals = ipsae.compute(full_data, path, binder_id, target_id)
    except Exception as e:  # noqa: BLE001
        row["ipsae_missing"] = f"ipsae_error({str(e)[:100]})"
        return
    row.update(vals)
    row["ipsae"] = ipsae.select(vals, variant)
    if row["ipsae"] is None:
        row["ipsae_missing"] = f"ipsae_missing(官方主表无 {variant} 读数)"


def _verdict(scn: Scenario, row: Dict[str, Any], crit: Dict[str, Any], role: str = "candidate") -> Dict[str, Any]:
    """三态判定：FAIL 优先；无 FAIL 但缺必需读数 → INCOMPLETE；否则 PASS。"""
    fails: List[str] = []
    missing: List[str] = []
    if row.get("interpenetration"):
        fails.append("interpenetration")
    ref_applies = role in ((scn.get("geometry", "reference") or {}).get("applies_to")
                           or ["control", "candidate"])
    # (判据键, 行内读数键, 运算, 是否对该角色适用, 缺读数时的原因)
    checks = [
        ("min_contacts", "n_contacts_binder", ">=", True, "链缺失或未解析"),
        ("min_buried_sasa", "buried_sasa", ">=", True, "SASA 不可用（Biopython ShrakeRupley）"),
        ("epitope_jaccard_min", "epitope_jaccard", ">=", True, "表位集未定义或链缺失"),
        ("epitope_core_coverage_min", "epitope_core_coverage", ">=", True, "表位集未定义或链缺失"),
        ("max_pocket_min_dist", "pocket_min_dist", "<=", True, "口袋残基未定义或链缺失"),
        ("max_binder_rmsd_vs_ref", "binder_rmsd_vs_ref", "<=", ref_applies, "参照结构未给或配对残基不足"),
        ("min_contact_recall", "contact_recall", ">=", ref_applies, "参照结构/参照接触未给"),
        ("min_ipsae", "ipsae", ">=", True, "full_data 缺失（引擎未输出 PAE）或官方 ipsae.py 计算失败"),
    ]
    for key, rkey, op, applies, why in checks:
        thr = crit.get(key)
        if thr is None or not applies:
            continue
        val = row.get(rkey)
        if val is None or not _finite(val):
            why_here = (row.get("ipsae_missing") or why) if key == "min_ipsae" else why
            missing.append(f"{key}({why_here})")
            continue
        ok = (val >= thr) if op == ">=" else (val <= thr)
        if not ok:
            fails.append(f"{key}({val} vs {op}{thr})")
    inter_cut = crit.get("interpenetration_cutoff")
    if inter_cut is not None and row.get("interpenetration") is None:
        missing.append("interpenetration_cutoff(链间距离不可计算)")
    pair_gate = scn.get("gates", "s3", "pair_gate")
    pair = row.get("pair_binder_target")
    if pair_gate is not None:
        if pair is None or not _finite(pair):
            missing.append("pair_gate(结果缺 chain_pair_iptm 读数)")
        elif pair < pair_gate:
            fails.append(f"pair_gate({pair} < {pair_gate})")
    # 骨架二硫键 QC
    qc = scn.get("scaffold", "qc") or {}
    if qc.get("cys_pair_check"):
        if "n_cys" not in row:
            missing.append("cys_pair_check(binder 链缺失)")
        else:
            exp = qc.get("expected_cys_count")
            if exp is not None and row["n_cys"] != int(exp):
                fails.append(f"cys_count({row['n_cys']} vs {exp})")
            need = qc.get("cys_pairs_required")
            if need is not None and row["n_bond"] < int(need):
                fails.append(f"cys_pairs({row['n_bond']} < {need})")
            if qc.get("free_cys_allowed") is False and row["n_free"] > 0:
                fails.append(f"free_cys({row['free']})")
    status = "FAIL" if fails else ("INCOMPLETE" if missing else "PASS")
    return {"geometry_pass": int(status == "PASS"), "geometry_status": status,
            "geometry_fails": ";".join(fails), "geometry_missing": ";".join(missing)}


# ---------------- 批量 ----------------
def collect_records(scn: Scenario, root: str, *, engine_key: str = "primary",
                    allowed_seeds: Optional[Iterable[int]] = None,
                    sample: Optional[int] = None,
                    requests: Optional[List[str]] = None,
                    protocol: Optional[str] = None) -> List[Dict[str, Any]]:
    """从引擎输出目录收集 (候选, 输入指纹, job, seed, sample, 结构, summary) 记录。sample=None 收全部样本。

    给 requests（schedule 的 requests.jsonl）时按作业名映射回候选与输入指纹：首轮与补跑的不同作业名
    归并到同一候选同一输入版本；不在清单内的作业名跳过（含改过输入前的旧作业）。
    **结果归属按引擎 / 协议 / 作业名 / seed 四重核对**：给了 protocol 只认该协议的清单作业（同 seed 的
    其他协议记录不混入）；结果目录里的 seed 必须等于清单中该作业的 seed，放错目录的结果不认领该作业。
    **清单即预期集合**：已排期但连 summary 都没有（或结果放错目录未被认领）的作业合成一条
    `missing_result=True` 的记录（structure/summary 为 None），评估时进入 INCOMPLETE，不会从报告中消失。
    **历史复用结果自动纳入，且只认已登记的文件**：评估清单（schedule 的 evaluation.jsonl）里 reused 作业带
    result_path，这些文件直接并入读取——历史结果不在本轮 --root 范围内也不漏算（内容与登记时不一致则报错）；
    扫描范围里同名同 seed 的**未登记**文件不认领、不顶替，该 seed 仍按缺结果合成记录。
    **结构按完整样本编号匹配**：多样本目录里找不到本样本的 CIF 时 structure 为空（→ INCOMPLETE），
    不会拿别的样本的结构来顶替；有 summary 但缺结构的记录同样保留，不静默丢弃。
    **显式传入空清单 ≠ 省略 --requests**：空清单返回 []，不退回按作业名扫描。
    """
    engine = scn.engine(engine_key)
    use_manifest = bool(requests)
    job_map = {}
    if use_manifest:
        from .labeling import (load_request_map, reused_result_inputs,
                               reused_assets, check_reused_assets,
                               reuse_path_index, claim_scan_record, superseded_paths)
        job_map = load_request_map(requests, scn=scn)
        # 被体检隔离的旧结果（v0.9.34 P1）：与 label 共用同一归属判断，一律不认领
        superseded = superseded_paths(job_map)
        # 真子集判定（与 labeling.label 共用同一套规则，v0.9.24 P2 补齐）：显式选了 seed
        # （--seeds / 协议 seeds 之外的收窄）不是唯一收紧条件——**清单含缺 seed 字段的旧式行**时
        # 同样收紧（显式选 seed 但清单无 seed 字段：旧行无法确认归属 → 不核验、不纳入，其文件
        # 由 claim_scan_record 按 unseeded 跳过；此前只有 seed 全集比较，全旧清单 + --seeds 时
        # all_seeds 为空 → 不收紧 → 子集外的旧文件被全量核验，损坏即中断）
        subset_seeds = None
        if allowed_seeds is not None:
            keys_here = [(p_m, s) for (e, p_m, _j, s) in job_map
                         if e == engine_key and (protocol is None or p_m == protocol)]
            all_seeds = {int(s) for _, s in keys_here if s is not None}
            has_unseeded_rows = any(s is None for _, s in keys_here)
            if (all_seeds and {int(s) for s in allowed_seeds} != all_seeds) or has_unseeded_rows:
                subset_seeds = allowed_seeds
        extra_inputs = reused_result_inputs(requests, engine_key=engine_key, protocol=protocol,
                                            seeds=subset_seeds)
        asset_map = reused_assets(requests, engine_key=engine_key, protocol=protocol,
                                  seeds=subset_seeds)
        # 复用文件按「已登记路径」建索引；认领走 claim_scan_record（与 label 共用同一套归属逻辑，v0.9.19）
        reuse_by_path: dict = reuse_path_index(job_map)
    else:
        extra_inputs = []
    recs: List[Dict[str, Any]] = []
    # covered 按 (job, seed) 记：一个作业名下可能有多个 seed（历史多 seed 作业），一个 seed 有结果
    # 不代表其余 seed 也有——缺的那个仍要合成缺结果记录
    covered: set = set()
    # 已确认（被认领读取）的复用文件物理身份（v0.9.25 P2-a）：同一路径被其他登记行（如新版带 seed 行）
    # 重复登记时，不再为重复行合成缺失记录
    covered_paths: set = set()
    seen_paths: set = set()
    # --root 扫描范围与清单里的历史结果文件可能重叠：同一物理文件（设备号 + inode，别名路径归并，
    # v0.9.39 P1-§2）只收一次
    for src in [root] + extra_inputs:
        for rec in R.scan_records(src, engine, allowed_seeds=allowed_seeds, sample=sample):
            if rec.get("name_mismatch"):
                continue  # 作业名错配（目录 ≠ 文件名）：不参与几何评估（v0.9.32 P1）
            sp = os.path.abspath(os.path.expanduser(rec["summary_path"]))
            spk = file_key(sp)
            if spk in seen_paths:
                continue
            seen_paths.add(spk)
            if use_manifest:
                meta, claimed_via_path, skip = claim_scan_record(
                    sp, job=rec["job"], seed=int(rec["seed"]), job_map=job_map,
                    reuse_by_path=reuse_by_path, engine_key=engine_key, protocol=protocol,
                    seeds=subset_seeds, superseded=superseded)
                if skip is not None or meta is None:
                    # 外来登记（其他引擎 / 协议）、seed 不在所选子集、或旧式缺 seed 行在子集模式下
                    # 无法确认归属 → 不认领、不顶替；不在清单内的按缺结果合成记录
                    continue
                if meta["reused"]:
                    if not claimed_via_path:
                        # 经作业名 / seed 回退命中：核对本行的登记路径——命中别的批次时文件不认领、
                        # 不顶替，该 seed 留待合成缺结果记录
                        rp = file_key(meta["result_path"]) if isinstance(meta.get("result_path"), str) \
                            and meta["result_path"] else None
                        if rp != spk:
                            continue
                    check_reused_assets(rec, asset_map)
                    if spk not in asset_map:
                        # 该文件登记时没有 ipSAE 原料（旧格式缓存 / 只带 summary 的复跑批次）：
                        # 未经核验的 PAE 不参与 min_ipsae / report（ipTM 复用不受影响）
                        fd = None
                    else:
                        fd = rec.get("full_data")
                else:
                    fd = rec.get("full_data")
                # covered 按「引擎 × 协议 × 作业 × seed」四元组记（v0.9.20 P1）：合并多协议清单时，
                # s05 的结果不得盖掉 s1 清单行的缺失标记——否则 s1 缺的 seed 会被合成记录遗漏，
                # 缺结果的候选被判成「全部到齐」的 PASS
                covered.add((meta["engine_key"], meta["protocol"], rec["job"], int(rec["seed"])))
                covered_paths.add(spk)
                recs.append({"candidate": meta["id"], "base_fingerprint": meta["base_fingerprint"],
                             "protocol": meta["protocol"], "engine_key": meta["engine_key"],
                             "job": rec["job"], "seed": rec["seed"], "sample": rec.get("sample"),
                             "structure": rec.get("structure"), "full_data": fd,
                             "summary": rec.get("summary"),
                             "missing_result": False})
            else:
                recs.append({"candidate": rec["job"], "base_fingerprint": None, "protocol": None,
                             "engine_key": engine_key, "job": rec["job"], "seed": rec["seed"],
                             "sample": rec.get("sample"), "structure": rec.get("structure"),
                             "full_data": rec.get("full_data"),
                             "summary": rec.get("summary"), "missing_result": False})
    if use_manifest:
        allowed = set(int(s) for s in allowed_seeds) if allowed_seeds is not None else None
        for (ekey_m, proto_m, job, seed), meta in sorted(job_map.items(), key=lambda kv: tuple(str(x) for x in kv[0])):
            if meta["engine_key"] != engine_key:
                continue
            if protocol is not None and meta["protocol"] != protocol:
                continue
            ck = (meta["engine_key"], meta["protocol"], job, seed)
            if ck in covered or (seed is None and any(
                    c[:3] == (meta["engine_key"], meta["protocol"], job) for c in covered)):
                continue  # 该引擎 × 协议的四元组已有结果；旧式无 seed 行：该作业名下任一 seed 有结果即已覆盖
            if allowed is not None and seed is not None and int(seed) not in allowed:
                continue
            if meta["reused"] and meta.get("result_path"):
                # 该行登记的文件已由其他登记行确认（同路径被带 seed 新版行认领读取）→ 属重复登记，
                # 不再生成缺失记录（v0.9.25 P2-a：修复前同一路径的新旧清单并存时误报缺 3 份）
                rp = file_key(meta["result_path"]) if isinstance(meta.get("result_path"), str) \
                    and meta["result_path"] else None
                if rp is not None and rp in covered_paths:
                    continue
            if subset_seeds is not None and seed is None:
                # seed 子集口径（v0.9.25）：缺 seed 的旧式行无法确认属于所选子集 → 不生成缺失记录，
                # 不把「本轮未选择」的文件算成缺失（与 label 的认领过滤同口径）
                continue
            recs.append({"candidate": meta["id"], "base_fingerprint": meta["base_fingerprint"],
                         "protocol": meta["protocol"], "engine_key": meta["engine_key"],
                         "job": job, "seed": seed, "sample": None,
                         "structure": None, "summary": None, "missing_result": True})
    return recs


def evaluate_batch(scn: Scenario, records: List[Dict[str, Any]], *, assembly: str = "binary",
                   custom_metrics: Optional[Dict[str, Any]] = None,
                   role: Optional[str] = None) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    import statistics
    geo = scn.get("geometry") or {}
    ref_cfg = geo.get("reference") or {}
    ref_model = None
    ref_contacts = None
    if ref_cfg.get("structure"):
        ref_model = parse_structure(scn.abspath(ref_cfg["structure"]),
                                    numbering=scn.get("target", "pocket", "numbering", default="auth"))
        rb, rt = ref_cfg.get("binder_chain"), ref_cfg.get("target_chain")
        ref_ids = [c.id for c in ref_model]
        if rb and rt and rb in ref_ids and rt in ref_ids:
            _, ref_hit_t = contact_residues(ref_model[rb], ref_model[rt],
                                            float(geo.get("contact_cutoff", 5.0)))
            ref_contacts = {n for (_, n) in ref_hit_t}
    control_names = {c["name"] for c in scn.get("calibration", "controls") or []}
    rows: List[Dict[str, Any]] = []
    for rec in records:
        r_role = role or ("control" if rec["candidate"] in control_names else "candidate")
        if rec.get("missing_result"):
            # 已排期但连 summary 都没有：不消失、不猜测 → INCOMPLETE，候选级按 PENDING 处理
            row = {"structure": None, "err": "已排期但无结果文件", "role": r_role,
                   "geometry_status": "INCOMPLETE", "geometry_pass": 0,
                   "geometry_fails": "", "geometry_missing": "no_result_file", "missing_result": 1}
        elif not rec.get("structure"):
            # 有 summary 但缺本样本的结构（多样本目录里没有同编号的 CIF）：保留空值 → INCOMPLETE，
            # 不拿别的样本的结构顶替（样本计入通过率分母）
            row = {"structure": None, "err": "有 summary 但缺本样本的结构文件", "role": r_role,
                   "geometry_status": "INCOMPLETE", "geometry_pass": 0,
                   "geometry_fails": "", "geometry_missing": "no_structure_file", "missing_result": 0}
        else:
            try:
                row = evaluate_structure(scn, rec["structure"], assembly=assembly,
                                         summary=rec.get("summary"), ref_model=ref_model,
                                         ref_contacts=ref_contacts,
                                         custom_metrics=custom_metrics, role=r_role,
                                         full_data=rec.get("full_data"))
            except Exception as e:  # noqa: BLE001
                row = {"structure": rec.get("structure"), "err": str(e)[:160], "role": r_role,
                       "geometry_status": "INCOMPLETE", "geometry_pass": 0,
                       "geometry_fails": "", "geometry_missing": f"structure_error({str(e)[:60]})"}
        row = {"candidate": rec["candidate"], "base_fingerprint": rec.get("base_fingerprint"),
               "protocol": rec.get("protocol"), "engine_key": rec.get("engine_key"),
               "job": rec.get("job"), "seed": rec["seed"], "sample": rec.get("sample"), **row}
        rows.append(row)
    # 候选级聚合：按「候选 × 输入指纹」归并（同一候选改过输入 = 不同版本，分别输出）
    agg_stat = (geo.get("aggregation") or {}).get("stat", "median")
    min_pass_frac = float((geo.get("aggregation") or {}).get("min_pass_frac", 0.5))
    fn = {"median": statistics.median, "mean": statistics.fmean, "max": max}[agg_stat]
    by_cand: Dict[Tuple[str, Optional[str]], List[Dict[str, Any]]] = {}
    for r in rows:
        by_cand.setdefault((r["candidate"], r.get("base_fingerprint")), []).append(r)
    summary_rows: List[Dict[str, Any]] = []
    for (cand, base_fp), rs in sorted(by_cand.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")):
        ok = [r for r in rs if "err" not in r]
        n_missing_jobs = sum(1 for r in rs if r.get("missing_result"))
        expected_seeds = len({r["seed"] for r in rs if r.get("seed") is not None})
        missing_seed_list = sorted({r["seed"] for r in rs if r.get("missing_result") and r.get("seed") is not None})
        srow: Dict[str, Any] = {"candidate": cand, "base_fingerprint": base_fp,
                                "protocol": rs[0].get("protocol") if rs else None,
                                "engine_key": rs[0].get("engine_key") if rs else None,
                                "n": len(ok), "n_err": len(rs) - len(ok),
                                "n_seeds": len({r["seed"] for r in ok}),
                                "n_expected_seeds": expected_seeds or None,
                                "n_missing_results": n_missing_jobs,
                                "missing_seeds": ",".join(map(str, missing_seed_list)) or "-",
                                "jobs": ";".join(sorted({r.get("job", "") for r in rs if r.get("job")})),
                                "role": ok[0].get("role") if ok else (rs[0].get("role") if rs else None)}
        if ok:
            for key in ("pair_binder_target", "iptm", "ipsae", "ipsae_asym", "ipsae_max", "ipsae_min",
                        "ipsae_d0chn_max",
                        "n_contacts_binder", "n_contacts_target",
                        "buried_sasa", "epitope_jaccard", "epitope_core_coverage", "pocket_min_dist",
                        "pocket_centroid_dist", "binder_rmsd_vs_ref", "target_superpose_rmsd",
                        "ref_contacts_target", "contact_reproduced", "contact_recall", "contact_jaccard",
                        "min_interchain", "n_cys", "n_bond", "n_free", "n_ambiguous"):
                vals = [r[key] for r in ok if _finite(r.get(key))]
                if vals:
                    srow[key] = round(float(fn(vals)), 3)
            srow["interpenetration_n"] = sum(int(r.get("interpenetration") or 0) for r in ok)
            miss_ipsae = sorted({r["ipsae_missing"] for r in ok if r.get("ipsae_missing")})
            if miss_ipsae:
                srow["ipsae_missing"] = ";".join(miss_ipsae)
            # 通过率以**全部样本**为分母：解析失败/缺结构的样本不能被排除在外把候选抬成 PASS
            n_total = len(rs)
            n_pass = sum(int(r.get("geometry_status") == "PASS") for r in ok)
            n_fail = sum(int(r.get("geometry_status") == "FAIL") for r in ok)
            n_inc = sum(int(r.get("geometry_status") == "INCOMPLETE") for r in ok)
            n_err = len(rs) - len(ok)
            srow["geometry_pass_frac"] = round(n_pass / n_total, 3) if n_total else 0.0
            srow["n_incomplete"] = n_inc
            srow["n_fail"] = n_fail
            if srow["interpenetration_n"] > 0 or (n_fail > 0 and srow["geometry_pass_frac"] < min_pass_frac):
                status = "FAIL"  # 有判据不满足的实证，或穿插；通过率按全样本计不足
            elif n_missing_jobs > 0 and expected_seeds > 1:
                status = "PENDING"  # 排了多个 seed 但补跑没齐（缺结果文件）→ 待完成，不下结论
            elif n_inc > 0 or n_err > 0 or srow["geometry_pass_frac"] < min_pass_frac:
                status = "INCOMPLETE"  # 无失败实证，但有样本缺必需读数/解析失败 → 不能宣称通过
            else:
                status = "PASS"
            fails = [f for r in ok for f in (r.get("geometry_fails") or "").split(";") if f]
            srow["fails"] = ";".join(sorted(set(fails)))
            srow["missing"] = ";".join(sorted({f for r in ok for f in (r.get("geometry_missing") or "").split(";") if f}))
            if n_err:
                n_nostruct = sum(1 for r in rs if r.get("geometry_missing") == "no_structure_file")
                parts = [srow["missing"]]
                if n_nostruct:
                    parts.append(f"{n_nostruct} 个样本缺本样本的结构文件")
                if n_err - n_nostruct:
                    parts.append(f"{n_err - n_nostruct} 个样本解析失败")
                srow["missing"] = ";".join(filter(None, parts))
            srow["geometry_status"] = status
            srow["geometry_pass"] = int(status == "PASS")
        else:
            # 全部样本都不可评估：按原因分类列明（缺结果 / 缺结构 / 解析失败），不笼统写成「全部出错」
            n_nores = sum(1 for r in rs if r.get("missing_result"))
            n_nostruct = sum(1 for r in rs if r.get("geometry_missing") == "no_structure_file")
            n_parse = len(rs) - n_nores - n_nostruct
            parts = ["all_samples_errored"]
            if n_nores:
                parts.append(f"{n_nores} 个作业无结果文件")
            if n_nostruct:
                parts.append(f"{n_nostruct} 个样本缺本样本的结构文件")
            if n_parse:
                parts.append(f"{n_parse} 个样本解析失败")
            srow.update({"geometry_status": "INCOMPLETE", "geometry_pass": 0, "fails": "",
                         "missing": "；".join(parts), "geometry_pass_frac": 0.0,
                         "n_incomplete": 0, "n_fail": 0})
        summary_rows.append(srow)
    return rows, summary_rows


SUMMARY_FIELDS = ["candidate", "base_fingerprint", "protocol", "engine_key", "n_seeds", "n_expected_seeds",
                  "n", "n_err", "n_missing_results", "missing_seeds", "role", "jobs", "pair_binder_target",
                  "iptm", "ipsae", "ipsae_max", "ipsae_min", "ipsae_missing",
                  "n_contacts_binder", "n_contacts_target", "buried_sasa", "epitope_jaccard",
                  "epitope_core_coverage", "pocket_min_dist", "binder_rmsd_vs_ref", "contact_recall",
                  "min_interchain", "interpenetration_n", "geometry_pass_frac", "n_incomplete", "n_fail",
                  "geometry_status", "geometry_pass", "fails", "missing"]
SAMPLE_FIELDS = ["candidate", "base_fingerprint", "protocol", "engine_key", "job", "seed", "sample", "structure",
                 "role", "pair_binder_target", "iptm", "ipsae", "ipsae_asym", "ipsae_max", "ipsae_min",
                 "ipsae_reverse", "ipsae_d0chn_max",
                 "ipsae_missing", "n_contacts_binder", "n_contacts_target", "buried_sasa",
                 "epitope_jaccard", "pocket_min_dist", "pocket_centroid_dist", "binder_rmsd_vs_ref",
                 "target_superpose_rmsd", "contact_reproduced", "contact_recall", "contact_jaccard",
                 "min_interchain", "interpenetration", "n_cys", "n_bond", "n_free",
                 "geometry_status", "geometry_pass", "geometry_fails", "geometry_missing", "missing_result", "err"]


def write_csv(rows: List[Dict[str, Any]], path: str, fieldnames: Optional[List[str]] = None) -> None:
    """rows 为空时仍写出表头（或空文件）覆盖旧产物——空跑不得把旧报告留成「本轮结果」。

    fieldnames 给出基础列；行内多出的键（场景自定义指标等）按出现顺序追加。
    """
    import csv
    keys: List[str] = list(fieldnames) if fieldnames else []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
