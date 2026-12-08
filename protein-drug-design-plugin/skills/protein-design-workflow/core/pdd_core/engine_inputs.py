"""engine_inputs — 引擎输入构造（dialect: mol / opendde / alphafold3；任意链数）。

口径来源（与项目内既有可用输入逐字段对齐，见 core/tests 对拍用例）:
  * mol / opendde : 顶层 list；sequences[].proteinChain{id:[..],count,sequence,unpairedMsaPath}
  * alphafold3    : 顶层 dict；sequences[].protein{id,sequence,unpairedMsa,pairedMsa,templates}
  * 顶层类型必须与该引擎的历史可用输入一致——mol 传 dict 会在 msa 预处理阶段报 TypeError。
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Dict, List, Optional

from . import seqio
from .scenario import Scenario, ScenarioError


def resolve_chains(scn: Scenario, assembly_name: str, design_sequence: Optional[str],
                   msa_dir: Optional[str], engine: Dict[str, Any],
                   dry_run: bool = False) -> List[Dict[str, Any]]:
    """把体系定义解析成 (id, role, sequence, msa_path) 列表，并按需写出 query-only a3m。"""
    asm = scn.assembly(assembly_name)
    msa_mode = engine.get("msa_mode", "unpaired")
    target_msa = scn.target_msa()
    out: List[Dict[str, Any]] = []
    for ch in asm["chains"]:
        seq = scn.chain_sequence(ch, design_sequence)
        msa_path: Optional[str] = None
        if msa_mode != "none":
            if ch.get("msa_path"):
                msa_path = scn.abspath(ch["msa_path"])
            elif ch.get("msa_kind") == "none":
                msa_path = None
            elif ch["role"] == "target" and target_msa and ch.get("msa_kind") != "query_only":
                msa_path = target_msa
            else:
                if not msa_dir:
                    raise ScenarioError(f"链 {ch['id']} 需要 query-only a3m，但未给 msa_dir")
                digest = hashlib.sha256(seq.encode("ascii")).hexdigest()[:16]
                msa_path = os.path.join(msa_dir, f"{ch['id']}_{digest}_queryonly.a3m")
                if not dry_run:
                    os.makedirs(msa_dir, exist_ok=True)
                    seqio.write_query_only_a3m(msa_path, seq)
        out.append({"id": ch["id"], "role": ch["role"], "name": ch.get("name", ch["id"]),
                    "sequence": seq, "msa_path": msa_path})
    # 靶点 MSA 的 query 必须等于靶点序列（错配会静默产出错误读数）
    for c in out:
        if c["role"] == "target" and c["msa_path"] and c["msa_path"] == target_msa:
            q, n = seqio.read_a3m_query(c["msa_path"])
            if q != c["sequence"]:
                raise ScenarioError(f"靶点 MSA query 与靶点序列不一致: {c['msa_path']}")
            c["msa_n_seqs"] = n
    return out


def _chain_entry(dialect: str, c: Dict[str, Any]) -> Dict[str, Any]:
    if dialect == "alphafold3":
        return {"protein": {"id": c["id"], "sequence": c["sequence"],
                            "unpairedMsa": c["msa_path"] or "", "pairedMsa": "", "templates": []}}
    return {"proteinChain": {"id": [c["id"]], "count": 1, "sequence": c["sequence"],
                             "unpairedMsaPath": c["msa_path"]}}


def build_job(scn: Scenario, *, name: str, engine_key: str, assembly_name: str,
              seeds: List[int], design_sequence: Optional[str], msa_dir: Optional[str],
              dry_run: bool = False) -> Dict[str, Any]:
    engine = scn.engine(engine_key)
    chains = resolve_chains(scn, assembly_name, design_sequence, msa_dir, engine, dry_run=dry_run)
    job = {
        "name": name,
        "modelSeeds": list(seeds),
        "sequences": [_chain_entry(engine["dialect"], c) for c in chains],
        "dialect": engine["dialect"],
        "version": int(engine.get("version", 1)),
    }
    job["_meta"] = {"engine": engine_key, "engine_name": engine["name"], "assembly": assembly_name,
                    "chains": [{k: v for k, v in c.items() if k != "sequence"} | {"length": len(c["sequence"])}
                               for c in chains],
                    "options": engine.get("options", {})}
    return job


def dump_job(job: Dict[str, Any], engine: Dict[str, Any], path: str) -> None:
    """按引擎要求写出（list 或 dict 顶层）；_meta 只留在 manifest，不进输入 json。"""
    payload = {k: v for k, v in job.items() if k != "_meta"}
    top = engine.get("top_level", "list")
    obj: Any = [payload] if top == "list" else payload
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)


def build_controls(scn: Scenario, out_dir: str, *, engine_key: str = "primary",
                   assembly_name: str = "binary", protocol: str = "s05",
                   dry_run: bool = False) -> Dict[str, Any]:
    """S0.0 对照输入生成。种子取 protocol 的 seeds（或对照自身的 n_seeds 覆盖）。"""
    engine = scn.engine(engine_key)
    seeds = scn.protocol_seeds(protocol)
    sub = os.path.join(out_dir, f"{engine_key}_input")
    msa_dir = os.path.join(sub, "msa")
    manifest: Dict[str, Any] = {
        "scenario": scn.data["id"],
        "engine": {"key": engine_key, "name": engine["name"], "dialect": engine["dialect"],
                   "top_level": engine.get("top_level", "list"), "options": engine.get("options", {})},
        "protocol": {"name": protocol, "seeds": seeds, "samples": scn.protocol_samples(protocol),
                     "assembly": assembly_name},
        "jobs": [],
    }
    for c in scn.data["calibration"]["controls"]:
        asm_name = c.get("assembly") or assembly_name
        asm = scn.assembly(asm_name)
        n_seeds = int(c.get("n_seeds") or (len(seeds) if seeds else 0))
        if c.get("seed_list"):
            c_seeds = [int(s) for s in c["seed_list"]]
        elif not seeds:
            raise ScenarioError(f"协议 {protocol} 的 seeds_mode=any 无法生成输入（modelSeeds 必填）："
                                "请给该协议 explicit seed_list，或给每个对照写 control.seed_list")
        else:
            c_seeds = seeds[:n_seeds]
        design_seq = scn.control_sequence(c) if any(ch["source"] == "design" for ch in asm["chains"]) else None
        job = build_job(scn, name=c["name"], engine_key=engine_key, assembly_name=asm_name,
                        seeds=c_seeds, design_sequence=design_seq, msa_dir=msa_dir, dry_run=dry_run)
        path = os.path.join(sub, f"{c['name']}.json")
        if not dry_run:
            dump_job(job, engine, path)
        manifest["jobs"].append({
            "name": c["name"], "role": c["role"], "path": path, "seeds": c_seeds,
            "assembly": asm_name,
            "scaffold": c.get("scaffold"), "same_binding_mode": c.get("same_binding_mode"),
            "label": c.get("label"), "evidence": c.get("evidence"),
            "chains": job["_meta"]["chains"],
        })
    if not dry_run:
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "controls_manifest.json"), "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=1, ensure_ascii=False)
    return manifest


def verify_written(scn: Scenario, out_dir: str, engine_key: str = "primary") -> List[str]:
    """落盘校验：文件可解析、顶层类型与引擎一致、链数与体系一致、MSA 路径存在。"""
    errs: List[str] = []
    engine = scn.engine(engine_key)
    sub = os.path.join(out_dir, f"{engine_key}_input")
    top = engine.get("top_level", "list")
    for c in scn.data["calibration"]["controls"]:
        p = os.path.join(sub, f"{c['name']}.json")
        if not os.path.isfile(p):
            errs.append(f"缺文件: {p}")
            continue
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            errs.append(f"{p}: 不可解析 {e}")
            continue
        if top == "list" and not isinstance(d, list):
            errs.append(f"{p}: 顶层应为 list，实际 {type(d).__name__}")
        if top == "dict" and not isinstance(d, dict):
            errs.append(f"{p}: 顶层应为 dict，实际 {type(d).__name__}")
        d0 = d[0] if isinstance(d, list) else d
        if d0.get("dialect") != engine["dialect"]:
            errs.append(f"{p}: dialect={d0.get('dialect')!r} ≠ {engine['dialect']!r}")
        key = "proteinChain" if engine["dialect"] != "alphafold3" else "protein"
        for s in d0.get("sequences", []):
            node = s.get(key)
            if node is None:
                errs.append(f"{p}: 序列项缺少 {key}")
                continue
            msa = node.get("unpairedMsaPath") or node.get("unpairedMsa") or None
            if msa and not os.path.exists(msa):
                errs.append(f"{p}: MSA 路径不存在 {msa}")
    return errs
