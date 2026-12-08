"""geometry — 几何硬门（接触 / 埋藏面积 / 表位一致性 / 漂移 / 穿插 / 叠合 RMSD）。

为什么需要（用户 2026-12-07 定稿）: 多链 pair 分数只是**必要条件**（OD 真阳性 5/5 过门，
但受体叠合后 binder CA RMSD 9–10 Å、实验接触只复现 5–6 个）；几何量才是**充分条件**。
因此任何 pair/ipTM 判读必须伴随几何核验。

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
                       role: str = "candidate") -> Dict[str, Any]:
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


def _verdict(scn: Scenario, row: Dict[str, Any], crit: Dict[str, Any], role: str = "candidate") -> Dict[str, Any]:
    fails: List[str] = []
    if row.get("interpenetration"):
        fails.append("interpenetration")
    ref_applies = role in ((scn.get("geometry", "reference") or {}).get("applies_to")
                           or ["control", "candidate"])
    checks = [
        ("min_contacts", row.get("n_contacts_binder"), ">="),
        ("min_buried_sasa", row.get("buried_sasa"), ">="),
        ("epitope_jaccard_min", row.get("epitope_jaccard"), ">="),
        ("epitope_core_coverage_min", row.get("epitope_core_coverage"), ">="),
        ("max_pocket_min_dist", row.get("pocket_min_dist"), "<="),
        ("max_binder_rmsd_vs_ref", row.get("binder_rmsd_vs_ref") if ref_applies else None, "<="),
        ("min_contact_recall", row.get("contact_recall") if ref_applies else None, ">="),
    ]
    for key, val, op in checks:
        thr = crit.get(key)
        if thr is None or val is None:
            continue
        ok = (val >= thr) if op == ">=" else (val <= thr)
        if not ok:
            fails.append(f"{key}({val} vs {op}{thr})")
    pair_gate = scn.get("gates", "s3", "pair_gate")
    pair = row.get("pair_binder_target")
    if pair_gate is not None and pair is not None and pair < pair_gate:
        fails.append(f"pair_gate({pair} < {pair_gate})")
    # 骨架二硫键 QC
    qc = scn.get("scaffold", "qc") or {}
    if qc.get("cys_pair_check") and "n_cys" in row:
        exp = qc.get("expected_cys_count")
        if exp is not None and row["n_cys"] != int(exp):
            fails.append(f"cys_count({row['n_cys']} vs {exp})")
        need = qc.get("cys_pairs_required")
        if need is not None and row["n_bond"] < int(need):
            fails.append(f"cys_pairs({row['n_bond']} < {need})")
        if qc.get("free_cys_allowed") is False and row["n_free"] > 0:
            fails.append(f"free_cys({row['free']})")
    return {"geometry_pass": int(not fails), "geometry_fails": ";".join(fails)}


# ---------------- 批量 ----------------
def collect_records(scn: Scenario, root: str, *, engine_key: str = "primary",
                    allowed_seeds: Optional[Iterable[int]] = None,
                    sample: Optional[int] = None) -> List[Dict[str, Any]]:
    """从引擎输出目录收集 (候选, seed, sample, 结构, summary) 记录。sample=None 收全部样本。"""
    engine = scn.engine(engine_key)
    recs: List[Dict[str, Any]] = []
    for rec in R.scan_records(root, engine, allowed_seeds=allowed_seeds, sample=sample):
        if not rec.get("structure"):
            continue
        recs.append({"candidate": rec["job"], "seed": rec["seed"], "sample": rec.get("sample"),
                     "structure": rec["structure"], "summary": rec.get("summary")})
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
        try:
            row = evaluate_structure(scn, rec["structure"], assembly=assembly,
                                     summary=rec.get("summary"), ref_model=ref_model,
                                     ref_contacts=ref_contacts,
                                     custom_metrics=custom_metrics, role=r_role)
        except Exception as e:  # noqa: BLE001
            row = {"structure": rec["structure"], "err": str(e)[:160], "role": r_role}
        row = {"candidate": rec["candidate"], "seed": rec["seed"], "sample": rec.get("sample"), **row}
        rows.append(row)
    # 候选级聚合
    agg_stat = (geo.get("aggregation") or {}).get("stat", "median")
    min_pass_frac = float((geo.get("aggregation") or {}).get("min_pass_frac", 0.5))
    fn = {"median": statistics.median, "mean": statistics.fmean, "max": max}[agg_stat]
    by_cand: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        by_cand.setdefault(r["candidate"], []).append(r)
    summary_rows: List[Dict[str, Any]] = []
    for cand, rs in sorted(by_cand.items()):
        ok = [r for r in rs if "err" not in r]
        srow: Dict[str, Any] = {"candidate": cand, "n": len(ok), "n_err": len(rs) - len(ok),
                                "role": ok[0].get("role") if ok else None}
        if ok:
            for key in ("pair_binder_target", "iptm", "n_contacts_binder", "n_contacts_target",
                        "buried_sasa", "epitope_jaccard", "epitope_core_coverage", "pocket_min_dist",
                        "pocket_centroid_dist", "binder_rmsd_vs_ref", "target_superpose_rmsd",
                        "ref_contacts_target", "contact_reproduced", "contact_recall", "contact_jaccard",
                        "min_interchain", "n_cys", "n_bond", "n_free", "n_ambiguous"):
                vals = [r[key] for r in ok if isinstance(r.get(key), (int, float))]
                if vals:
                    srow[key] = round(float(fn(vals)), 3)
            srow["interpenetration_n"] = sum(int(r.get("interpenetration") or 0) for r in ok)
            srow["geometry_pass_frac"] = round(sum(r.get("geometry_pass", 0) for r in ok) / len(ok), 3)
            srow["geometry_pass"] = int(srow["geometry_pass_frac"] >= min_pass_frac
                                        and srow["interpenetration_n"] == 0)
            fails = [f for r in ok for f in (r.get("geometry_fails") or "").split(";") if f]
            srow["fails"] = ";".join(sorted(set(fails)))
        summary_rows.append(srow)
    return rows, summary_rows


def write_csv(rows: List[Dict[str, Any]], path: str) -> None:
    import csv
    if not rows:
        return
    keys: List[str] = []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
