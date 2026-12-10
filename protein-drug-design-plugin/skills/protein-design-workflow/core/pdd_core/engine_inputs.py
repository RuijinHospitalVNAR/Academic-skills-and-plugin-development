"""engine_inputs — 引擎输入构造（dialect: mol / opendde / alphafold3；任意链数）。

口径来源（与项目内既有可用输入逐字段对齐，见 core/tests 对拍用例）:
  * mol / opendde : 顶层 list；sequences[].proteinChain{id:[..],count,sequence,unpairedMsaPath}
  * alphafold3    : 顶层 dict；sequences[].protein{id,sequence,templates} + MSA 二选一封装：
                    - v1（msa_delivery=inline，缺省，**当前入口**）：unpairedMsa = A3M **正文**（官方 v1 解析器
                      把该字段当正文读；写成文件路径会被当成一条乱序序列）；
                    - v2（msa_delivery=path，**备用**）：unpairedMsaPath = A3M 文件**绝对路径**（AF3 从 JSON
                      所在目录解析相对路径，相对 --out 会找不到文件）。
                    仅有 unpaired MSA 时 pairedMsa 保持 ""（显式禁用；pairedMsaPath: "" 会在官方解析后成为
                    「未设置」，数据管线拒绝只设了一半的字段）。两字段均不写 = 引擎自动生成 MSA，
                    均写 "" = 无外部 MSA 运行。两种封装只要正文/配对/模板一致，缓存身份相同。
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
    """把体系定义解析成 (id, role, sequence, msa_path, msa_text) 列表，并按需写出 query-only a3m。

    msa_text 只对 query-only 链在内存中生成（dry-run 不落盘也能预览内联正文）；文件型 MSA 留 None，
    由 _chain_entry 按需读取。
    """
    asm = scn.assembly(assembly_name)
    msa_mode = engine.get("msa_mode", "unpaired")
    target_msa = scn.target_msa()
    out: List[Dict[str, Any]] = []
    for ch in asm["chains"]:
        seq = scn.chain_sequence(ch, design_sequence)
        msa_path: Optional[str] = None
        msa_text: Optional[str] = None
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
                msa_text = seqio.query_only_a3m_text(seq)
                if not dry_run:
                    os.makedirs(msa_dir, exist_ok=True)
                    seqio.write_query_only_a3m(msa_path, seq)
        out.append({"id": ch["id"], "role": ch["role"], "name": ch.get("name", ch["id"]),
                    "sequence": seq, "msa_path": msa_path, "msa_text": msa_text})
    # 靶点 MSA 的 query 必须等于靶点序列（错配会静默产出错误读数）
    for c in out:
        if c["role"] == "target" and c["msa_path"] and c["msa_path"] == target_msa:
            q, n = seqio.read_a3m_query(c["msa_path"])
            if q != c["sequence"]:
                raise ScenarioError(f"靶点 MSA query 与靶点序列不一致: {c['msa_path']}")
            c["msa_n_seqs"] = n
    return out


def msa_delivery(engine: Dict[str, Any]) -> str:
    """MSA 投递方式：alphafold3 v1 缺省 inline（正文），v2 缺省 path；可用 msa_delivery 显式覆盖。"""
    explicit = engine.get("msa_delivery")
    if explicit in ("inline", "path"):
        return explicit
    if engine.get("dialect") == "alphafold3" and int(engine.get("version", 1)) >= 2:
        return "path"
    return "inline" if engine.get("dialect") == "alphafold3" else "path"


def _inline_msa(c: Dict[str, Any]) -> str:
    """AF3 v1 的 unpairedMsa 必须是 A3M 正文：query-only 用内存文本，文件型读取正文，无 MSA 为 ""。"""
    if not c.get("msa_path"):
        return ""
    if c.get("msa_text") is not None:
        return c["msa_text"]
    path = os.path.expanduser(c["msa_path"])
    if not os.path.isfile(path):
        raise ScenarioError(f"内联 MSA 所需文件不存在: {path}")
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _chain_entry(dialect: str, c: Dict[str, Any], engine: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if dialect == "alphafold3":
        engine = engine or {}
        protein = {"id": c["id"], "sequence": c["sequence"], "templates": []}
        if msa_delivery(engine) == "path" and c.get("msa_path"):
            # v2 路径模式（备用入口；当前案例用 v1 inline）：AF3 从 **JSON 所在目录**解析相对路径，
            # 相对 --out 生成的输入会找不到 A3M → 统一写绝对路径。配对 MSA 用 pairedMsa: "" 显式禁用；
            # 不能写 pairedMsaPath: ""（官方解析后成为「未设置」，数据管线会拒绝只设了一半的字段）。
            protein["unpairedMsaPath"] = os.path.abspath(os.path.expanduser(c["msa_path"]))
            protein["pairedMsa"] = ""
        else:
            # v1 inline（缺省）：unpairedMsa 必须是 A3M 正文；无 MSA 链为 ""（显式无外部 MSA）
            protein["unpairedMsa"] = _inline_msa(c)
            protein["pairedMsa"] = ""
        return {"protein": protein}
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
        "sequences": [_chain_entry(engine["dialect"], c, engine) for c in chains],
        "dialect": engine["dialect"],
        "version": int(engine.get("version", 1)),
    }
    job["_meta"] = {"engine": engine_key, "engine_name": engine["name"], "assembly": assembly_name,
                    "msa_delivery": msa_delivery(engine) if engine["dialect"] == "alphafold3" else None,
                    "chains": [{k: v for k, v in c.items() if k not in ("sequence", "msa_text")}
                               | {"length": len(c["sequence"])} for c in chains],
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
    """S0.0 对照输入生成。每个对照按其绑定的协议 seed 集合取种子（见 Scenario.control_seeds）。"""
    engine = scn.engine(engine_key)
    seeds = scn.protocol_seeds(protocol)
    sub = os.path.join(out_dir, f"{engine_key}_input")
    msa_dir = os.path.join(sub, "msa")
    manifest: Dict[str, Any] = {
        "scenario": scn.data["id"],
        "engine": {"key": engine_key, "name": engine["name"], "dialect": engine["dialect"],
                   "top_level": engine.get("top_level", "list"), "options": engine.get("options", {}),
                   "msa_delivery": msa_delivery(engine) if engine["dialect"] == "alphafold3" else None},
        "protocol": {"name": protocol, "seeds": seeds, "samples": scn.protocol_samples(protocol),
                     "assembly": assembly_name},
        "jobs": [],
    }
    for c in scn.data["calibration"]["controls"]:
        asm_name = c.get("assembly") or assembly_name
        asm = scn.assembly(asm_name)
        n_seeds = int(c.get("n_seeds") or (len(seeds) if seeds else 0))
        picked = scn.control_seeds(c, protocol)
        if picked["source"] != "protocol":
            c_seeds = picked["seeds"]
        elif not seeds:
            raise ScenarioError(f"协议 {protocol} 的 seeds_mode=any 无法生成输入（modelSeeds 必填）："
                                "请给该协议 explicit seed_list，或给每个对照写 control.seed_list"
                                "（或 seed_list_by_protocol）")
        elif c.get("seed_list_protocols") or c.get("seed_list_by_protocol"):
            c_seeds = list(seeds)  # 对照已按协议显式绑定 → 未绑定的协议用其全部 seeds（n_seeds 不截断）
        else:
            c_seeds = seeds[:n_seeds]
        design_seq = scn.control_sequence(c) if any(ch["source"] == "design" for ch in asm["chains"]) else None
        job = build_job(scn, name=c["name"], engine_key=engine_key, assembly_name=asm_name,
                        seeds=c_seeds, design_sequence=design_seq, msa_dir=msa_dir, dry_run=dry_run)
        path = os.path.join(sub, f"{c['name']}.json")
        if not dry_run:
            dump_job(job, engine, path)
        pae_min = engine.get("pae_required_min_seeds")
        pae_on = bool(pae_min) and len(c_seeds) >= int(pae_min)
        manifest["jobs"].append({
            "name": c["name"], "role": c["role"], "path": path, "seeds": c_seeds,
            "seed_source": picked["source"], "n_seeds_declared": n_seeds,
            "assembly": asm_name,
            "pae_required": pae_on,
            "pae_run_flag": engine.get("pae_run_flag") if pae_on else None,
            "scaffold": c.get("scaffold"), "same_binding_mode": c.get("same_binding_mode"),
            "label": c.get("label"), "evidence": c.get("evidence"),
            "chains": job["_meta"]["chains"],
        })
    if not dry_run:
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "controls_manifest.json"), "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=1, ensure_ascii=False)
    return manifest


def _check_msa_fields(p: str, key: str, node: Dict[str, Any], errs: List[str]) -> None:
    """按字段类型校验 MSA：路径字段查文件存在且可读；内联字段查 A3M 正文与 query 一致。

    空字符串保持既有语义（无外部 MSA）；字段缺省 = 引擎自动生成。同一链只允许一种封装。
    mol/opendde 只有 unpairedMsaPath；alphafold3 有 unpaired/paired 两种 × 路径/内联两类。
    """
    kinds = ("unpaired",) if key == "proteinChain" else ("unpaired", "paired")
    for kind in kinds:
        path_field = f"{kind}MsaPath"
        inline_field = f"{kind}Msa" if key == "protein" else None
        path_val = node.get(path_field)
        inline_val = node.get(inline_field) if inline_field else None
        if path_val and inline_val:
            errs.append(f"{p}: 同一链同时给出 {path_field} 与 {inline_field}，只能保留一种封装")
            continue
        if path_val:
            expanded = os.path.expanduser(path_val) if isinstance(path_val, str) else ""
            if not expanded or not os.path.isfile(expanded):
                errs.append(f"{p}: MSA 路径不存在或不可读 {path_val!r}")
            elif key == "protein":
                try:
                    q, _ = seqio.read_a3m_query(expanded)
                    if q != node.get("sequence"):
                        errs.append(f"{p}: {path_field} 的 query 与链序列不一致")
                except Exception as e:  # noqa: BLE001
                    errs.append(f"{p}: {path_field} 不可解析 {e}")
        if inline_val:
            try:
                q, _ = seqio.a3m_query_from_text(inline_val)
                if q != node.get("sequence"):
                    errs.append(f"{p}: {inline_field} 的 query 与链序列不一致")
            except Exception as e:  # noqa: BLE001
                errs.append(f"{p}: {inline_field} 不是合法 A3M 正文 {e}")


def verify_written(scn: Scenario, out_dir: str, engine_key: str = "primary") -> List[str]:
    """落盘校验：文件可解析、顶层类型与引擎一致、链数与体系一致、MSA 按封装类型核验。"""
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
        asm = scn.assembly(c.get("assembly") or "binary")
        want_ids = [ch["id"] for ch in asm["chains"]]
        got_ids: List[str] = []
        for s in d0.get("sequences", []):
            node = s.get(key)
            if node is None:
                errs.append(f"{p}: 序列项缺少 {key}")
                continue
            nid = node.get("id")
            got_ids.extend(nid if isinstance(nid, list) else [nid])
            _check_msa_fields(p, key, node, errs)
        if got_ids and got_ids != want_ids:
            errs.append(f"{p}: 链 {got_ids} 与体系 {c.get('assembly') or 'binary'} 的链 {want_ids} 不一致")
    return errs
