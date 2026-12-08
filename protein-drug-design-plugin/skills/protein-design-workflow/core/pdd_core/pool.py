"""pool — 生成结果候选池构建（谱系去重）。

通用化自「方案 A 候选池」：终点幸存者 ∪ 早期检查点 rollout，按谱系（父状态 = k // n_branch）
去重，每谱系取 1 条；终点被淘汰的谱系用早期 rollout 捞回。所有规则来自
scenario.generation.pool，核心不写死 beam 宽度、检查点或分支数。
"""
from __future__ import annotations

import collections
import csv
import glob
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from . import engine_inputs as EI
from .scenario import Scenario, ScenarioError

AA3 = {"ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C", "GLN": "Q", "GLU": "E",
       "GLY": "G", "HIS": "H", "ILE": "I", "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F",
       "PRO": "P", "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V"}


def chain_sequences(cif: str) -> Dict[str, str]:
    """用 Biopython 官方解析器取各链序列（标准氨基酸，按残基顺序）。"""
    from Bio.PDB import MMCIFParser
    import warnings
    warnings.filterwarnings("ignore")
    model = MMCIFParser(QUIET=True).get_structure("x", cif)[0]
    out: Dict[str, str] = {}
    for ch in model:
        seq = "".join(AA3.get(r.resname.strip(), "X") for r in ch if r.id[0] == " ")
        if seq:
            out[ch.id] = seq
    return out


def binder_sequence(cif: str, binder_chain: Optional[str] = None) -> Tuple[str, str]:
    seqs = chain_sequences(cif)
    if not seqs:
        raise ValueError(f"无蛋白链: {cif}")
    if binder_chain and binder_chain in seqs:
        return binder_chain, seqs[binder_chain]
    cid, seq = min(seqs.items(), key=lambda kv: len(kv[1]))
    return cid, seq


def build(scn: Scenario, gen_dir: str, *, protocol: str = "s1",
          engine_keys: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    cfg = scn.get("generation", "pool") or {}
    id_re = re.compile(cfg.get("id_regex", r"^(?P<cond>.+)_rep(?P<rep>\d+)_bsc(?P<bsc>\d)_(?P<k>\d+)$"))
    samples_dir = os.path.join(gen_dir, cfg.get("samples_dir", "inference_samples"))
    metrics_csv = os.path.join(gen_dir, cfg.get("metrics_csv", "inference_metrics/per_example_metrics.csv"))
    reward_col = cfg.get("reward_column", "search.reward")
    suffix = cfg.get("structure_suffix", "_generated.cif")
    final_ck = cfg.get("final_checkpoint")
    early_ck = cfg.get("early_checkpoint")
    survivors_n = int(cfg.get("survivors", 3))
    n_branch = int(cfg.get("n_branch", 2))
    per_lineage = int(cfg.get("per_lineage", 1))
    strategy = cfg.get("strategy", "lineage_dedup")
    dedup = cfg.get("dedup_by", "sequence")
    binder_chain = cfg.get("binder_chain")

    reward: Dict[str, float] = {}
    if os.path.isfile(metrics_csv):
        for r in csv.DictReader(open(metrics_csv, encoding="utf-8")):
            v = r.get(reward_col, "")
            if v not in ("", "None", None):
                try:
                    reward[r["example_id"]] = float(v)
                except ValueError:
                    pass
    cond = os.path.basename(os.path.normpath(gen_dir))
    designs: Dict[Tuple[int, int, int], Tuple[str, str]] = {}
    for d in sorted(glob.glob(os.path.join(samples_dir, "*"))):
        name = os.path.basename(d)
        m = id_re.match(name)
        if not m:
            continue
        cif = os.path.join(d, name + suffix)
        if not os.path.isfile(cif):
            continue
        try:
            _, seq = binder_sequence(cif, binder_chain)
        except Exception:  # noqa: BLE001
            continue
        designs[(int(m.group("rep")), int(m.group("bsc")), int(m.group("k")))] = (cif, seq)

    def eid(rep: int, bsc: int, k: int) -> str:
        return f"{cond}_rep{rep}_bsc{bsc}_{k}"

    by_rep: Dict[int, Dict[int, Dict[int, Tuple[str, str]]]] = collections.defaultdict(
        lambda: collections.defaultdict(dict))
    for (rep, bsc, k), v in designs.items():
        by_rep[rep][bsc][k] = v

    rows: List[Dict[str, Any]] = []
    for rep in sorted(by_rep):
        if strategy == "all":
            for bsc, ks in sorted(by_rep[rep].items()):
                for k, (cif, seq) in sorted(ks.items()):
                    rid = eid(rep, bsc, k)
                    rows.append({"id": f"{cond}_rep{rep}_bsc{bsc}_{k}", "cond": cond, "rep": rep,
                                 "lineage": k // n_branch, "source": f"bsc{bsc}", "bsc": bsc, "k": k,
                                 "design_reward": f"{reward.get(rid, float('nan')):.4f}",
                                 "src_id": rid, "cif": cif, "binder_len": len(seq), "seq": seq})
            continue
        early = by_rep[rep].get(early_ck, {}) if early_ck is not None else {}
        final = by_rep[rep].get(final_ck, {}) if final_ck is not None else {}
        if not early and not final:
            continue
        survivors = sorted(final, key=lambda k: (-reward.get(eid(rep, final_ck, k), -1e9), k))[:survivors_n] \
            if final else []
        if cfg.get("require_early_rollout", False):
            if not early:
                continue
            parents = sorted({k // n_branch for k in early})
        else:
            parents = sorted({k // n_branch for k in early} | {k // n_branch for k in final})
        for parent in parents:
            src_final = [k for k in survivors if k // n_branch == parent]
            if src_final:
                ks = sorted(src_final, key=lambda k: (-reward.get(eid(rep, final_ck, k), -1e9), k))[:per_lineage]
                for idx, k in enumerate(ks):
                    cif, seq = final[k]
                    rid = eid(rep, final_ck, k)
                    rows.append({"id": f"{cond}_rep{rep}_lin{parent}" + (f"_{idx}" if len(ks) > 1 else ""),
                                 "cond": cond, "rep": rep, "lineage": parent, "source": "final_survivor",
                                 "bsc": final_ck, "k": k,
                                 "design_reward": f"{reward.get(rid, float('nan')):.4f}",
                                 "src_id": rid, "cif": cif, "binder_len": len(seq), "seq": seq})
            else:
                cand = [k for k in early if k // n_branch == parent]
                if not cand:
                    continue
                ks = sorted(cand, key=lambda k: (-reward.get(eid(rep, early_ck, k), -1e9), k))[:per_lineage]
                for idx, k in enumerate(ks):
                    cif, seq = early[k]
                    rid = eid(rep, early_ck, k)
                    rows.append({"id": f"{cond}_rep{rep}_lin{parent}" + (f"_{idx}" if len(ks) > 1 else ""),
                                 "cond": cond, "rep": rep, "lineage": parent, "source": "early_rescue",
                                 "bsc": early_ck, "k": k,
                                 "design_reward": f"{reward.get(rid, float('nan')):.4f}",
                                 "src_id": rid, "cif": cif, "binder_len": len(seq), "seq": seq})
    if dedup == "sequence":
        seen: set = set()
        keep: List[Dict[str, Any]] = []
        for r in sorted(rows, key=lambda r: (r["rep"], r["lineage"], r["source"] != "final_survivor")):
            if r["seq"] in seen:
                continue
            seen.add(r["seq"])
            keep.append(r)
        rows = keep
    # 骨架长度口径
    lo, hi = scn.get("scaffold", "length_range", default=[None, None])
    for r in rows:
        r["len_ok"] = int(all([lo is None or r["binder_len"] >= lo, hi is None or r["binder_len"] <= hi]))
    return rows


def write_pool(scn: Scenario, rows: List[Dict[str, Any]], out_dir: str, *,
               protocol: str = "s1", engine_keys: Optional[List[str]] = None) -> Dict[str, Any]:
    os.makedirs(out_dir, exist_ok=True)
    proto = scn.protocol(protocol)
    keys = engine_keys or Scenario._protocol_engines(proto)
    seeds = scn.protocol_seeds(protocol)
    if not seeds:
        raise ScenarioError(f"协议 {protocol} 的 seeds_mode=any 无法生成引擎输入（modelSeeds 必填）")
    assembly = proto.get("assembly", "binary")
    written: Dict[str, int] = {}
    for ekey in keys:
        engine = scn.engine(ekey)
        sub = os.path.join(out_dir, f"{ekey}_input")
        msa_dir = os.path.join(sub, "msa")
        os.makedirs(msa_dir, exist_ok=True)
        n = 0
        for r in rows:
            job = EI.build_job(scn, name=r["id"], engine_key=ekey, assembly_name=assembly,
                               seeds=seeds, design_sequence=r["seq"], msa_dir=msa_dir)
            EI.dump_job(job, engine, os.path.join(sub, f"{r['id']}.json"))
            n += 1
        written[ekey] = n
    man = os.path.join(out_dir, "pool_manifest.csv")
    if rows:
        with open(man, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
    return {"manifest": man, "n": len(rows), "inputs": written, "seeds": seeds,
            "unique_seqs": len({r["seq"] for r in rows})}


def summarize(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    per_rep = collections.Counter(r["rep"] for r in rows)
    src = collections.Counter(r["source"] for r in rows)
    return {"n": len(rows), "reps": len(per_rep),
            "per_rep_min": min(per_rep.values()) if per_rep else 0,
            "per_rep_max": max(per_rep.values()) if per_rep else 0,
            "per_rep_mean": round(len(rows) / len(per_rep), 2) if per_rep else 0,
            "sources": dict(src), "unique_seqs": len({r["seq"] for r in rows}),
            "len_ok": sum(r.get("len_ok", 1) for r in rows)}
