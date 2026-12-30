"""cli — 命令行入口。所有子命令都只读 scenario.yaml，不含场景特定默认值。

用法:
  python3 <core>/pdd.py <子命令> --scenario <scenarios/<id>/> [--set NAME=VALUE ...]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List

from . import (calibration, concordance, engine_inputs, geometry, identity, labeling, liabilities, plugins, pool,
             report, results, scheduling, wetlab)
from .paths import UnresolvedPlaceholder
from .scenario import Scenario, ScenarioError
from .seqio import read_candidates_rows


def _parse_set(items: List[str]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for it in items or []:
        if "=" not in it:
            raise SystemExit(f"--set 需要 NAME=VALUE，收到 {it!r}")
        k, v = it.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def _load(a) -> Scenario:
    try:
        return Scenario.load(a.scenario, overrides=_parse_set(getattr(a, "set", []) or []))
    except (ScenarioError, UnresolvedPlaceholder) as e:
        raise SystemExit(str(e))


def cmd_validate(a) -> int:
    try:
        scn = Scenario.load(a.scenario, overrides=_parse_set(getattr(a, "set", []) or []), strict=False)
    except (ScenarioError, UnresolvedPlaceholder) as e:
        raise SystemExit(str(e))
    errs = getattr(scn, "_errors", [])
    data = scn.data if isinstance(scn.data, dict) else {}
    target = (data.get("target") or {}).get("name", "?")
    scaffold = (data.get("scaffold") or {}).get("type", "?")
    print(f"场景 {data.get('id', '?')}（{scn.path}）")
    print(f"  占位符: {scn.placeholders or '无'}")
    print(f"  靶点 {target} / 骨架 {scaffold}")
    if not errs:
        print(f"  引擎 {sorted(scn.engines())} / 体系 {sorted(scn.assemblies())} / 协议 {sorted(scn.protocols())}")
    if errs:
        print("  语义校验问题:")
        for e in errs:
            print(f"   - {e}")
        return 1
    print("  schema + 语义校验通过")
    return 0


def cmd_show(a) -> int:
    scn = _load(a)
    if a.json:
        print(json.dumps(scn.data, indent=1, ensure_ascii=False))
        return 0
    print(f"id            : {scn.data['id']}")
    print(f"name          : {scn.data.get('name', '')}")
    print(f"scaffold      : {scn.data['scaffold']['type']}  长度口径 {scn.data['scaffold'].get('length_range')}")
    print(f"target        : {scn.data['target']['name']}  序列长度 {len(scn.target_sequence())}")
    print(f"engines       : " + ", ".join(f"{k}={v['name']}({v['dialect']})" for k, v in scn.engines().items()))
    for pname, p in scn.protocols().items():
        print(f"protocol {pname:<6}: seeds {scn.protocol_seeds(pname)} × samples {scn.protocol_samples(pname)}"
              f" engine {Scenario._protocol_engines(p)} assembly {p.get('assembly', 'binary')}")
    for gname in ("s05", "s1", "s3", "s4"):
        g = scn.get("gates", gname)
        if g:
            print(f"gates.{gname:<8}: {json.dumps(g, ensure_ascii=False)}")
    print(f"geometry      : {json.dumps(scn.get('geometry', 'criteria') or {}, ensure_ascii=False)}")
    print(f"refinement    : {json.dumps(scn.get('refinement') or {}, ensure_ascii=False)}")
    print(f"docs.handoff  : {scn.get('docs', 'handoff')}")
    return 0


def cmd_build_controls(a) -> int:
    scn = _load(a)
    man = engine_inputs.build_controls(scn, a.out, engine_key=a.engine, assembly_name=a.assembly,
                                       protocol=a.protocol, dry_run=a.dry_run)
    for j in man["jobs"]:
        print(f"{'[dry-run] ' if a.dry_run else ''}{j['name']:<20} {j['role']:<9} seeds {len(j['seeds'])}"
              f" [{j.get('seed_source')}] {j['seeds'][:3]}{'…' if len(j['seeds']) > 3 else ''}"
              f"  链 " + " + ".join(f"{c['id']}({c['length']}aa)" for c in j["chains"])
              + ("  [PAE 必须开启]" if j.get("pae_required") else ""))
    if man["engine"].get("msa_delivery"):
        print(f"MSA 封装: {man['engine']['msa_delivery']}（{'正文内联到 unpairedMsa' if man['engine']['msa_delivery'] == 'inline' else '文件路径 unpairedMsaPath'}）")
    if any(j.get("pae_required") for j in man["jobs"]):
        print(f"⚠️ PAE 政策：以上对照运行必须带 {man['jobs'][0].get('pae_run_flag') or '--need_atom_confidence true'}"
              "（full_data PAE 是 ipSAE 第二轴的原料；缺 PAE 的对照无法标定 / 参与 ipSAE）")
    if a.dry_run:
        return 0
    errs = engine_inputs.verify_written(scn, a.out, a.engine)
    if errs:
        print("落盘校验失败:")
        for e in errs:
            print("  -", e)
        return 1
    print(f"落盘校验通过 -> {os.path.join(a.out, f'{a.engine}_input')}；清单 controls_manifest.json")
    return 0


def cmd_schedule(a) -> int:
    scn = _load(a)
    try:
        thresholds = None
        if a.thresholds:
            with open(a.thresholds, encoding="utf-8") as fh:
                thresholds = json.load(fh)
        info = scheduling.plan(scn, a.candidates, a.out, protocol=a.protocol,
                               engine_keys=a.engine, cache_paths=a.cache, thresholds=thresholds)
        print(json.dumps(info, ensure_ascii=False, indent=1))
        print("仅生成作业计划与输入，未启动预测。")
        if info.get("cache_audit"):
            ca = info["cache_audit"]
            print(f"⚠️ 旧缓存体检：{len(ca)} 条登记记录无法用于本轮评估，已隔离（不占复用名额、本轮按新提交处理）："
                  f"{[(c.get('cache'), c.get('line'), c.get('job_name'), c.get('seed'), c.get('reason')) for c in ca[:5]]}")
        if info.get("resubmitted_jobs"):
            print(f"⚠️ {info['resubmitted_jobs']} 个补跑作业带运行标识（作业名后缀 --r<标识>）：被隔离的旧结果不会被"
                  "同名同 seed 认领，补跑结果回来前旧文件不会顶替新提交行；被隔离记录的身份写在清单行的 superseded 里")
        print(f"requests.jsonl   -> 运行端派单 / cache --requests 登记（{info['submissions']} 个新提交作业）")
        print(f"evaluation.jsonl -> label / geometry 的完整预期集合（{info.get('evaluation_jobs', 0)} 个作业，"
              f"其中 {info.get('evaluation_reused_jobs', 0)} 个为历史复用）")
        if info.get("evaluation_reused_jobs"):
            print("  ⚠️ 本轮复用了历史缓存：打标/几何请传 --requests evaluation.jsonl（不要只传 requests.jsonl，"
                  "否则会漏算已复用的 seed）；历史结果文件会自动纳入读取")
        if info.get("pae_required_jobs"):
            print(f"⚠️ PAE 政策：{info['pae_required_jobs']} 个作业已标注 pae_required=true"
                  f"（协议 seed 数 ≥ 引擎声明阈值）：运行必须带 {info.get('pae_run_flag')}；"
                  "缺 PAE 的结果在 cache --requests 登记时会被拒绝")
        if info.get("ipsae_rerun_hint"):
            print(f"⚠️ {info['ipsae_rerun_hint']}（明细见 decisions.csv 的 ipsae_rerun_seeds 列；"
                  "这些 seed 已在 evaluation.jsonl 里复用，label 会按缺原料 INCOMPLETE 而非静默放行）")
        return 0
    except (ValueError, OSError) as e:
        raise SystemExit(str(e))


def cmd_cache(a) -> int:
    scn = _load(a)
    try:
        info = identity.register(scn, a.out, engine_key=a.engine, protocol=a.protocol,
                                 results_glob=a.results, inputs_glob=a.inputs_glob, requests=a.requests)
        print(json.dumps(info, ensure_ascii=False, indent=1))
        if info.get("pae_check"):
            print(("✅ " if "通过" in info["pae_check"] else "⚠️ ") + "PAE 政策: " + info["pae_check"])
        return 0 if info["registered"] else 2
    except (ValueError, OSError) as e:
        raise SystemExit(str(e))


def cmd_calibrate(a) -> int:
    scn = _load(a)
    thr = calibration.derive(scn, a.out, engine_key=a.engine, protocol=a.protocol,
                             controls_root=a.controls_root, min_seeds=a.min_seeds)
    if a.update_gates:
        changed = calibration.apply_gates(scn, thr)
        if changed and thr["status"] == "ready":
            thr["accepted"] = True  # 写回场景正式门 = 接受动作（仅内存，落盘需人工同步 scenario.yaml）
        print("已写回 gates（source=s00 项）:", json.dumps(changed, ensure_ascii=False))
    paths = calibration.write_outputs(scn, thr, a.out)
    S = thr["background"]["pooled"]
    print(f"背景（合并 n={S['n']}）: 中位 {S['median']} | P40 {S['p40']} P50 {S['p50']} P60 {S['p60']} "
          f"P75 {S['p75']} P80 {S['p80']} P85 {S['p85']} P90 {S['p90']}")
    for k, s in thr["background"]["strata"].items():
        pr = thr["background"]["strata_pass_rates"][k]
        print(f"  层 {k:<14} n={s.get('n', 0):>4} 中位 {s.get('median')} | <弃置线 {pr['below_discard']} / "
              f"复核带 {pr['review_band']} / ≥复核线 {pr['pass']}")
    print(f"设计内 seed SD 中位: {thr['background']['seed_sd_median']}")
    bgr = thr["background"]
    print(f"重复处理: {bgr.get('duplicate_policy')}（去重 {bgr.get('dedup_by')}/{bgr.get('dedup_scope')}）"
          f" | 重复设计 {bgr.get('duplicate_designs')} | 合并读数 {bgr.get('n_readings_pooled')}"
          f" | 运行间 SD 中位 {bgr.get('between_run_sd_median')}")
    for n, c in thr["controls"].items():
        exp = f"/{len(c['seeds_expected'])}" if c.get("seeds_expected") else "/不限"
        print(f"对照 {n:<20} {c['role']:<9} seeds {c['n_seeds_found']}{exp} [{c.get('seed_source')}] 中位 {c['median']}")
    if thr["missing_controls"]:
        print(f"⚠️ 对照 seed 数不足: {thr['missing_controls']} —— 阈值表标为未完成锚定")
    for k, v in thr["thresholds"].items():
        print(f"阈值 {k:<18} = {v['value']}   [{v['rule']}]")
    print("校验:", json.dumps(thr["checks"], ensure_ascii=False))
    print(f"状态: {thr['status']} | 已接受: {thr['accepted']}"
          + (f" | 临时原因: {thr['provisional_causes']}" if thr.get("provisional_causes") else ""))
    print("->", paths["thresholds"])
    print("->", paths["report"])
    return 2 if thr["missing_controls"] else 0


def cmd_label(a) -> int:
    scn = _load(a)
    thr = json.load(open(a.thresholds, encoding="utf-8"))
    protocol = a.protocol or (thr.get("protocol") or {}).get("name")
    try:
        rows = labeling.label(scn, thr, a.results, engine_key=a.engine, csv_path=a.csv,
                              requests=a.requests, allow_unaccepted=a.allow_unaccepted, protocol=a.protocol)
    except ValueError as e:
        raise SystemExit(str(e))
    s = labeling.summarize_labels(rows)
    t = thr["thresholds"]
    print(f"阈值表: {a.thresholds}（状态 {thr.get('status', 'ready')}，accepted={thr.get('accepted', False)}"
          f"{'' if thr.get('accepted') else '；仅作探索性打标' if a.allow_unaccepted else ''}）")
    print(f"门值: 弃置 <{t['s05_discard']['value']}，复核 [{t['s05_discard']['value']}, {t['s05_review']['value']})，"
          f"PASS ≥{t['s05_review']['value']}")
    ip_asms = sorted(set(list(scn.assemblies()) + [scn.protocol(protocol).get("assembly", "binary")]))
    ip_lines = {asm: labeling.ipsae_lines(scn, thr, engine_key=a.engine, assembly=asm) for asm in ip_asms}
    ip_lines = {asm: lr for asm, lr in ip_lines.items() if lr[0] is not None or lr[1] is not None}
    if ip_lines:
        parts = [f"{asm}: 弃置 <{d if d is not None else '未设'}，复核 [{d if d is not None else '未设'}, "
                 f"{r if r is not None else '未设'})" for asm, (d, r) in ip_lines.items()]
        cov = scn.get("geometry", "ipsae", "min_seed_coverage")
        cov_txt = f"；PAE 覆盖下限 {float(cov):.0%}" if cov is not None else "；PAE 覆盖下限 60%（默认）"
        print(f"ipSAE 第二轴（官方 ipsae.py，口径 {scn.get('geometry', 'ipsae', 'variant', default='max')}；"
              f"引擎 {a.engine}{cov_txt}）: " + " | ".join(parts)
              + "；任一轴越线即降级，两轴判定见 s05_iptm / ipsae 列，复核用 median_ipsae_max/asym/min")
    elif scn.get("geometry", "ipsae", "report"):
        print(f"ipSAE 只报告模式（引擎 {a.engine} 未设 ipSAE 门线）：median_ipsae 列仅供参考，不改变标签")
    unit = "候选×输入版本（按 --requests 归并首轮+补跑）" if a.requests else "作业名（未给 --requests 的兼容口径）"
    print(f"{s['n']} 个{unit}: DROP {s['DROP']} / REVIEW {s['REVIEW']} / PASS {s['PASS']} / "
          f"PENDING {s['PENDING']} / INCOMPLETE {s['INCOMPLETE']}")
    if not a.requests:
        # v0.9.31 P1：兼容口径按发现的文件计数，不知道哪些计划 seed 尚未返回——S1 三列只反映「已到的」
        print("⚠️ 未提供 --requests：按作业名兼容口径，**完整性未核实**——s1_in_pool / s1_axis2_highconf / "
              "s1_ipsae 只反映已发现的结果文件，不知道哪些计划 seed 尚未返回（1/100 也会显示 LOW_SEEDS + "
              "双轴 True）。正式晋级须传 evaluation.jsonl 重新打标（未返回的 seed 会让三列留空），"
              "或提供独立的完整性证据；不要把协议总 seed 数硬套到按需补跑的批次")
    # 统计与核验同口径（v0.9.21/22）：只统计 / 核验本次选中的引擎、协议与 seed（与 label 的读取范围一致）
    proto_seeds = (thr.get("protocol") or {}).get("seeds")
    n_reused_files = len(labeling.reused_result_inputs(a.requests or [], engine_key=a.engine,
                                                       protocol=protocol,
                                                       seeds=proto_seeds))
    if n_reused_files:
        print(f"已自动纳入 {n_reused_files} 份历史复用结果（评估清单 reused 作业，内容已与登记时核验一致）")
    if s["multi_version_candidates"]:
        shown = {c: [v[:8] for v in vs] for c, vs in list(s["multi_version_candidates"].items())[:6]}
        print(f"⚠️ {len(s['multi_version_candidates'])} 个候选存在多个输入版本，已按指纹**分别输出**，"
              f"请选定一版再下结论（不要合并）: {shown}")
    if s["pending_jobs"]:
        print(f"⚠️ 排期未完成的候选 {len(s['pending_jobs'])} 个（已排多个 seed 只返回一部分，不下结论）: "
              f"{s['pending_jobs'][:8]}")
    if s["low_seed_jobs"]:
        print(f"⚠️ seed 数 <3 的候选 {len(s['low_seed_jobs'])} 个（标签不可靠）: {s['low_seed_jobs'][:8]}")
    if s["no_result_jobs"]:
        print(f"⚠️ 已排期但无结果文件的候选 {len(s['no_result_jobs'])} 个: {s['no_result_jobs'][:8]}")
    elif s["incomplete_jobs"]:
        print(f"⚠️ 缺有限读数 {len(s['incomplete_jobs'])} 个: {s['incomplete_jobs'][:8]}")
    if s.get("misplaced_jobs"):
        print(f"⚠️ {len(s['misplaced_jobs'])} 个候选有结果 seed 与清单不符（放错目录，已忽略）: "
              f"{s['misplaced_jobs'][:8]}")
    if s.get("unregistered_jobs"):
        print(f"⚠️ {len(s['unregistered_jobs'])} 个候选的结果范围里有同名同 seed 但**未登记**的历史复用文件"
              f"（已忽略）：历史复用只认 evaluation.jsonl 登记过的 result_path；已登记文件缺失按缺结果处理。: "
              f"{s['unregistered_jobs'][:8]}")
    if s.get("ipsae_downgraded"):
        print(f"⚠️ {len(s['ipsae_downgraded'])} 个候选被 ipSAE 轴降级（ipTM 轴本来更好；任一轴越线即降级）: "
              f"{s['ipsae_downgraded'][:8]}")
    if s.get("ipsae_missing_jobs"):
        print(f"⚠️ {len(s['ipsae_missing_jobs'])} 个候选有 seed 缺 ipSAE 读数（引擎未输出 full_data PAE，"
              f"或官方 ipsae.py 计算失败；原因见 ipsae_missing_seeds 列）: {s['ipsae_missing_jobs'][:8]}")
    if s.get("s1_ipsae_veto"):
        newly = s.get("s1_ipsae_newly_vetoed", [])
        print(f"⚠️ {len(s['s1_ipsae_veto'])} 个候选被 ipSAE 否决晋级（策略 {s.get('s1_ipsae_veto_policy')}）："
              f"即使 s1_in_pool / s1_axis2_highconf 双轴过门也不晋级: {s['s1_ipsae_veto'][:8]}")
        print(f"  其中 {len(newly)} 个属于**新增淘汰**（前两列原本都过门、仅因 ipSAE 被否决）——评价 ipSAE "
              f"增量价值只看这一组: {newly[:8]}")
    if s.get("s1_ipsae_review"):
        print(f"  ℹ️ {len(s['s1_ipsae_review'])} 个候选 s1_ipsae 非 PASS 但未被否决（按策略留作复核记录；"
              f"ipTM / ipSAE 分歧候选优先送实验）: {s['s1_ipsae_review'][:8]}")
    if s["pending_jobs"] or s["incomplete_jobs"]:
        print("  （PENDING / INCOMPLETE 的候选 s1_in_pool / s1_axis2_highconf / s1_ipsae 均为空，"
              "不会被当作晋级信号）")
    if a.csv:
        print("->", a.csv + ("" if rows else "（本轮无行，已写为仅表头；旧文件不会残留）"))
    if not rows:
        if a.requests and not labeling.planned_jobs(a.requests, engine_key=a.engine, protocol=protocol):
            print("⚠️ 请求清单中没有本引擎/协议的计划作业（空清单）——未扫描目录中的其他作业")
        print("⚠️ 本轮没有任何可打标的结果")
        return 1
    return 0


def cmd_geometry(a) -> int:
    scn = _load(a)
    if not scn.get("geometry", "enabled", default=True):
        print(f"场景 {scn.data['id']} 未启用几何硬门（geometry.enabled=false）；"
              "判据由场景自己的流程承担，见 scenario.yaml 的 geometry.notes。")
        return 0
    seeds = None
    if a.seeds:
        seeds = [int(s) for s in a.seeds.split(",")]
    elif a.protocol:
        seeds = scn.protocol_seeds(a.protocol)
    try:
        recs = geometry.collect_records(scn, a.root, engine_key=a.engine, allowed_seeds=seeds,
                                        sample=None if a.all_samples else 0, requests=a.requests,
                                        protocol=a.protocol)
    except ValueError as e:
        raise SystemExit(str(e))
    out_dir = a.out or os.path.join(a.root, "geometry")
    # 统计与核验同口径（v0.9.21/22）：只统计 / 核验本次选中的引擎、协议与 seed（与 collect_records 一致）
    n_reused_files = len(labeling.reused_result_inputs(a.requests or [], engine_key=a.engine,
                                                       protocol=a.protocol, seeds=seeds))
    if n_reused_files:
        print(f"已自动纳入 {n_reused_files} 份历史复用结果（评估清单 reused 作业，内容已与登记时核验一致）")
    if not recs:
        # 空跑也要覆盖旧报告：旧的 geometry_summary.csv 不能被当成本轮产物
        os.makedirs(out_dir, exist_ok=True)
        geometry.write_csv([], os.path.join(out_dir, "geometry_samples.csv"), geometry.SAMPLE_FIELDS)
        geometry.write_csv([], os.path.join(out_dir, "geometry_summary.csv"), geometry.SUMMARY_FIELDS)
        report.geometry_report(scn, [], [], os.path.join(out_dir, "geometry_report.md"))
        if a.requests and not labeling.planned_jobs(a.requests, engine_key=a.engine):
            print("⚠️ 请求清单中没有本引擎的计划作业（空清单）——未扫描目录中的其他作业")
        print(f"未找到可用记录（检查 --root 与引擎 results 布局；给了 --requests 时还须作业名在清单内）；"
              f"已用空表覆盖 {out_dir} 下的旧报告")
        return 1
    custom = plugins.load_metrics(scn) if scn.get("plugins", "metrics_module") else None
    rows, srows = geometry.evaluate_batch(scn, recs, assembly=a.assembly, custom_metrics=custom,
                                          role=a.role)
    os.makedirs(out_dir, exist_ok=True)
    geometry.write_csv(rows, os.path.join(out_dir, "geometry_samples.csv"), geometry.SAMPLE_FIELDS)
    geometry.write_csv(srows, os.path.join(out_dir, "geometry_summary.csv"), geometry.SUMMARY_FIELDS)
    report.geometry_report(scn, rows, srows, os.path.join(out_dir, "geometry_report.md"))
    print(f"{len(rows)} 个样本 / {len(srows)} 个候选×输入版本 -> {out_dir}")
    for r in srows:
        fp = (r.get("base_fingerprint") or "")[:8] or "-"
        print(f"  {r['candidate']:<24} fp={fp} [{r.get('role')}] seeds={r.get('n_seeds')}/{r.get('n_expected_seeds') or '-'} "
              f"n={r['n']:<3} err={r.get('n_err', 0)} miss={r.get('n_missing_results', 0)} "
              f"pair={r.get('pair_binder_target')} ipsae={r.get('ipsae')} contacts={r.get('n_contacts_binder')} "
              f"jaccard={r.get('epitope_jaccard')} rmsd_ref={r.get('binder_rmsd_vs_ref')} "
              f"pass_frac={r.get('geometry_pass_frac')} status={r.get('geometry_status')} "
              f"{r.get('fails', '')} {r.get('missing', '')}")
    return 0


def cmd_pool(a) -> int:
    scn = _load(a)
    rows = pool.build(scn, a.gen_dir, protocol=a.protocol,
                      engine_keys=a.engines.split(",") if a.engines else None)
    if not rows:
        print("未解析到候选（检查 --gen-dir 与 generation.pool.id_regex / samples_dir）")
        return 1
    info = pool.write_pool(scn, rows, a.out, protocol=a.protocol,
                           engine_keys=a.engines.split(",") if a.engines else None)
    s = pool.summarize(rows)
    info.update({"sources": s["sources"], "len_ok": s["len_ok"]})
    report.pool_report(scn, rows, info, os.path.join(a.out, "pool_report.md"))
    print(f"候选池: {s['n']} 条 / {s['reps']} reps（每 rep {s['per_rep_min']}–{s['per_rep_max']} 条，"
          f"均值 {s['per_rep_mean']}） | 来源 {s['sources']} | 唯一序列 {s['unique_seqs']}")
    print(f"引擎输入: {info['inputs']}（seeds {info['seeds'][0]}..{info['seeds'][-1]}）-> {info['manifest']}")
    return 0


def cmd_selftest(a) -> int:
    from .selftest import run
    return run(verbose=not a.quiet)


def cmd_s1_concordance(a) -> int:
    """S1 双引擎同向判定（v0.9.35）：跨引擎 join → tier + 回归守卫。
    label 是单引擎逐行打标，没有跨引擎 join；strict_hi 曾只检主引擎 → OD 象限 C 候选漏进后续阶段。"""
    scn = _load(a)
    try:
        rows, summ = concordance.judge(scn, a.primary_csv, a.orthogonal_csv, a.dualaxis_csv)
    except (ValueError, OSError) as e:
        raise SystemExit(str(e))
    if a.csv:
        concordance.write_csv(a.csv, rows)
    print(f"门线: od_pool_floor={summ['od_pool_floor']}  require_od_quadrant_a={summ['require_od_quadrant_a']}"
          f"{'  ⚠️ 象限由 label 表近似' if summ['approx_quadrant'] else ''}")
    if summ["orthogonal_missing_all"]:
        print("⚠️ 未提供 --orthogonal-csv 且 dualaxis 表无 OD 中位列：全部候选 NOT_EVALUATED（不静默放行）")
    print(f"{summ['n']} 个候选: " + " / ".join(f"{k} {v}" for k, v in sorted(summ["tiers"].items())))
    for key, msg in (("strict_hi_without_concordance", "strict_hi 但 engines_concordant≠True"),
                     ("strict_tier_without_od_pool", "strict_* 但 od_pool≠True"),
                     ("strict_tier_od_quad_not_a", "strict_* 但 OD 象限≠A")):
        if summ[key]:
            print(f"⚠️ {len(summ[key])} 个候选 {msg}: {summ[key][:8]}")
    if not a.no_guard:
        try:
            concordance.assert_guard(rows, summ)
        except ValueError as e:
            raise SystemExit(str(e))
        print("守卫 PASS: strict_hi/mid/lo 全部满足两引擎同向")
    return 0


def cmd_liabilities(a) -> int:
    """序列 liabilities 预扫（v0.10.2）：把两个战役各写一份的项目脚本收编为配置驱动的一个入口。"""
    scn = _load(a)
    try:
        summ = liabilities.run(scn, a.candidates, a.out, reference=a.reference, wt_sequence=a.wt)
    except (ValueError, OSError) as e:
        raise SystemExit(str(e))
    print(summ["summary_text"])
    print(f"-> {a.out}/liabilities.csv | PASS 子集 {summ['n_pass_written']} 条 -> pass_candidates.csv")
    if summ["rules_not_evaluated"]:
        print(f"⚠️ 未评估的硬规则: {summ['rules_not_evaluated']}")
    return 0


def cmd_wetlab_pkg(a) -> int:
    """湿实验基因合成打包（v0.10.2）：密码子优化 + 位点避让（双链、双密码子联合）+ QC + 清单。"""
    scn = _load(a)
    sitefree_on = bool(a.sitefree or a.sites)
    sites = None
    try:
        if a.sites:
            sites = wetlab.resolve_sites([x.strip() for x in a.sites.split(",") if x.strip()])
        rows = read_candidates_rows(a.candidates)
        host = getattr(a, "host", "ecoli") or "ecoli"
        table = wetlab.load_codon_table(a.codon_table) if a.codon_table else wetlab.HOST_TABLES[host]
        info = wetlab.build_package(rows, a.out, scenario_id=scn.data.get("id"), sitefree_on=sitefree_on,
                                    sites=sites, core_column=a.core_column, core_value=a.core_value, table=table, host=host)
    except (ValueError, OSError) as e:
        raise SystemExit(str(e))
    print(f"基因合成包: {info['n']} 条（核心 {info['n_core']}）| 反译 {info['n_back_translation_ok']}/{info['n']} OK | "
          f"读框内终止 {info['n_internal_stops']} | " + (f"位点避让 {len(info['sites'])} 种酶，残余 {info['n_sitefree_residual']} 条"
                                                        if info["sitefree"] else "未做位点避让"))
    print(f"-> {a.out}（{', '.join(info['files'])}）")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="pdd", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--scenario", required=True, help="场景目录或 scenario.yaml 路径")
        p.add_argument("--set", action="append", metavar="NAME=VALUE",
                       help="解析 <PLACEHOLDER>（也可用环境变量 PDD_NAME）")
        return p

    p = common(sub.add_parser("validate", help="schema + 语义校验"))
    p.set_defaults(func=cmd_validate)

    p = common(sub.add_parser("show", help="打印场景摘要"))
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_show)

    p = common(sub.add_parser("build-controls", help="生成 S0.0 对照的引擎输入"))
    p.add_argument("--out", required=True)
    p.add_argument("--engine", default="primary")
    p.add_argument("--assembly", default="binary")
    p.add_argument("--protocol", default="s05")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_build_controls)

    p = common(sub.add_parser("schedule", help="提交前去重、缓存复用与按需补种子；不运行引擎"))
    p.add_argument("--candidates", required=True, help="FASTA 或含 id,sequence 列的 CSV")
    p.add_argument("--protocol", default="s05")
    p.add_argument("--out", required=True)
    p.add_argument("--engine", action="append", help="默认取协议声明的全部引擎；可重复指定子集")
    p.add_argument("--cache", action="append", default=[], help="cache 命令生成的 cache.jsonl，可重复")
    p.add_argument("--thresholds", help="近门/晋级补种子用的阈值表；不提供则读场景 gates 里已声明的正式门"
                                        "（临时表/未接受的表会被拒绝）")
    p.set_defaults(func=cmd_schedule)

    p = common(sub.add_parser("cache", help="将核验一致的输入与结果登记为缓存"))
    p.add_argument("--protocol", required=True)
    p.add_argument("--engine", default="primary")
    p.add_argument("--results", required=True, help="历史结果 summary glob")
    p.add_argument("--inputs-glob", help="历史输入 JSON glob（与 --requests 二选一）")
    p.add_argument("--requests", action="append",
                   help="schedule 生成的**提交清单** requests.jsonl（可重复）；不接受 evaluation.jsonl"
                        "（历史复用作业无 input）")
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_cache)

    p = common(sub.add_parser("calibrate", help="对照 + 背景 → 阈值表与报告"))
    p.add_argument("--out", required=True)
    p.add_argument("--engine", default="primary")
    p.add_argument("--protocol", default="s05")
    p.add_argument("--controls-root", default=None, help="对照结果根目录（默认 <out>/<engine>_out）")
    p.add_argument("--min-seeds", type=int, default=None)
    p.add_argument("--update-gates", action="store_true",
                   help="把 source=s00 的门写回内存中的场景并标记 accepted=true（不落盘；须人工同步 scenario.yaml）")
    p.set_defaults(func=cmd_calibrate)

    p = common(sub.add_parser("label", help="用阈值表给结果打标签（按候选归并首轮+补跑）"))
    p.add_argument("--thresholds", required=True)
    p.add_argument("--results", nargs="+", required=True, help="summary_confidence 的 glob")
    p.add_argument("--engine", default="primary")
    p.add_argument("--protocol", default=None, help="缺省取阈值表的 protocol.name")
    p.add_argument("--requests", action="append",
                   help="schedule 生成的清单（可重复）：补种子轮请传 evaluation.jsonl（含历史复用+新提交，"
                        "不漏算已复用的 seed）；首轮传 requests.jsonl 即可。给后按候选×输入版本归并，"
                        "不给则按作业名（兼容多 seed 单作业）")
    p.add_argument("--allow-unaccepted", action="store_true",
                   help="允许用未接受的 ready 阈值表做探索性打标（临时表仍拒绝）")
    p.add_argument("--csv", default=None)
    p.set_defaults(func=cmd_label)

    p = common(sub.add_parser("geometry", help="几何硬门"))
    p.add_argument("--root", required=True, help="引擎输出根目录")
    p.add_argument("--engine", default="primary")
    p.add_argument("--assembly", default="binary")
    p.add_argument("--protocol", default=None, help="用该协议的 seeds 过滤，且只认该协议的清单作业")
    p.add_argument("--seeds", default=None, help="逗号分隔的 seed 列表")
    p.add_argument("--requests", action="append",
                   help="schedule 生成的清单（可重复）：补种子轮请传 evaluation.jsonl（含历史复用+新提交，"
                        "历史结果自动纳入读取）；不给则按作业名扫描")
    p.add_argument("--role", default=None, choices=["control", "candidate"],
                   help="强制记录角色；缺省按候选名是否命中 calibration.controls 自动判定")
    p.add_argument("--all-samples", action="store_true",
                   help="评估每个 seed 的全部样本（默认只取 sample 0）；结构按完整样本编号匹配，"
                        "缺本样本 CIF 的样本进入 INCOMPLETE")
    p.add_argument("--out", default=None)
    p.set_defaults(func=cmd_geometry)

    p = common(sub.add_parser("pool", help="生成结果 → 候选池 + 引擎输入"))
    p.add_argument("--gen-dir", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--protocol", default="s1")
    p.add_argument("--engines", default=None, help="逗号分隔；默认取该协议的引擎")
    p.set_defaults(func=cmd_pool)

    p = sub.add_parser("selftest", help="核心自检（无场景 token / 合成场景可跑通）")
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(func=cmd_selftest)

    p = common(sub.add_parser("s1-concordance", help="S1 双引擎同向判定：跨引擎 join → tier + 回归守卫"))
    p.add_argument("--primary-csv", required=True, help="pdd label --engine primary --csv 的输出")
    p.add_argument("--orthogonal-csv", default=None, help="pdd label --engine orthogonal --csv 的输出（缺则全部 NOT_EVALUATED）")
    p.add_argument("--dualaxis-csv", default=None,
                   help="官方 af3_dualaxis_postprocess per-design 表（给则用 posdom_lb / quadrant 精确判；不给则由 label 三列近似）")
    p.add_argument("--csv", default=None, help="输出 concordance 表路径")
    p.add_argument("--no-guard", action="store_true", help="关闭回归守卫（默认开：strict_* 不满足 OD 同向即报错退出）")
    p.set_defaults(func=cmd_s1_concordance)

    p = common(sub.add_parser("liabilities", help="序列 liabilities 预扫（零 GPU）：糖基化 / Cys 数硬剔除 + 脱酰胺等注记"))
    p.add_argument("--candidates", required=True, help="候选 CSV / FASTA（id + sequence，其余列保留）")
    p.add_argument("--out", required=True, help="新输出目录：liabilities.csv / pass_candidates.csv / summary.txt / liabilities.json")
    p.add_argument("--reference", default=None, choices=["none", "wt"], help="覆盖场景 liabilities.reference（none=全序列计数；wt=只算相对 WT 新增）")
    p.add_argument("--wt", default=None, help="覆盖 WT 序列（reference=wt 时；候选须与 WT 等长）")
    p.set_defaults(func=cmd_liabilities)

    p = common(sub.add_parser("wetlab-pkg", help="湿实验基因合成打包：密码子优化 + 位点避让 + QC + 清单"))
    p.add_argument("--candidates", required=True, help="候选 CSV / FASTA（id + sequence；可带 tier 等附加列）")
    p.add_argument("--out", required=True, help="新输出目录（已存在则拒绝，不覆盖旧包）")
    p.add_argument("--sitefree", action="store_true", help="同义替换消除常见克隆位点（双链检测；单密码子无解时双密码子联合）")
    p.add_argument("--sites", default=None, help="逗号分隔酶名（给了即开启位点避让）；默认 30 种常见克隆位点")
    p.add_argument("--core-column", default=None, help="候选 CSV 中标记核心子集的列（该列等于 --core-value 的归入核心）")
    p.add_argument("--core-value", default="1")
    p.add_argument("--host", default="ecoli", choices=["ecoli", "human"],
                   help="表达宿主密码子表（ecoli=E. coli K12，human=Homo sapiens HEK293/CHO；被 --codon-table 覆盖）")
    p.add_argument("--codon-table", default=None,
                   help="自定义首选密码子表（CSV/TSV：amino_acid,codon；未列残基沿用默认最频密码子）——复现历史包或既定表达系统表")
    p.set_defaults(func=cmd_wetlab_pkg)
    return ap


def main(argv: List[str] | None = None) -> int:
    ap = build_parser()
    a = ap.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
