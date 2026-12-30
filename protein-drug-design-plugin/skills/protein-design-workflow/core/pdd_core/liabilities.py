"""序列 liabilities 预扫（零 GPU）— 候选进湿实验 / 精修前的可开发性硬门与注记。

为什么进核心（2026-12-28，一次 GPCR 激动剂 binder 战役的 P6 复盘）：
  同一套「糖基化基序 / 游离 Cys 硬剔除 + 脱酰胺 / 异构 / 氧化注记 + pI」扫描在两个战役里各写了一份项目脚本
  （一份按共同 WT 算「新增」，一份因候选彼此独立只能全序列计数），判据集相同、输入输出各异，靠人工适配。
  这里把它收编成**配置驱动**的一个入口：参考模式、硬剔除规则、注记基序全部写在场景 `liabilities:` 段，
  Cys 口径复用 `scaffold.qc.expected_cys_count` / `free_cys_allowed`（与几何层结构 Cys 核对同源），核心不含场景 token。

判定：
  hard_remove（默认两项，可配置关闭）：
    glycosylation  N-X-S/T（X≠P）糖基化基序；reference=wt 时只算**相对 WT 新增**（同位置 WT 已有的不算）
    cys_count      Cys 数 ≠ scaffold.qc.expected_cys_count：少于 = 二硫残缺 → REMOVE；多于 = 游离 Cys，
                   free_cys_allowed=false → REMOVE，true → 只注记；expected 未设 → 该规则不评估（明确写出）
  note_motifs（注记级，不剔除）：NG / NS 脱酰胺、DG / DS 异构、oxMW 氧化位点、DP 断裂基序、polybasic（连续 ≥k 个 K/R/H）
  pI / MW：Biopython 可用时计算；`pi_range` 给了则越界只注记。
  reference：none = 全序列计数（彼此独立的候选、无共同 WT）；wt = 与 WT 等长的点突变变体，只报新增（不等长直接报错，
  不做比对猜测）。

输出：liabilities.csv（逐候选）+ pass_candidates.csv（PASS 子集，候选 CSV 原列保留，可直接喂 schedule / wetlab-pkg）
      + summary.txt + liabilities.json（配置与计数，供追溯）。
"""
from __future__ import annotations

import csv
import json
import os
from typing import Any, Dict, List, Optional, Tuple

from .seqio import check_protein, read_candidates_rows, read_fasta
from .scenario import Scenario

HARD_RULES = ("glycosylation", "cys_count")
NOTE_MOTIFS = ("NG", "NS", "DG", "DS", "oxMW", "DP", "polybasic")
Dipeptide = Tuple[str, str]
_NOTE_DIPEPTIDES: Dict[str, Dipeptide] = {"NG": ("N", "G"), "NS": ("N", "S"), "DG": ("D", "G"),
                                          "DS": ("D", "S"), "DP": ("D", "P")}
FIELDS = ("id", "verdict", "remove_cause", "length", "n_cys", "cys_expected", "glyco", "ng", "ns", "dg", "ds",
          "dp", "ox_mw", "polybasic", "pI", "MW_kDa", "notes")


def glyco_sites(seq: str) -> List[Tuple[int, str]]:
    """N-X-S/T（X≠P）→ [(1-based 位置, 三肽)]"""
    return [(i + 1, seq[i:i + 3]) for i in range(len(seq) - 2)
            if seq[i] == "N" and seq[i + 1] != "P" and seq[i + 2] in "ST"]


def dipeptide_sites(seq: str, a: str, b: str) -> List[int]:
    return [i + 1 for i in range(len(seq) - 1) if seq[i] == a and seq[i + 1] == b]


def polybasic_sites(seq: str, k: int = 5, chars: str = "KRH") -> List[Tuple[int, str]]:
    allowed = set(chars)
    return [(i + 1, seq[i:i + k]) for i in range(len(seq) - k + 1)
            if all(c in allowed for c in seq[i:i + k])]


def config(scn: Scenario) -> Dict[str, Any]:
    """场景 `liabilities:` 段 + 默认值（核心不含场景 token；口径全部来自配置）。"""
    raw = scn.get("liabilities", default={}) or {}
    hard = list(raw.get("hard_remove") or HARD_RULES)
    notes = list(raw.get("note_motifs") or NOTE_MOTIFS)
    return {
        "reference": raw.get("reference", "none"),
        "wt_sequence": raw.get("wt_sequence"),
        "wt_fasta": raw.get("wt_fasta"),
        "hard_remove": [h for h in HARD_RULES if h in hard],
        "note_motifs": [m for m in NOTE_MOTIFS if m in notes],
        "polybasic_window": int(raw.get("polybasic_window", 5)),
        "polybasic_chars": str(raw.get("polybasic_chars", "KRH")),
        "pi_range": raw.get("pi_range"),
        "note": raw.get("note", ""),
    }


def load_wt(scn: Scenario, cfg: Dict[str, Any]) -> Optional[str]:
    """WT 参考序列：wt_sequence 直给或 wt_fasta（场景相对路径）首条；不设则 None。"""
    seq, fa = cfg.get("wt_sequence"), cfg.get("wt_fasta")
    if seq and fa:
        raise ValueError("liabilities.wt_sequence 与 liabilities.wt_fasta 只能给一个")
    if seq:
        return check_protein(seq, "liabilities.wt_sequence")
    if fa:
        recs = read_fasta(scn.abspath(fa))
        if not recs:
            raise ValueError(f"liabilities.wt_fasta 没有记录: {scn.abspath(fa)}")
        return check_protein(recs[0][1], os.path.basename(fa))
    return None


def _pi_mw(seq: str) -> Tuple[Optional[float], Optional[float], Optional[str]]:
    try:
        from Bio.SeqUtils.ProtParam import ProteinAnalysis  # type: ignore
    except Exception as e:  # noqa: BLE001  (ImportError 等)
        return None, None, f"pI/MW 未计算（缺 biopython：{type(e).__name__}）"
    pa = ProteinAnalysis(seq)
    return pa.isoelectric_point(), pa.molecular_weight() / 1000.0, None


def scan_sequence(seq: str, cfg: Dict[str, Any], *, wt: Optional[str], cys_expected: Optional[int],
                  free_cys_allowed: bool) -> Dict[str, Any]:
    """单条序列的判定（纯函数，便于自检与外部复用）。"""
    hard = cfg["hard_remove"]
    motifs = cfg["note_motifs"]
    k = cfg["polybasic_window"]
    removes: List[str] = []
    notes: List[str] = []

    all_gly = glyco_sites(seq)
    if wt is not None:
        wt_pos = {p for p, _ in glyco_sites(wt)}
        new_gly = [(p, m) for p, m in all_gly if p not in wt_pos]
    else:
        new_gly = all_gly
    if "glycosylation" in hard and new_gly:
        removes.append("glyco@" + ",".join(f"{p}{m}" for p, m in new_gly))
    if len(all_gly) > len(new_gly):
        notes.append("glyco_in_wt@" + ",".join(f"{p}{m}" for p, m in all_gly if (p, m) not in new_gly))

    n_cys = seq.count("C")
    cys_evaluated = "cys_count" in hard and cys_expected is not None
    if "cys_count" in hard and cys_expected is None:
        notes.append("cys_rule_not_evaluated(expected_cys_count 未设)")
    elif cys_evaluated:
        if n_cys < int(cys_expected):
            removes.append(f"cys{n_cys}<expected{cys_expected}")
        elif n_cys > int(cys_expected):
            if free_cys_allowed:
                notes.append(f"extra_cys{n_cys}>expected{cys_expected}")
            else:
                removes.append(f"cys{n_cys}>expected{cys_expected}(free)")

    cols: Dict[str, str] = {"ng": "", "ns": "", "dg": "", "ds": "", "dp": "", "ox_mw": "", "polybasic": ""}
    for tag in ("NG", "NS", "DG", "DS", "DP"):
        if tag not in motifs:
            continue
        a, b = _NOTE_DIPEPTIDES[tag]
        pos = dipeptide_sites(seq, a, b)
        if wt is not None:
            pos = [p for p in pos if not (p - 1 < len(wt) and wt[p - 1:p + 1] == seq[p - 1:p + 1])]
        key = tag.lower()
        if pos:
            cols[key] = ",".join(str(p) for p in pos)
            notes.append(f"{tag}@{pos}")
    if "oxMW" in motifs:
        ox = [i + 1 for i, c in enumerate(seq) if c in "MW"]
        if wt is not None:
            ox = [p for p in ox if not (p - 1 < len(wt) and wt[p - 1] in "MW")]
        if ox:
            cols["ox_mw"] = ",".join(str(p) for p in ox)
            notes.append(f"oxMW@{ox}")
    if "polybasic" in motifs:
        pb = polybasic_sites(seq, k, chars=cfg.get("polybasic_chars", "KRH"))
        if pb:
            cols["polybasic"] = ",".join(f"{p}{w}" for p, w in pb)
            notes.append(f"polybasic@{pb[:3]}")

    pi, mw, why = _pi_mw(seq)
    if why:
        notes.append(why)
    rng = cfg.get("pi_range")
    if pi is not None and rng:
        lo, hi = float(rng[0]), float(rng[1])
        if not (lo <= pi <= hi):
            notes.append(f"pI_out_of_range[{lo},{hi}]")
    return {"verdict": "REMOVE" if removes else "PASS",
            "remove_cause": ";".join(removes), "length": len(seq), "n_cys": n_cys,
            "cys_expected": "" if cys_expected is None else int(cys_expected),
            "glyco": ";".join(f"{p}{m}" for p, m in new_gly),
            **cols,
            "pI": "" if pi is None else round(pi, 2), "MW_kDa": "" if mw is None else round(mw, 1),
            "notes": "|".join(notes),
            "_cys_evaluated": cys_evaluated}


def scan(scn: Scenario, candidates: List[Dict[str, str]], *, reference: Optional[str] = None,
         wt_sequence: Optional[str] = None) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """候选列表 → (逐候选行, 汇总)。candidates 来自 seqio.read_candidates_rows（保留原列）。

    reference / wt_sequence 为命令行覆盖：只改本次用的配置副本，**不改场景对象**（同一场景可连续以不同口径复核）。
    """
    cfg = config(scn)
    if reference:
        if reference not in ("none", "wt"):
            raise ValueError(f"--reference 只能是 none 或 wt（实际 {reference!r}）")
        cfg["reference"] = reference
    if wt_sequence:
        cfg["wt_sequence"] = wt_sequence
        cfg["wt_fasta"] = None
    if cfg["reference"] not in ("none", "wt"):
        raise ValueError(f"liabilities.reference 只能是 none 或 wt（实际 {cfg['reference']!r}）")
    wt = load_wt(scn, cfg)
    if cfg["reference"] == "wt" and wt is None:
        raise ValueError("liabilities.reference=wt 需要 liabilities.wt_sequence 或 liabilities.wt_fasta")
    if cfg["reference"] == "none":
        wt = None
    cys_expected = scn.get("scaffold", "qc", "expected_cys_count", default=None)
    free_cys_allowed = bool(scn.get("scaffold", "qc", "free_cys_allowed", default=False))
    rows: List[Dict[str, Any]] = []
    for cand in candidates:
        seq = check_protein(cand["sequence"], cand["id"])
        if wt is not None and len(seq) != len(wt):
            raise ValueError(f"候选 {cand['id']!r} 长度 {len(seq)} ≠ WT 长度 {len(wt)}：reference=wt 只用于与 WT 等长的"
                             "点突变变体（按位置比对）；彼此独立 / 长度不同的候选请用 reference: none")
        r = scan_sequence(seq, cfg, wt=wt, cys_expected=cys_expected, free_cys_allowed=free_cys_allowed)
        cys_evaluated = r.pop("_cys_evaluated")
        rows.append({"id": cand["id"], **r, "_cys_evaluated": cys_evaluated, "_cand": cand})
    n_pass = sum(1 for r in rows if r["verdict"] == "PASS")
    skipped = []
    if "cys_count" not in cfg["hard_remove"]:
        skipped.append("cys_count(配置关闭)")
    elif cys_expected is None:
        skipped.append("cys_count(scaffold.qc.expected_cys_count 未设)")
    if "glycosylation" not in cfg["hard_remove"]:
        skipped.append("glycosylation(配置关闭)")
    pi_ok = any(r["pI"] != "" for r in rows)
    summary = {"scenario": scn.data.get("id"), "n": len(rows), "n_pass": n_pass, "n_remove": len(rows) - n_pass,
               "reference": cfg["reference"], "wt_length": len(wt) if wt else None,
               "hard_remove": cfg["hard_remove"], "rules_not_evaluated": skipped,
               "cys_expected": cys_expected, "free_cys_allowed": free_cys_allowed,
               "note_motifs": cfg["note_motifs"], "pi_computed": pi_ok,
               "n_noted": sum(1 for r in rows if r["notes"]),
               "removed": {r["id"]: r["remove_cause"] for r in rows if r["verdict"] == "REMOVE"}}
    return rows, summary


def write_csv(path: str, rows: List[Dict[str, Any]]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(FIELDS), extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def write_pass_csv(path: str, rows: List[Dict[str, Any]]) -> int:
    """PASS 子集按候选 CSV 原列回写（id / sequence 在前，其余原列保留），可直接作为下游输入。"""
    passed = [r for r in rows if r["verdict"] == "PASS"]
    fields: List[str] = ["id", "sequence"]
    for r in passed:
        for k in r["_cand"]:
            if k not in fields:
                fields.append(k)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        for r in passed:
            w.writerow({**r["_cand"], "id": r["id"]})
    return len(passed)


def write_summary(out_dir: str, rows: List[Dict[str, Any]], summary: Dict[str, Any]) -> str:
    if os.path.exists(out_dir):
        raise ValueError(f"输出目录已存在: {out_dir}——liabilities 结果不覆盖旧目录（下游可能已引用 pass_candidates.csv），请换新目录")
    os.makedirs(out_dir)
    write_csv(os.path.join(out_dir, "liabilities.csv"), rows)
    summary["n_pass_written"] = write_pass_csv(os.path.join(out_dir, "pass_candidates.csv"), rows)
    with open(os.path.join(out_dir, "liabilities.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    lines = [f"scenario={summary['scenario']} reference={summary['reference']} n={summary['n']} "
             f"pass={summary['n_pass']} remove={summary['n_remove']} noted={summary['n_noted']}",
             f"hard_remove={summary['hard_remove']} cys_expected={summary['cys_expected']} "
             f"free_cys_allowed={summary['free_cys_allowed']}",
             f"rules_not_evaluated={summary['rules_not_evaluated'] or 'none'} "
             f"pi_computed={summary['pi_computed']}"]
    for r in rows:
        lines.append(f"  {r['id']}: {r['verdict']} len={r['length']} cys={r['n_cys']} pI={r['pI'] or 'NA'} "
                     f"cause={r['remove_cause'] or '-'} notes={r['notes'] or '-'}")
    txt = "\n".join(lines)
    with open(os.path.join(out_dir, "summary.txt"), "w", encoding="utf-8") as fh:
        fh.write(txt + "\n")
    return txt


def run(scn: Scenario, candidates_path: str, out_dir: str, *,
        reference: Optional[str] = None, wt_sequence: Optional[str] = None) -> Dict[str, Any]:
    """CLI 入口：读候选 → 扫描 → 落盘。reference / wt_sequence 为命令行覆盖（不改场景对象）。"""
    cands = read_candidates_rows(candidates_path)
    rows, summary = scan(scn, cands, reference=reference, wt_sequence=wt_sequence)
    txt = write_summary(out_dir, rows, summary)
    summary["summary_text"] = txt
    return summary
