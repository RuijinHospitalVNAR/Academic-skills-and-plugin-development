#!/usr/bin/env python3
"""accept_check — 回传包验收：按 evaluation.jsonl 逐项匹配，列出缺失 / 额外 / 缺结构 / 缺 PAE /
结构不可用 / PAE 维度不符 / 归属冲突。

`cache --requests` 登记被拒时只告诉你"少了哪几份"; 本脚本在登记**之前**给出逐项体检——它是 cache 的
前置检查, **不替代** cache(cache 仍做 summary 哈希、PAE 方阵的登记级核验与指纹归属)。
**验收全绿是清理远端原件的门槛**(SKILL.md §2.7):「文件在、哈希对」不够——下游真正用的是
「结构可解析 + PAE 维度与结构 token 数一致」。

用法:
  python3 accept_check.py --scenario <scenarios/<id>/> --requests evaluation.jsonl [--requests ...] \\
      --root <本地解包根> [--need summary|struct|ipsae] [--summary-only] [--require-pae] [--allow-extra] \\
      [--set NAME=VALUE ...] [--json]
  --need = pack_results.sh 打包时用的档位：summary ≙ --summary-only、ipsae ≙ --require-pae。
  JSON 的 checks_executed / checks_skipped 列出实际执行与按档位跳过的检查——「验收通过」可被追问。

判定口径(与 protein-design-workflow 核心一致):
  * 期望(新结果) = 清单里 reused=False 的行, 按 **引擎 × 协议 × 作业名 × seed × sample** 五元组逐项匹配
    (协议是 seeds × sample 1, 只验 sample 0); 历史复用行(reused=True)的文件在原位, 不要求出现在回传包里
    (随包出现合法, 不算额外)。两类文件(cif / summary)总数相等**不等于**配对正确——必须逐项匹配
    (自适应补种子、历史复用会让各作业的预期 seed 数不同)。
  * **空评估清单是输入错误**(退出码 2)——空输入下任何包都会「0/0 通过」; 非空清单全部 reused=True
    才是「全部复用」: 通过(all_reused=true)但明确说明「包里没有新结果可验」, 夹带照拦
  * **每份物理结果只认领一次**(归属唯一): 同一结果文件被清单里两个协议 / 引擎的行同时认领(同名同 seed
    的 s05 + s1 行是典型——合并历史清单时常见)→ 明确报「归属冲突」, 不再两边都算通过。冲突没解决前
    不要清理远端原件, 也不要登记。
  * **结构只认本作业的文件**: 同目录混入别作业的同编号 CIF(共用目录 / 拷错位置)→ 核心不认领, 按「缺结构」报
  * 缺失     = 期望里有、包里没有(含 summary 存在但不可解析的空壳——扫描层视同不存在)
  * 额外     = 包里有、清单里没有(疑似混入别的批次) → 默认不通过, --allow-extra 放行
  * 缺结构   = summary 在但同一样本编号、同作业名前缀的 CIF 不在(核心不拿别的样本 / 别的作业顶替)
  * 结构不可用 = CIF 在但解析失败 / 没有聚合物残基(空文件、截断、写坏的 CIF), **或体系声明的链缺了**
               (链 id 错位 / 缺链的 CIF 能过解析与 token 计数, 到 ipSAE 按链对取读数才报错)。**实际解析**
               (复用核心 geometry 的 Biopython MMCIFParser), 不只查存在性——空 CIF 能过打包收包,
               到几何 / ipSAE 才炸
  * 缺 PAE   = 需要 PAE 而配对的 full_data 缺失或不是有效方阵。**逐清单行**判定, 依据(任一):
               ① 清单行 pae_required=true(schedule 按引擎 pae_required_min_seeds 标注)
               ② 场景 gates.s05.ipsae 对该引擎 × 体系设了线(ipSAE 第二轴)
               ③ --require-pae / --need ipsae(下游还要做需要 PAE 的其它分析)
               运行端没带 pae_run_flag 时产物里根本没有 full_data——已有结果无法事后补算, 只能重跑
  * PAE 维度不符 = PAE 是合法方阵, 但维度 ≠ 结构的 token 数(当前引擎布局: 全链聚合物残基总数)。
  * PAE 原子数组不符 = atom_plddt 长度 ≠ 结构原子数(官方 ipsae.py 逐原子读取, 截短必报错)。
               **这两项只要包里带了 full_data 就查**, 不受「清单 / 场景要不要 PAE」门控——
               没人要求 PAE 时错维度只是「不该出现在包里的坏文件」, 照样点名, 不默认通过
  * 多条结果 = 同一(作业, seed) 在包里有多份(重复打包或混入别的批次)
  * 不可解析 = 形似 summary 但 JSON 读不了的文件(崩溃留下的空壳)
--summary-only / --need summary(精简包)只做 ipTM 汇总: 跳过结构存在性 / 结构解析 / 必需链 / PAE 维度;
PAE 是否需要仍按上面依据判定。
退出码: 0 通过 / 1 不通过 / 2 输入或环境错误(含空评估清单)。
依赖: 同插件 protein-design-workflow/core(布局解析、PAE 方阵校验、ipSAE 线解析、结构解析), 须 ≥ v0.9.17;
      结构解析需要 biopython(CI 与核心自检同依赖)。
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
from typing import Any, Dict, List, Optional, Set, Tuple

CORE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "protein-design-workflow", "core")
sys.path.insert(0, os.path.abspath(CORE))

from pdd_core import identity, labeling  # noqa: E402
from pdd_core import results as R  # noqa: E402
from pdd_core.scenario import Scenario, ScenarioError  # noqa: E402

SAMPLE = 0  # 协议是 seeds × sample 1：只验 sample 0
Tag = Tuple[str, str, str, int, int]  # 引擎 × 协议 × 作业名 × seed × sample
TokCache: Dict[str, Optional[Dict[str, Any]]] = {}


def _pair_of(path: str, engines: Dict[str, Dict[str, Any]]) -> Optional[Tuple[str, int]]:
    """结果文件路径 → (作业名, seed)。与核心 scan_records 同一套布局正则（LAYOUT_REGEX / path_regex）。"""
    norm = path.replace(os.sep, "/")
    for engine in engines.values():
        res = engine.get("results") or {}
        pat = res.get("path_regex") or R.LAYOUT_REGEX.get(res.get("layout", "mol1"))
        if not pat:
            continue
        m = re.search(pat, norm)
        if m:
            return m.group("job"), int(m.group("seed"))
    return None


def _structure_tokens(cif: str) -> Optional[int]:
    """结构文件 → 全链聚合物残基总数（当前引擎布局的 PAE token 数）；解析失败 / 零残基 → None。

    复用核心 geometry 的 Biopython MMCIFParser——与几何门 / ipSAE 同一个解析入口，验收口径即下游口径。
    """
    n = _structure_facts(cif)
    return None if n is None else n["tokens"]


def _structure_facts(cif: str) -> Optional[Dict[str, Any]]:
    """结构文件 → {tokens, atoms, chains}；解析失败 / 零残基 → None。atoms = 全部原子数（含 H，与 atom_plddt 对齐）。"""
    if cif in TokCache:
        return TokCache[cif]
    facts: Optional[Dict[str, Any]] = None
    try:
        from pdd_core import geometry as G
        model = G.parse_structure(cif)
        res = [(ch, G.polymer_residues(ch)) for ch in model]
        tokens = sum(len(r) for _, r in res)
        atoms = sum(1 for ch in model for a in ch.get_atoms())
        if tokens > 0:
            facts = {"tokens": tokens, "atoms": atoms, "chains": {ch.id for ch, r in res if r}}
    except Exception:  # noqa: BLE001  空文件 / 截断 / 写坏：解析失败 → None（验收按「结构不可用」报）
        facts = None
    TokCache[cif] = facts
    return facts


def _pae_shape(path: str) -> Optional[Tuple[int, int]]:
    """full_data → (行, 列)；读不了 → None。合法性（有限数值方阵）由 identity._pae_matrix_ok 先行判定。"""
    sh = _pae_facts(path)
    return None if sh is None else sh["matrix"]


def _pae_facts(path: str) -> Optional[Dict[str, Any]]:
    """full_data → {matrix: (行, 列), n_atoms: atom_plddt(s) 长度或 None}；读不了 → None。"""
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        m = d.get("pae") if d.get("pae") is not None else d.get("token_pair_pae")
        plddt = d.get("atom_plddts") if d.get("atom_plddts") is not None else d.get("atom_plddt")
        return {"matrix": (len(m), len(m[0]) if m else None),
                "n_atoms": len(plddt) if isinstance(plddt, list) else None}
    except Exception:  # noqa: BLE001
        return None


def _read_rows(paths: List[str]) -> Tuple[List[Dict[str, Any]], List[str]]:
    rows, problems = [], []
    for path in paths:
        with open(path, encoding="utf-8") as fh:
            for n, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                req = json.loads(line)
                if not req.get("job_name"):
                    problems.append(f"{path}:{n} 清单行缺 job_name")
                    continue
                for field in ("engine_key", "protocol"):
                    if not req.get(field):
                        problems.append(f"{path}:{n} 清单行缺 {field}（job_name={req['job_name']!r}）")
                if req.get("seed") is None:
                    problems.append(f"{path}:{n} 清单行缺 seed，无法逐项验收（旧式清单先重新 cache 登记）"
                                    f"（job_name={req['job_name']!r}）")
                    continue
                req = {**req, "seed": int(req["seed"]), "reused": bool(req.get("reused"))}
                rows.append(req)
    return rows, problems


def main() -> int:
    ap = argparse.ArgumentParser(
        description="回传包验收：按清单逐项匹配，列缺失 / 额外 / 缺结构 / 结构不可用 / 缺 PAE / PAE 维度不符 / 归属冲突")
    ap.add_argument("--scenario", required=True)
    ap.add_argument("--requests", action="append", required=True, help="evaluation.jsonl（可重复）")
    ap.add_argument("--root", required=True, help="本地解包根目录")
    ap.add_argument("--need", choices=["summary", "struct", "ipsae"],
                    help="打包时用的必需产物档位（pack_results.sh <need>）：summary = 精简包（等同 --summary-only）；"
                         "ipsae = 要求配对 PAE（等同 --require-pae）；struct = 默认。 recv_check 的回执应与此一致——"
                         "验收只认「清单 / 场景 / 档位」三方中任一方要求的检查，JSON 的 checks_executed 列出实际执行项")
    ap.add_argument("--summary-only", action="store_true",
                    help="精简包（只做 ipTM 汇总）：跳过结构 / PAE 维度核对；PAE 是否需要仍按清单行 / 场景线判定")
    ap.add_argument("--require-pae", action="store_true", help="无论清单 / 场景如何，一律要求配对的 PAE")
    ap.add_argument("--allow-extra", action="store_true", help="包里有清单外的结果也放行（仍会列出）")
    ap.add_argument("--set", action="append", default=[], help="场景占位符 NAME=VALUE")
    ap.add_argument("--json", action="store_true", help="机读 JSON 输出")
    a = ap.parse_args()

    overrides = {}
    for item in a.set:
        if "=" not in item:
            print(f"--set 需要 NAME=VALUE，收到 {item!r}", file=sys.stderr)
            return 2
        k, v = item.split("=", 1)
        overrides[k.strip()] = v.strip()

    try:
        scn = Scenario.load(a.scenario, overrides=overrides)
        rows, problems = _read_rows(a.requests)
    except (ScenarioError, OSError, ValueError, json.JSONDecodeError) as e:
        print(f"输入错误: {e}", file=sys.stderr)
        return 2
    if problems:
        print("清单无法逐项验收:", file=sys.stderr)
        for p in problems:
            print("  -", p, file=sys.stderr)
        return 2
    root = os.path.expanduser(a.root)
    if not os.path.isdir(root):
        print(f"解包根不存在: {root}", file=sys.stderr)
        return 2
    if not rows:
        # 空评估清单 ≠ 全部复用（v0.9.31 P1）：空输入下期望集合为空、任何包都会「0/0 通过」——
        # 这是输入错误，不是验收通过。全部 reused=True 的非空清单走下面的「全部复用」口径
        print("输入错误: 评估清单为空（没有任何行）——无法逐项验收；确认传的是 schedule 产出的 "
              "evaluation.jsonl，而非空文件 / 被截断的清单", file=sys.stderr)
        return 2
    # 打包档位透传（v0.9.31 P2）：--need 是 pack_results.sh 用过的档位，与 --summary-only / --require-pae 等价
    if a.need == "summary":
        a.summary_only = True
    elif a.need == "ipsae":
        a.require_pae = True

    engine_keys = sorted({r["engine_key"] for r in rows})
    # 各引擎按自己的输出布局扫描同一解包根：作业名全局唯一，按 (作业名, seed) 归属不会串引擎
    engines = {ekey: scn.engine(ekey) for ekey in engine_keys}
    recs_by_engine: Dict[str, List[Dict[str, Any]]] = {}
    unparseable: Set[str] = set()
    for ekey in engine_keys:
        engine = engines[ekey]
        recs_by_engine[ekey] = R.scan_records(root, engine, sample=SAMPLE)
        sglob = (engine.get("results") or {}).get("summary_glob", "*summary_confidence*.json")
        for f in glob.glob(os.path.join(root, "**", sglob), recursive=True):
            if _pair_of(f, engines) is None:
                continue  # 不符合任何已声明布局的文件不是结果文件（如旁混的汇总 CSV）
            try:
                json.load(open(f, encoding="utf-8"))
            except Exception:  # noqa: BLE001  (OSError / JSONDecodeError / UnicodeDecodeError 都是空壳)
                unparseable.add(os.path.abspath(f))

    # 需要 PAE 的依据**逐清单行**判定：同一引擎 × 体系下，补种子 / 阈值边界 / 多批次合并会让各行的
    # pae_required 不同——不能按 (引擎, 体系) 缓存后套给所有行
    ipsae_on: Dict[Tuple[str, str], bool] = {}
    pae_flags: Set[str] = set()
    expected: Dict[Tag, List[str]] = {}  # 五元组去重：同名同 seed 的历史复跑在清单里有多行，包里只需一份
    asm_of_tag: Dict[Tag, str] = {}
    for r in rows:
        ekey = r["engine_key"]
        asm = r.get("assembly") or scn.protocol(r["protocol"]).get("assembly", "binary")
        if (ekey, asm) not in ipsae_on:
            d, rv = labeling.ipsae_lines(scn, {}, engine_key=ekey, assembly=asm)
            ipsae_on[(ekey, asm)] = d is not None or rv is not None
        why: List[str] = []
        if r.get("pae_required"):
            why.append("清单行 pae_required")
            if r.get("pae_run_flag"):
                pae_flags.add(str(r["pae_run_flag"]))
        if ipsae_on[(ekey, asm)]:
            why.append(f"场景 ipSAE 线 {ekey}×{asm}")
        if a.require_pae:
            why.append("--require-pae")
        if r["reused"]:
            continue  # 历史复用：文件在原位，不要求随包
        tag = (ekey, r["protocol"], r["job_name"], r["seed"], SAMPLE)
        asm_of_tag[tag] = asm     # 必需链核对按本行所属体系取（二元 / 三元链集不同）
        exp = expected.setdefault(tag, [])
        for w in why:
            if w not in exp:
                exp.append(w)

    missing, no_struct, bad_struct, no_pae, pae_dim, pae_atoms, bad_reading, multiple, conflicts = \
        [], [], [], [], [], [], [], [], []
    # 体系 → 必需链集合（binder / target / 其它角色全部声明链）：CIF 里缺任何一条，下游按链对取读数就会失败
    roles_by_asm: Dict[str, Set[str]] = {}
    for _asm_name in {asm_of_tag[t] for t in expected}:
        try:
            roles_by_asm[_asm_name] = {c["id"] for c in scn.assembly(_asm_name)["chains"]}
        except Exception:  # noqa: BLE001  体系未声明（validate 本应拦）→ 不做链核对，不因此误报
            roles_by_asm[_asm_name] = set()
    claimed: Dict[str, Tag] = {}  # 每份物理结果只认领一次：summary 绝对路径 → 认领它的五元组
    n_ok = 0
    for tag, why in expected.items():
        ekey, _, job, seed, _ = tag
        cands = [x for x in recs_by_engine[ekey] if (x["job"], x["seed"]) == (job, seed)]
        free = [x for x in cands if os.path.abspath(x["summary_path"]) not in claimed]
        if not cands:
            missing.append(tag)
            continue
        if not free:
            # 同名同 seed 的结果已被清单里另一行（另一协议 / 引擎）认领——物理上只有一份，两边都说通过是不成立的
            owner = claimed[os.path.abspath(cands[0]["summary_path"])]
            conflicts.append({"tag": list(tag), "claimed_by": list(owner),
                              "path": os.path.abspath(cands[0]["summary_path"])})
            continue
        matched_paths = [os.path.abspath(x["summary_path"]) for x in free]
        claimed.update({p: tag for p in matched_paths})
        if len(cands) > 1:
            multiple.append((tag, [x["summary_path"] for x in cands]))
        rec = free[0]
        bad = False
        facts: Optional[Dict[str, Any]] = None
        st = rec.get("structure")
        if not a.summary_only:
            if not st:
                no_struct.append(tag)
                bad = True
            else:
                facts = _structure_facts(st)
                if facts is None:
                    bad_struct.append({"tag": list(tag), "structure": st, "why": "解析失败 / 零残基"})
                    bad = True
                else:
                    # 必需链（v0.9.31 P1）：体系声明的 binder / target 链必须在结构里——
                    # 链 id 错位 / 缺链的 CIF 能过解析与 token 计数，到 ipSAE（按链对取读数）才报「链对不在主表」
                    asm_name = asm_of_tag.get(tag)
                    need_chains = roles_by_asm.get(asm_name) if asm_name else None
                    if need_chains and not need_chains <= facts["chains"]:
                        bad_struct.append({"tag": list(tag), "structure": st,
                                           "why": f"缺必需链 {sorted(need_chains - facts['chains'])}"
                                                  f"（体系 {asm_name} 需要 {sorted(need_chains)}，结构里有 {sorted(facts['chains'])}）"})
                        bad = True
        fd = rec.get("full_data")
        pf = None
        if fd is not None and identity._pae_matrix_ok(fd):
            pf = _pae_facts(fd)
        if why and (fd is None or pf is None):
            no_pae.append((tag, why))
            bad = True
        elif pf is not None and facts is not None:
            # 维度 / 原子数组核对**不受「要不要 PAE」门控**（v0.9.31 P2）：包里既然带了 full_data，
            # 错维度就不能静默通过——清单 / 场景没要求 PAE 时它只是「不该出现在包里的坏文件」，照样点名
            if pf["matrix"] != (facts["tokens"], facts["tokens"]):
                pae_dim.append({"tag": list(tag), "pae": fd, "matrix": pf["matrix"], "tokens": facts["tokens"]})
                bad = True
            elif pf["n_atoms"] is not None and pf["n_atoms"] != facts["atoms"]:
                # atom_plddt 截短 / 多出：官方 ipsae.py 按原子逐个读 pLDDT，长度对不上直接报错
                pae_atoms.append({"tag": list(tag), "pae": fd, "n_atoms": pf["n_atoms"], "structure_atoms": facts["atoms"]})
                bad = True
        elif pf is not None and why and facts is None:
            # 要 PAE、方阵合法、但结构不可用：维度无从核对——结构问题已计，不重复计
            pass
        try:
            identity.finite(rec.get("iptm"), "iptm")
        except ValueError:
            bad_reading.append(tag)
            bad = True
        if not bad:
            n_ok += 1

    all_pairs = {(r["job_name"], r["seed"]) for r in rows}
    # 额外 = 包里有、清单里没有。历史复用行(reused=True)的文件随包出现属合法, 不算额外
    extra = set(os.path.abspath(x["summary_path"])
                for recs in recs_by_engine.values() for x in recs
                if os.path.abspath(x["summary_path"]) not in claimed and (x["job"], x["seed"]) not in all_pairs)
    # 不可解析的空壳：能对应到清单作业的按「缺失」计(上面已计), 对应不到任何清单作业的是包里的异物 → 额外
    for f in sorted(unparseable):
        pr = _pair_of(f, engines)
        if pr is None or pr not in all_pairs:
            extra.add(f)
    extra = sorted(extra)
    n_reused = sum(1 for r in rows if r["reused"])

    passed = not (missing or no_struct or bad_struct or no_pae or pae_dim or pae_atoms or bad_reading
                  or multiple or conflicts) and (not extra or a.allow_extra)
    all_reused = bool(rows) and not expected          # 非空清单但全部 reused=True：包里没有需要验收的新结果
    # 实际执行的检查（v0.9.31 P2）：让「验收通过」可被追问——哪些查了、哪些按档位跳过了
    checks_executed = ["summary 配对", "summary 可解析", "iptm 有限", "每份结果只认领一次"]
    if not a.summary_only:
        checks_executed.append("结构存在")
        checks_executed.append("结构可解析（token > 0）")
        if any(roles_by_asm.get(asm_of_tag[t]) for t in expected):
            checks_executed.append("必需链齐全（体系声明的全部链）")
    if any(fd is not None for recs in recs_by_engine.values() for x in recs for fd in [x.get("full_data")]):
        checks_executed.append("PAE 方阵合法 + 维度 = token 数（只要包里带了 full_data 就查）")
        checks_executed.append("atom_plddt 长度 = 结构原子数")
    if any(w for w in expected.values()):
        checks_executed.append("必需 PAE 存在（清单行 pae_required / 场景 ipSAE 线 / --require-pae / --need ipsae）")
    skipped = []
    if a.summary_only:
        skipped += ["结构存在 / 解析 / 必需链", "PAE 维度 / 原子数组"]
    if not any(w for w in expected.values()):
        skipped.append("必需 PAE 存在（无任何依据要求 PAE——只做 ipTM 汇总的批次属预期）")
    if a.json:
        print(json.dumps({"passed": passed, "root": os.path.abspath(root), "engines": engine_keys,
                          "need": a.need, "n_new": len(expected), "n_reused": n_reused, "n_ok": n_ok,
                          "all_reused": all_reused,
                          "missing": missing, "no_structure": no_struct, "bad_structure": bad_struct,
                          "no_pae": no_pae, "pae_dim_mismatch": pae_dim, "pae_atoms_mismatch": pae_atoms,
                          "conflicts": conflicts,
                          "bad_reading": bad_reading, "multiple": multiple, "extra": extra,
                          "checks_executed": checks_executed, "checks_skipped": skipped,
                          "unparseable": sorted(unparseable)}, ensure_ascii=False, indent=1))
    else:
        print(f"验收 {root}")
        print(f"  清单 {len(rows)} 行（新提交 {len(expected)} / 历史复用 {n_reused}）| 引擎 {engine_keys}"
              f" | 逐项配对齐全 {n_ok}/{len(expected)}（sample {SAMPLE}"
              + ("，精简包：跳过结构 / PAE 维度" if a.summary_only else "，结构解析 + PAE 维度已核对") + "）"
              + (f" | 档位 {a.need}" if a.need else ""))
        if all_reused:
            print("  ℹ️ 全部为历史复用（reused=True）：包里没有需要验收的新结果——通过只代表「无夹带」，"
                  "不代表历史结果本身可用（它们在原位、按登记路径核验）")
        for title, items in (("缺失", missing), ("缺结构", no_struct), ("缺 PAE", no_pae),
                             ("读数缺失", bad_reading), ("多条结果", multiple), ("额外", extra)):
            if items:
                print(f"  [{title}] {len(items)} 项:")
                for it in items[:12]:
                    print(f"      {it}")
                if len(items) > 12:
                    print(f"      …另 {len(items) - 12} 项（--json 看全量）")
        if bad_struct:
            print(f"  [结构不可用] {len(bad_struct)} 项（CIF 在但解析失败 / 零残基 / 缺必需链——到下游才炸）:")
            for it in bad_struct[:12]:
                print(f"      {it['tag']} ← {it['structure']}（{it.get('why', '解析失败')}）")
        if pae_dim:
            print(f"  [PAE 维度不符] {len(pae_dim)} 项（方阵合法但维度 ≠ 结构 token 数——ipSAE 必炸）:")
            for it in pae_dim[:12]:
                print(f"      {it['tag']} ← {it['pae']}（矩阵 {it['matrix'][0]}×{it['matrix'][1]}, 结构 {it['tokens']} token）")
        if pae_atoms:
            print(f"  [PAE 原子数组不符] {len(pae_atoms)} 项（atom_plddt 长度 ≠ 结构原子数——官方 ipsae.py 逐原子读取必报错）:")
            for it in pae_atoms[:12]:
                print(f"      {it['tag']} ← {it['pae']}（数组 {it['n_atoms']}，结构 {it['structure_atoms']} 原子）")
        if conflicts:
            print(f"  [归属冲突] {len(conflicts)} 项（同一结果被清单里两行认领——合并历史清单的歧义）:")
            for it in conflicts[:12]:
                print(f"      {tuple(it['tag'])} ← 已被 {tuple(it['claimed_by'])} 认领: {it['path']}")
        if unparseable:
            print(f"  [不可解析的 summary] {len(unparseable)} 份（空壳；对应作业按缺失计）:")
            for p in sorted(unparseable)[:6]:
                print(f"      {p}")
        if extra and a.allow_extra:
            print("  （--allow-extra：额外结果已列出，不阻断）")
        if no_pae:
            print("  需要 PAE 的依据: " + "；".join(sorted({w for _, why in no_pae for w in why})))
        print("  实际执行的检查: " + " / ".join(checks_executed))
        if skipped:
            print("  按档位 / 依据跳过的检查: " + " / ".join(skipped)
                  + ("（--need 与 pack_results.sh 的档位一致时属预期）" if a.need else ""))
        print("  结论: " + ("通过" if passed else "不通过"))
        if passed:
            print("  下一步: pdd.py cache --scenario … --requests <提交清单> 登记（登记级核验仍由 cache 执行）；"
                  "全绿后才能清理远端原件（§2.7）")
        elif conflicts:
            print("  提示: 归属冲突未解决前不要登记 / 清理——确认同名同 seed 是否真的对应两个协议或引擎；"
                  "标准 schedule 的作业名唯一，冲突多出在合并历史清单")
        elif missing or no_pae:
            print("  提示: 缺 PAE 的结果无法事后补算——确认运行端带了 PAE 开关"
                  + (f"（{' / '.join(sorted(pae_flags))}）" if pae_flags and no_pae else "")
                  + "后重跑这些作业；只做 ipTM 汇总才可用不含 full_data 的精简包")
        elif bad_struct or pae_dim or pae_atoms:
            print("  提示: 结构 / PAE 存在但不可用——这类文件哈希核对必然通过，属于引擎端写出问题"
                  "（缺必需链也可能是体系声明与引擎链 id 不一致）；确认运行命令 / 链 id 约定与引擎版本后重跑对应作业")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
