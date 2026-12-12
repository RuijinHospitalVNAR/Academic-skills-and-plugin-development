#!/usr/bin/env python3
"""accept_check — 回传包验收：按 evaluation.jsonl 逐项匹配，列出缺失 / 额外 / 缺结构 / 缺 PAE。

`cache --requests` 登记被拒时只告诉你"少了哪几份"; 本脚本在登记**之前**给出逐项体检——它是 cache 的
前置检查, **不替代** cache(cache 仍做 summary 哈希、PAE 方阵的登记级核验与指纹归属)。

用法:
  python3 accept_check.py --scenario <scenarios/<id>/> --requests evaluation.jsonl [--requests ...] \\
      --root <本地解包根> [--summary-only] [--require-pae] [--allow-extra] [--set NAME=VALUE ...] [--json]

判定口径(与 protein-design-workflow 核心一致):
  * 期望(新结果) = 清单里 reused=False 的行, 按 **引擎 × 协议 × 作业名 × seed × sample** 五元组逐项匹配
    (协议是 seeds × sample 1, 只验 sample 0); 历史复用行(reused=True)的文件在原位, 不要求出现在回传包里
    (随包出现合法, 不算额外)。两类文件(cif / summary)总数相等**不等于**配对正确——必须逐项匹配
    (自适应补种子、历史复用会让各作业的预期 seed 数不同)。
  * 缺失     = 期望里有、包里没有(含 summary 存在但不可解析的空壳——扫描层视同不存在)
  * 额外     = 包里有、清单里没有(疑似混入别的批次) → 默认不通过, --allow-extra 放行
  * 缺结构   = summary 在但同一样本编号的 CIF 不在(核心不拿别的样本顶替);
               精简包(只做 ipTM 汇总, pack_results.sh 的 summary 档)加 --summary-only 免验结构
  * 缺 PAE   = 需要 PAE 而配对的 full_data 缺失或不是有效方阵。**逐清单行**判定, 依据(任一):
               ① 清单行 pae_required=true(schedule 按引擎 pae_required_min_seeds 标注)
               ② 场景 gates.s05.ipsae 对该引擎 × 体系设了线(ipSAE 第二轴)
               ③ --require-pae(下游还要做需要 PAE 的其它分析)
               运行端没带 pae_run_flag 时产物里根本没有 full_data——已有结果无法事后补算, 只能重跑
  * 多条结果 = 同一(作业, seed) 在包里有多份(重复打包或混入别的批次)
  * 不可解析 = 形似 summary 但 JSON 读不了的文件(崩溃留下的空壳)
退出码: 0 通过 / 1 不通过 / 2 输入或环境错误。
依赖: 同插件 protein-design-workflow/core(布局解析、PAE 方阵校验、ipSAE 线解析), 须 ≥ v0.9.17。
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
    ap = argparse.ArgumentParser(description="回传包验收：按清单逐项匹配，列缺失 / 额外 / 缺结构 / 缺 PAE")
    ap.add_argument("--scenario", required=True)
    ap.add_argument("--requests", action="append", required=True, help="evaluation.jsonl（可重复）")
    ap.add_argument("--root", required=True, help="本地解包根目录")
    ap.add_argument("--summary-only", action="store_true",
                    help="精简包（只做 ipTM 汇总）：不要求结构文件；PAE 仍按清单行 / 场景线判定")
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
        exp = expected.setdefault(tag, [])
        for w in why:
            if w not in exp:
                exp.append(w)

    missing, no_struct, no_pae, bad_reading, multiple = [], [], [], [], []
    matched: Set[str] = set()
    n_ok = 0
    for tag, why in expected.items():
        ekey, _, job, seed, _ = tag
        cands = [x for x in recs_by_engine[ekey] if (x["job"], x["seed"]) == (job, seed)]
        if not cands:
            missing.append(tag)
            continue
        matched.update(os.path.abspath(x["summary_path"]) for x in cands)
        if len(cands) > 1:
            multiple.append((tag, [x["summary_path"] for x in cands]))
        rec = cands[0]
        bad = False
        if not a.summary_only and not rec.get("structure"):
            no_struct.append(tag)
            bad = True
        if why:
            fd = rec.get("full_data")
            if fd is None or not identity._pae_matrix_ok(fd):
                no_pae.append((tag, why))
                bad = True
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
                if os.path.abspath(x["summary_path"]) not in matched and (x["job"], x["seed"]) not in all_pairs)
    # 不可解析的空壳：能对应到清单作业的按「缺失」计(上面已计), 对应不到任何清单作业的是包里的异物 → 额外
    for f in sorted(unparseable):
        pr = _pair_of(f, engines)
        if pr is None or pr not in all_pairs:
            extra.add(f)
    extra = sorted(extra)
    n_reused = sum(1 for r in rows if r["reused"])

    passed = not (missing or no_struct or no_pae or bad_reading or multiple) and (not extra or a.allow_extra)
    if a.json:
        print(json.dumps({"passed": passed, "root": os.path.abspath(root), "engines": engine_keys,
                          "n_new": len(expected), "n_reused": n_reused, "n_ok": n_ok,
                          "missing": missing, "no_structure": no_struct, "no_pae": no_pae,
                          "bad_reading": bad_reading, "multiple": multiple, "extra": extra,
                          "unparseable": sorted(unparseable)}, ensure_ascii=False, indent=1))
    else:
        print(f"验收 {root}")
        print(f"  清单 {len(rows)} 行（新提交 {len(expected)} / 历史复用 {n_reused}）| 引擎 {engine_keys}"
              f" | 逐项配对齐全 {n_ok}/{len(expected)}（sample {SAMPLE}）")
        for title, items in (("缺失", missing), ("缺结构", no_struct), ("缺 PAE", no_pae),
                             ("读数缺失", bad_reading), ("多条结果", multiple), ("额外", extra)):
            if items:
                print(f"  [{title}] {len(items)} 项:")
                for it in items[:12]:
                    print(f"      {it}")
                if len(items) > 12:
                    print(f"      …另 {len(items) - 12} 项（--json 看全量）")
        if unparseable:
            print(f"  [不可解析的 summary] {len(unparseable)} 份（空壳；对应作业按缺失计）:")
            for p in sorted(unparseable)[:6]:
                print(f"      {p}")
        if extra and a.allow_extra:
            print("  （--allow-extra：额外结果已列出，不阻断）")
        if no_pae:
            print("  需要 PAE 的依据: " + "；".join(sorted({w for _, why in no_pae for w in why})))
        print("  结论: " + ("通过" if passed else "不通过"))
        if passed:
            print("  下一步: pdd.py cache --scenario … --requests <提交清单> 登记（登记级核验仍由 cache 执行）")
        elif missing or no_pae:
            print("  提示: 缺 PAE 的结果无法事后补算——确认运行端带了 PAE 开关"
                  + (f"（{' / '.join(sorted(pae_flags))}）" if pae_flags and no_pae else "")
                  + "后重跑这些作业；只做 ipTM 汇总才可用不含 full_data 的精简包")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
