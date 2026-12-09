"""report — markdown 报告渲染（校准 / 几何 / 候选池）。只渲染数据，不含场景特定措辞。"""
from __future__ import annotations

import json
from typing import Any, Dict, List

from .scenario import Scenario


def _table(header: List[str], rows: List[List[Any]]) -> List[str]:
    out = ["| " + " | ".join(str(h) for h in header) + " |",
           "|" + "|".join("---" for _ in header) + "|"]
    for r in rows:
        out.append("| " + " | ".join("" if v is None else str(v) for v in r) + " |")
    return out


def calibration_report(scn: Scenario, thr: Dict[str, Any], path: str) -> None:
    S = thr["background"]["pooled"]
    T = thr["thresholds"]
    C = thr["controls"]
    proto = thr["protocol"]
    L: List[str] = [
        f"# {thr['target']} 靶点校准面板报告（{thr['engine']}；{thr['date']}）", "",
        f"场景: `{thr['scenario']}` | 协议 `{proto['name']}`: "
        + (f"seeds {proto['seeds']}" if proto.get("seeds") else "随机 seed 协议（不按 seed 过滤）")
        + f" × sample {proto['samples']}，模板 {proto['templates']}，读数 {proto['metric']}。", "",
        "## 对照", "",
    ]
    L += _table(["对照", "角色", "seeds 来源", "找到/期望", "中位", "范围"],
                [[f"{c.get('label') or n}（{n}）", c["role"], c.get("seed_source", "-"),
                  f"{c['n_seeds_found']}/{len(c['seeds_expected']) if c.get('seeds_expected') else '不限'}",
                  c["median"], f"{c['min']}–{c['max']}"] for n, c in C.items()])
    L += ["", "## 候选库背景", ""]
    L += _table(["层", "n", "中位", "P40", "P50", "P60", "P75", "P80", "P85", "P90", "<弃置线", "复核带", "≥复核线"],
                [[k, s.get("n"), s.get("median"), s.get("p40"), s.get("p50"), s.get("p60"), s.get("p75"),
                  s.get("p80"), s.get("p85"), s.get("p90"),
                  _pct(thr["background"]["strata_pass_rates"][k]["below_discard"]),
                  _pct(thr["background"]["strata_pass_rates"][k]["review_band"]),
                  _pct(thr["background"]["strata_pass_rates"][k]["pass"])]
                 for k, s in thr["background"]["strata"].items()])
    L.append(f"| **合并（主背景）** | **{S['n']}** | **{S['median']}** | {S['p40']} | {S['p50']} | {S['p60']} | "
             f"{S['p75']} | {S['p80']} | {S['p85']} | {S['p90']} | | | |")
    sd = thr["background"].get("seed_sd_median")
    seeds = thr["protocol"].get("seeds")
    if sd:
        if seeds:
            n = len(seeds)
            L += ["", f"设计内 seed 间 SD 中位: {sd}（{n} seeds 中位的标准误 ≈ 1.2533·SD/√{n} ≈ "
                      f"{round(1.2533 * sd / n ** 0.5, 3)}）"]
        else:
            L += ["", f"设计内 seed 间 SD 中位: {sd}（随机 seed 协议：不按 seed 过滤，"
                      "标准误按实际读数计）"]
    bgr = thr["background"]
    L += ["", "## 重复测量与运行间可复现性", "",
          f"- 重复处理: `{bgr.get('duplicate_policy')}`（去重口径 `{bgr.get('dedup_by')}` / "
          f"范围 `{bgr.get('dedup_scope')}`）",
          f"- 重复设计数（同一 binder 序列出现在多个 job/层）: {bgr.get('duplicate_designs')}",
          f"- 合并读数总数: {bgr.get('n_readings_pooled')}"]
    brs = bgr.get("between_run_sd_median")
    if brs is not None:
        L += [f"- **运行间 SD 中位（同一设计在不同 job 的中位读数之离散）: {brs}** —— "
              "同一序列+同一受体+同一 MSA+同一 seed 在不同 job 读数不同，说明引擎跨运行/跨批不可复现；"
              "该量级应计入阈值不确定度，勿把小于它的差异当作信号。"]
    L += ["", "## 阈值表", ""]
    L += _table(["门", "值", "规则", "区间/输入"],
                [[k, f"**{v['value']}**", v["rule"], v.get("band") or v.get("inputs") or ""]
                 for k, v in T.items()])
    L += ["", "## 校验", "", "```", json.dumps(thr["checks"], ensure_ascii=False, indent=1), "```", ""]
    L += [f"状态: **{thr.get('status', 'ready')}** | 已接受: **{thr.get('accepted', False)}**", ""]
    if thr.get("provisional_causes"):
        L += [f"⚠️ 临时表原因: {thr['provisional_causes']} —— 只能看分布，不得驱动补种子或打标。", ""]
    if thr.get("missing_controls"):
        L += [f"⚠️ 对照 seed 数不足: {thr['missing_controls']} —— 阈值表视为**未完成锚定**。", ""]
    lims = scn.get("docs", "limitations") or []
    L += ["## 局限", ""]
    L += [f"- {x}" for x in lims] or ["- （场景未声明 docs.limitations）"]
    L += ["- 面板校准的是「引擎读数分布」，不是结合真实性；无实验真值。",
          "- 换引擎/版本/seeds 协议/MSA 策略/模板集必须重跑本面板。"]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")


def _pct(v: Any) -> str:
    return f"{v:.0%}" if isinstance(v, float) else "—"


def geometry_report(scn: Scenario, rows: List[Dict[str, Any]], summary_rows: List[Dict[str, Any]],
                    path: str) -> None:
    crit = scn.get("geometry", "criteria") or {}
    L = [f"# 几何硬门报告（{scn.data['id']}）", "",
         f"判据（来自 scenario.yaml）: `{json.dumps(crit, ensure_ascii=False)}`；"
         f"接触截断 {scn.get('geometry', 'contact_cutoff', default=5.0)} Å；"
         f"聚合 {(scn.get('geometry', 'aggregation') or {}).get('stat', 'median')}，"
         f"通过率下限 {(scn.get('geometry', 'aggregation') or {}).get('min_pass_frac', 0.5)}。", "",
         "pair 分数是**必要条件**；接触数 / 埋藏面积 / 表位一致性 / 漂移 / 穿插是**充分条件**。", "",
         "状态四态: PASS（全部启用判据有读数且满足）/ FAIL（判据不满足或穿插）/ "
         "PENDING（排了多个 seed 但补跑未齐，缺结果文件）/ "
         "INCOMPLETE（无 FAIL 但缺必需读数或样本解析失败，见 missing 列）。"
         "同一候选有多个输入版本时按 base_fingerprint 分别输出，不合并。", ""]
    keys = ["candidate", "base_fingerprint", "n_seeds", "n_expected_seeds", "n", "n_err", "n_missing_results",
            "role", "pair_binder_target", "ipsae", "ipsae_missing",
            "n_contacts_binder", "n_contacts_target",
            "buried_sasa", "epitope_jaccard", "pocket_min_dist", "binder_rmsd_vs_ref", "contact_recall",
            "min_interchain", "interpenetration_n", "geometry_pass_frac", "n_incomplete", "n_fail",
            "geometry_status", "geometry_pass", "fails", "missing", "missing_seeds"]
    L += _table(keys, [[(str(r.get(k))[:12] if k == "base_fingerprint" and r.get(k) else r.get(k)) for k in keys]
                       for r in summary_rows])
    L += ["", "## 样本级明细", ""]
    keys2 = ["candidate", "base_fingerprint", "job", "seed", "sample", "pair_binder_target", "ipsae",
             "n_contacts_binder", "n_contacts_target",
             "buried_sasa", "epitope_jaccard", "pocket_min_dist", "pocket_centroid_dist",
             "binder_rmsd_vs_ref", "target_superpose_rmsd", "contact_reproduced", "contact_recall",
             "min_interchain", "interpenetration", "n_cys", "n_bond", "n_free",
             "geometry_status", "geometry_pass", "geometry_fails", "geometry_missing", "err"]
    L += _table(keys2, [[(str(r.get(k))[:12] if k == "base_fingerprint" and r.get(k) else r.get(k)) for k in keys2]
                        for r in rows])
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")


def pool_report(scn: Scenario, rows: List[Dict[str, Any]], info: Dict[str, Any], path: str) -> None:
    cfg = scn.get("generation", "pool") or {}
    L = [f"# 候选池报告（{scn.data['id']}）", "",
         f"策略 `{cfg.get('strategy', 'lineage_dedup')}`；终点检查点 {cfg.get('final_checkpoint')}、"
         f"早期检查点 {cfg.get('early_checkpoint')}；终点幸存 {cfg.get('survivors')} 条；"
         f"分支数 {cfg.get('n_branch')}（谱系 = k // n_branch）；每谱系 {cfg.get('per_lineage', 1)} 条；"
         f"去重 `{cfg.get('dedup_by', 'sequence')}`。", "",
         f"候选 {info['n']} 条 / {len({r['rep'] for r in rows})} reps；唯一序列 {info['unique_seqs']}；"
         f"来源 {info['sources']}；长度合规 {info.get('len_ok')}。",
         f"引擎输入: {info['inputs']}（seeds {info['seeds'][0]}..{info['seeds'][-1]}）", "",
         "## 清单", ""]
    keys = ["id", "rep", "lineage", "source", "design_reward", "binder_len", "len_ok"]
    L += _table(keys, [[r.get(k) for k in keys] for r in rows])
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
