from __future__ import annotations

import glob
import json
import os
import re
import shutil
import tempfile
from typing import Any, Dict, List, Optional

from .. import calibration, engine_inputs, geometry, labeling, schema
from ..scenario import Scenario, ScenarioError
from .common import (
    CORE_DIR,
    FORBIDDEN_TOKENS,
    ALLOWED_SUBSTRINGS,
    _core_files,
    check_no_scenario_tokens,
    _synthetic_scenario_dict,
    _write_synthetic,
    _write_scene,
    _fake_result,
    _fake_results,
    _expect_error,
)
from .test_ipsae_cli import _write_full_data, _write_mmcif

def _test_scheduling() -> None:
    import csv
    from .. import identity, scheduling
    tmp = tempfile.mkdtemp(prefix="pdd_schedule_")
    try:
        data = _synthetic_scenario_dict()
        data["gates"] = {"s05": {"discard": 0.5, "review": 0.8, "source": "s00"}, "s1": {"source": "s00"}}
        data["scheduling"] = {"protocols": {"s05": {
            "initial_seeds": 1, "near_gate": "s05_discard", "near_margin": 0.05,
            "near_gate_seeds": 3, "promotion_gate": "s05_review", "promotion_seeds": 3}}}
        scene = _write_scene(tmp, data)
        scn = Scenario.load(scene, overrides={"SELFTEST_TMP": tmp})
        candidates = os.path.join(tmp, "candidates.csv")
        with open(candidates, "w", encoding="utf-8") as fh:
            fh.write("id,sequence\nnear,M" + "A" * 109 + "\nfar,M" + "C" * 109 +
                     "\nhigh,M" + "D" * 109 + "\nnear_alias,M" + "A" * 109 + "\n")
        first = scheduling.plan(scn, candidates, os.path.join(tmp, "first"), protocol="s05")
        assert first["submissions"] == 3 and first["duplicate_sequences"] == 1, first
        assert first["threshold_source"] == "scenario_gates", first  # 无缓存也按场景正式门解析，首轮仍只 1 seed
        request_path = os.path.join(tmp, "first", "requests.jsonl")
        with open(request_path, encoding="utf-8") as fh:
            requests = [json.loads(line) for line in fh if line.strip()]
        for req in requests:
            name, seed = req["job_name"], req["seed"]
            # 作业名携带输入指纹短标识：不同输入不会同名
            assert re.search(r"--seed\d+--[0-9a-f]{8}$", name), name
            assert name.endswith(identity.job_fingerprint_tag(req["base_fingerprint"])), name
            assert req["assembly"] == "binary" and req["id"] == name.split("--")[0]
            score = {"near": 0.52, "far": 0.1, "high": 0.9}[req["id"]]
            _fake_result(tmp, name, seed, score, root="results")
        cached = identity.register(scn, os.path.join(tmp, "cache"), engine_key="primary", protocol="s05",
                                   results_glob=os.path.join(tmp, "results", "**", "*summary_confidence_sample_0.json"),
                                   requests=[request_path])
        assert cached["registered"] == 3 and not cached["missing"], cached
        with open(cached["cache"], encoding="utf-8") as fh:
            cache_rows = [json.loads(line) for line in fh if line.strip()]
        assert all(r["format_version"] == identity.FORMAT_VERSION for r in cache_rows)
        # 阈值表：未接受的表（门值与场景 gates 不一致）必须拒绝
        bad_accept = {"scenario": scn.data["id"], "protocol": {"name": "s05"}, "status": "ready",
                      "thresholds": {"s05_discard": {"value": 0.4}, "s05_review": {"value": 0.7}}}
        _expect_error(scheduling.plan, scn, candidates, os.path.join(tmp, "bad_acc"), protocol="s05",
                      thresholds=bad_accept, needle="未被接受", what="未接受的阈值表")
        # 临时表（缺对照 / 分离度未通过）必须拒绝，不得触发补种子
        for prov in ({"scenario": scn.data["id"], "protocol": {"name": "s05"}, "status": "provisional",
                      "thresholds": {"s05_discard": {"value": 0.5}, "s05_review": {"value": 0.8}}},
                     {"scenario": scn.data["id"], "protocol": {"name": "s05"}, "missing_controls": ["pos_demo"],
                      "thresholds": {"s05_discard": {"value": 0.5}, "s05_review": {"value": 0.8}}},
                     {"scenario": scn.data["id"], "protocol": {"name": "s05"},
                      "checks": {"separation": {"pass": False}},
                      "thresholds": {"s05_discard": {"value": 0.5}, "s05_review": {"value": 0.8}}}):
            _expect_error(scheduling.plan, scn, candidates, os.path.join(tmp, "bad_prov"), protocol="s05",
                          thresholds=prov, needle="provisional", what="临时阈值表")
        # NaN 门值必须拒绝
        nan_thr = {"scenario": scn.data["id"], "protocol": {"name": "s05"}, "accepted": True,
                   "thresholds": {"s05_discard": {"value": float("nan")}, "s05_review": {"value": 0.8}}}
        _expect_error(scheduling.plan, scn, candidates, os.path.join(tmp, "bad_nan"), protocol="s05",
                      thresholds=nan_thr, needle="有限数值", what="NaN 门值")
        # 场景 gates 里已声明的正式门 → 不给 --thresholds 也能按场景配置补种子
        second = scheduling.plan(scn, candidates, os.path.join(tmp, "second"), protocol="s05",
                                 cache_paths=[cached["cache"]])
        assert second["submissions"] == 4 and second["cached_results"] == 3, second
        assert second["adaptive_enabled"] is True and second["threshold_source"] == "scenario_gates", second
        with open(second["decisions"], encoding="utf-8") as fh:
            decisions = {r["id"]: r for r in csv.DictReader(fh)}
        assert decisions["near"]["decision"] == "near_gate_topup" and decisions["near"]["n_submit"] == "2"
        assert decisions["high"]["decision"] == "promotion_topup" and decisions["high"]["n_submit"] == "2"
        assert decisions["far"]["decision"] == "reuse_complete" and decisions["far"]["n_submit"] == "0"
        assert decisions["near_alias"]["decision"] == "duplicate_sequence"
        # 显式给与场景 gates 一致的阈值表 → 结果相同（文件口径）
        same_thr = {"scenario": scn.data["id"], "protocol": {"name": "s05"}, "status": "ready",
                    "thresholds": {"s05_discard": {"value": 0.5}, "s05_review": {"value": 0.8}}}
        third = scheduling.plan(scn, candidates, os.path.join(tmp, "third"), protocol="s05",
                                cache_paths=[cached["cache"]], thresholds=same_thr)
        assert third["submissions"] == second["submissions"] and third["threshold_source"] == "thresholds_file"
        # 配了补种子规则却既无阈值表也无正式门 → 报错而不是静默不补
        scn_no_gate = Scenario.load(scene, overrides={"SELFTEST_TMP": tmp})
        scn_no_gate.data["gates"]["s05"] = {"source": "unset"}
        _expect_error(scheduling.plan, scn_no_gate, candidates, os.path.join(tmp, "no_gate"), protocol="s05",
                      needle="未声明正式门", what="补种子规则缺正式门")
        # CLI 的无阈值分支必须与直接调用一致，且只生成计划、不运行引擎。
        import contextlib
        import io
        from .. import cli
        with contextlib.redirect_stdout(io.StringIO()):
            rc = cli.main(["schedule", "--scenario", scene, "--set", "SELFTEST_TMP=" + tmp,
                           "--protocol", "s05", "--candidates", candidates, "--cache", cached["cache"],
                           "--out", os.path.join(tmp, "cli_plan")])
        assert rc == 0
        with open(os.path.join(tmp, "cli_plan", "plan.json"), encoding="utf-8") as fh:
            cli_plan = json.load(fh)
        assert cli_plan["submissions"] == second["submissions"] == 4, cli_plan
        inputs = [next(identity.iter_input_jobs(r["input"])) for r in requests]
        assert len({j["sequences"][0]["proteinChain"]["unpairedMsaPath"] for j in inputs}) == 3, \
            "不同序列不得覆盖同一份 query-only MSA"
        # 补跑作业也出结果，并再造一份首轮的重复读数（不同运行）
        second_req = second["requests"]
        with open(second_req, encoding="utf-8") as fh:
            reqs2 = [json.loads(line) for line in fh if line.strip()]
        for req in reqs2:
            _fake_result(tmp, req["job_name"], req["seed"], {"near": 0.53, "high": 0.91}[req["id"]], root="results")
        for req in requests:
            name, seed = req["job_name"], req["seed"]
            _fake_result(tmp, name, seed, {"near": 0.53, "far": 0.11, "high": 0.91}[req["id"]], root="results_again")
        cached2 = identity.register(scn, os.path.join(tmp, "cache2"), engine_key="primary", protocol="s05",
                                    results_glob=os.path.join(tmp, "results_again", "**", "*summary_confidence_sample_0.json"),
                                    requests=[request_path])
        cached3 = identity.register(scn, os.path.join(tmp, "cache3"), engine_key="primary", protocol="s05",
                                    results_glob=os.path.join(tmp, "results", "**", "*summary_confidence_sample_0.json"),
                                    requests=[request_path, second_req])
        assert cached3["registered"] == 7, cached3  # 首轮 3 + 补跑 2（+ 首轮在 results 目录的原读数）
        fourth = scheduling.plan(scn, candidates, os.path.join(tmp, "fourth"), protocol="s05",
                                 cache_paths=[cached["cache"], cached2["cache"], cached3["cache"]])
        assert fourth["submissions"] == 0 and fourth["cached_results"] == 10, fourth  # near/high 各 4 读数、far 2
        job = next(identity.iter_input_jobs(requests[0]["input"]))
        fp1 = identity.fingerprints(scn, job, "primary", "s05", requests[0]["seed"])
        scn.data["engines"]["primary"]["version"] = 2
        fp2 = identity.fingerprints(scn, job, "primary", "s05", requests[0]["seed"])
        assert fp1 != fp2
        scn.data["engines"]["primary"]["version"] = 1
        msa_path = job["sequences"][0]["proteinChain"]["unpairedMsaPath"]
        with open(msa_path, encoding="utf-8") as fh:
            original_msa = fh.read()
        with open(msa_path, "a", encoding="utf-8") as fh:
            fh.write(">changed\n" + job["sequences"][0]["proteinChain"]["sequence"] + "\n")
        assert identity.fingerprints(scn, job, "primary", "s05", requests[0]["seed"]) != fp1
        with open(msa_path, "w", encoding="utf-8") as fh:
            fh.write(original_msa)
        # 门值必须与协议/引擎同口径，跨口径直接拒绝。
        for bad in ({"scenario": scn.data["id"], "engine_key": "nope", "thresholds": {}},
                    {"scenario": scn.data["id"], "protocol": {"name": "s1"}, "thresholds": {}},
                    {"scenario": "other", "thresholds": {}}):
            _expect_error(scheduling.plan, scn, candidates, os.path.join(tmp, "bad_thr"), protocol="s05",
                          cache_paths=[cached["cache"]], thresholds=bad, what="阈值表口径不符")
        # 候选 ID 规范化后碰撞必须拒绝，避免静默覆盖 job 输入。
        collide = os.path.join(tmp, "collide.fasta")
        with open(collide, "w", encoding="utf-8") as fh:
            fh.write(">A/B\n" + "ACDEFGHIK" * 12 + "\n>A_B\n" + "ACDEFGHIK" * 12 + "L\n")
        _expect_error(scheduling.plan, scn, collide, os.path.join(tmp, "collide_plan"), protocol="s05",
                      needle="规范化后冲突", what="候选 ID 碰撞")
        # 计划后改动输入（序列变化）必须拒绝把旧结果登记给新输入。
        planned_input = requests[0]["input"]
        with open(planned_input, encoding="utf-8") as fh:
            backup = fh.read()
        payload = json.loads(backup)
        payload[0]["sequences"][0]["proteinChain"]["sequence"] += "GG"
        with open(planned_input, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
        try:
            _expect_error(identity.register, scn, os.path.join(tmp, "cache_drift"), engine_key="primary", protocol="s05",
                          results_glob=os.path.join(tmp, "results", "**", "*summary_confidence_sample_0.json"),
                          requests=[request_path], needle="计划后已改变", what="计划后改输入")
        finally:
            with open(planned_input, "w", encoding="utf-8") as fh:
                fh.write(backup)
        # 改过输入的同名候选 → 新计划产生新作业名（指纹短标识不同）→ 旧结果一律登记不上
        changed_csv = os.path.join(tmp, "changed.csv")
        with open(changed_csv, "w", encoding="utf-8") as fh:
            fh.write("id,sequence\nnear,M" + "A" * 108 + "G\nfar,M" + "C" * 109 + "\nhigh,M" + "D" * 109 + "\n")
        changed_plan = scheduling.plan(scn, changed_csv, os.path.join(tmp, "changed_plan"), protocol="s05",
                                       cache_paths=[cached["cache"], cached3["cache"]])
        with open(changed_plan["requests"], encoding="utf-8") as fh:
            changed_reqs = [json.loads(line) for line in fh if line.strip()]
        assert changed_plan["submissions"] == 1 and len(changed_reqs) == 1, changed_plan
        assert changed_plan["cached_results"] == 4, changed_plan  # far 1 + high 3 读数复用；near 改输入后不复用
        new_name = changed_reqs[0]["job_name"]
        assert new_name.rsplit("--", 1)[-1] != requests[0]["job_name"].rsplit("--", 1)[-1], new_name
        stale = identity.register(scn, os.path.join(tmp, "cache_stale"), engine_key="primary", protocol="s05",
                                  results_glob=os.path.join(tmp, "results", "**", "*summary_confidence_sample_0.json"),
                                  requests=[changed_plan["requests"]])
        assert stale["registered"] == 0 and stale["missing"] == [{"job_name": new_name, "seed": 1000}], stale
        # 一份旧结果不能登记给两个输入指纹：两个同 job 名/seed 但序列不同的输入 + 一份结果
        dup_dir = os.path.join(tmp, "dup_inputs")
        os.makedirs(dup_dir)
        base_input = json.loads(backup)
        for i, extra in enumerate(("", "GG")):
            obj = json.loads(json.dumps(base_input))
            obj[0]["sequences"][0]["proteinChain"]["sequence"] += extra
            with open(os.path.join(dup_dir, f"in_{i}.json"), "w", encoding="utf-8") as fh:
                json.dump(obj, fh)
        old_name = requests[0]["job_name"]
        old_result_dir = os.path.join(tmp, "dup_results", old_name, "seed_1000", "predictions")
        os.makedirs(old_result_dir)
        with open(os.path.join(old_result_dir, f"{old_name}_summary_confidence_sample_0.json"), "w") as fh:
            json.dump({"iptm": 0.5}, fh)
        _expect_error(identity.register, scn, os.path.join(tmp, "cache_dup"), engine_key="primary", protocol="s05",
                      results_glob=os.path.join(tmp, "dup_results", "**", "*summary_confidence_sample_0.json"),
                      inputs_glob=os.path.join(dup_dir, "*.json"),
                      needle="对应多个不同输入指纹", what="一果多指纹")
        # --inputs-glob 分两次登记（各带一份输入）→ 单次各自通过，但两份缓存一起加载时必须判来源冲突
        dup_caches = []
        for i in (0, 1):
            info_i = identity.register(scn, os.path.join(tmp, f"cache_dup{i}"), engine_key="primary", protocol="s05",
                                       results_glob=os.path.join(tmp, "dup_results", "**", "*summary_confidence_sample_0.json"),
                                       inputs_glob=os.path.join(dup_dir, f"in_{i}.json"))
            assert info_i["registered"] == 1 and "provenance" in info_i, info_i
            dup_caches.append(info_i["cache"])
        _expect_error(identity.load_cache, dup_caches, needle="来源冲突", what="跨缓存一果多指纹")
        # 同一结果以相对路径与绝对路径分别登记 → 规范化后视为同一份文件，仍判来源冲突（不绕过检查）
        assert os.path.isabs(cache_rows[0]["result_path"]), cache_rows[0]["result_path"]  # 登记时写绝对路径
        rel_cache = os.path.join(tmp, "rel_cache.jsonl")
        cwd = os.getcwd()
        os.chdir(tmp)
        try:
            row_rel = dict(cache_rows[0])
            row_rel["fingerprint"] = "f" * 64  # 另一个输入指纹
            row_rel["result_path"] = os.path.relpath(cache_rows[0]["result_path"], tmp)
            with open(rel_cache, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(row_rel) + "\n")
            _expect_error(identity.load_cache, [cached["cache"], rel_cache],
                          needle="来源冲突", what="相对/绝对路径一果多指纹")
        finally:
            os.chdir(cwd)
        # 缓存里的 iptm 必须是有限数值，null/NaN/字符串一律不可用——v0.9.34 P2：这类行按**格式损坏**隔离
        # （只丢这一条、其余照常复用），不再整批中止；体检口径与加载器同源。
        for bad_val in (None, float("nan"), "0.5"):
            bad_cache = os.path.join(tmp, "bad_cache.jsonl")
            with open(bad_cache, "w", encoding="utf-8") as fh:
                row = dict(cache_rows[0])
                row["iptm"] = bad_val
                fh.write(json.dumps(row) + "\n")
            bad_probs: list = []
            assert identity.load_cache([bad_cache], problems=bad_probs) == {}, bad_val
            assert len(bad_probs) == 1 and bad_probs[0]["kind"] == "recoverable" and "iptm" in bad_probs[0]["reason"], \
                bad_probs
        # 旧指纹规则的缓存行不会匹配也不会报错（跳过）
        old_cache = os.path.join(tmp, "old_cache.jsonl")
        with open(old_cache, "w", encoding="utf-8") as fh:
            row = dict(cache_rows[0])
            row["format_version"] = 1
            fh.write(json.dumps(row) + "\n")
        assert identity.load_cache([old_cache]) == {}
        changed = next(r["result_path"] for r in cache_rows if r["job_name"].startswith("far--"))
        with open(changed, "w", encoding="utf-8") as fh:
            json.dump({"iptm": -999.0}, fh)
        _expect_error(identity.load_cache, [cached["cache"]], needle="内容已改变", what="结果文件改变")
        with open(changed, "w", encoding="utf-8") as fh:
            json.dump({"iptm": 0.1}, fh)

        # ---- 候选级打标：首轮 + 补跑归并为 1 条候选记录，seed 为统计单位 ----
        thr = {"scenario": scn.data["id"], "engine_key": "primary", "protocol": {"name": "s05", "seeds": [1000, 1001, 1002, 1003, 1004]},
               "status": "ready", "accepted": True,
               "thresholds": {"s05_discard": {"value": 0.5}, "s05_review": {"value": 0.8},
                              "s1_pool_floor": {"value": 0.45}, "s1_axis2_highconf": {"value": 0.75}}}
        globs = [os.path.join(tmp, "results", "**", "*summary_confidence_sample_0.json"),
                 os.path.join(tmp, "results_again", "**", "*summary_confidence_sample_0.json")]
        by_job = labeling.label(scn, thr, globs)
        assert len(by_job) == 7, [r["candidate"] for r in by_job]  # 兼容口径：按作业名 → 3 个候选被拆成 7 条
        rows = labeling.label(scn, thr, globs, requests=[request_path, second_req])
        assert len(rows) == 3, rows  # near / far / high 各一条，near_alias 复用 representative
        by_cand = {r["candidate"]: r for r in rows}
        assert by_cand["near"]["n_seeds"] == 3 and by_cand["near"]["n_readings"] == 4, by_cand["near"]
        assert by_cand["near"]["s05"] == "REVIEW" and by_cand["near"]["status"] == "OK"
        assert by_cand["far"]["n_seeds"] == 1 and by_cand["far"]["s05"] == "DROP" and by_cand["far"]["status"] == "LOW_SEEDS"
        assert by_cand["high"]["n_seeds"] == 3 and by_cand["high"]["s05"] == "PASS" and by_cand["high"]["s1_axis2_highconf"] is True
        assert by_cand["near"]["jobs"].count(";") == 2, by_cand["near"]  # 3 个作业名归并
        # 打标同样拒绝跨场景 / 跨引擎 / 临时表 / 未接受的表
        for bad in (dict(thr, scenario="other"), dict(thr, engine_key="nope"),
                    dict(thr, status="provisional"), dict(thr, accepted=False)):
            _expect_error(labeling.label, scn, bad, globs, what="打标阈值元数据")
        # --allow-unaccepted 只放行未接受，仍拒绝临时表
        labeling.label(scn, dict(thr, accepted=False), globs, allow_unaccepted=True)
        _expect_error(labeling.label, scn, dict(thr, status="provisional"), globs,
                      allow_unaccepted=True, needle="provisional", what="临时表探索性打标")
        # NaN 读数 → INCOMPLETE（不是 PASS 也不是 DROP）
        _fake_result(tmp, "nanjob", 1000, float("nan"), root="nan_out")
        nan_rows = labeling.label(scn, thr, [os.path.join(tmp, "nan_out", "**", "*summary_confidence_sample_0.json")])
        assert len(nan_rows) == 1 and nan_rows[0]["s05"] == "INCOMPLETE" and "非有限" in nan_rows[0]["reason"], nan_rows
        summ = labeling.summarize_labels(nan_rows)
        assert summ["INCOMPLETE"] == 1 and summ["PASS"] == 0, summ
        # 没有结果文件的作业 → 不出现在打标行里（而不是空 PASS）
        assert all(r["candidate"] != "near_alias" for r in rows)
        # ---- P0 回归：同一候选 ID 改过输入 → 两版 base_fingerprint 必须分别输出，不得混成一个中位数 ----
        new_fp = changed_reqs[0]["base_fingerprint"]
        old_fp = requests[0]["base_fingerprint"]
        assert new_fp != old_fp
        # 清单即预期集合：改过输入的新作业已排期但还没结果 → INCOMPLETE「已排期但无结果文件」，而不是消失
        rows_mix0 = labeling.label(scn, thr, globs, requests=[request_path, second_req, changed_plan["requests"]])
        miss = [r for r in rows_mix0 if r["candidate"] == "near" and r["base_fingerprint"] == new_fp]
        assert len(miss) == 1 and miss[0]["s05"] == "INCOMPLETE" and labeling.NO_RESULT in miss[0]["reason"], miss
        assert labeling.summarize_labels(rows_mix0)["no_result_jobs"] == ["near"]
        # 新输入出了结果（0.20/DROP）；旧输入 0.53/REVIEW —— 混用两份清单必须得到两行，而不是 0.55/REVIEW
        for req in changed_reqs:
            _fake_result(tmp, req["job_name"], req["seed"], 0.20, root="results_changed")
        changed_glob = os.path.join(tmp, "results_changed", "**", "*summary_confidence_sample_0.json")
        rows_mix = labeling.label(scn, thr, globs + [changed_glob],
                                  requests=[request_path, second_req, changed_plan["requests"]])
        near_rows = [r for r in rows_mix if r["candidate"] == "near"]
        assert len(near_rows) == 2, near_rows
        assert {r["base_fingerprint"] for r in near_rows} == {old_fp, new_fp}
        med = {r["base_fingerprint"]: (r["median_iptm"], r["s05"]) for r in near_rows}
        assert med[old_fp] == (0.53, "REVIEW") and med[new_fp] == (0.2, "DROP"), med
        assert all(abs(r["median_iptm"] - 0.55) > 0.01 for r in near_rows), "不同输入的读数被合并"
        summ = labeling.summarize_labels(rows_mix)
        assert list(summ["multi_version_candidates"]) == ["near"], summ
        # 只传一版清单 = 选定该版本（不会把另一版的结果拉进来）
        rows_old_only = labeling.label(scn, thr, globs + [changed_glob], requests=[request_path, second_req])
        assert len([r for r in rows_old_only if r["candidate"] == "near"]) == 1
        # ---- CLI：整批没有匹配结果 → rc=1，且 --csv 只写表头覆盖旧文件 ----
        thr_path = os.path.join(tmp, "thr.json")
        json.dump(thr, open(thr_path, "w"))
        stale_csv = os.path.join(tmp, "labels_stale.csv")
        with open(stale_csv, "w", encoding="utf-8") as fh:
            fh.write("stale,content\nmust,vanish\n")
        import contextlib
        import io
        from .. import cli
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc = cli.main(["label", "--scenario", scene, "--set", "SELFTEST_TMP=" + tmp,
                           "--thresholds", thr_path, "--protocol", "s05",
                           "--results", os.path.join(tmp, "no_such_dir", "**", "*.json"), "--csv", stale_csv])
        assert rc == 1, rc
        assert "没有任何可打标" in buf.getvalue()
        stale = open(stale_csv, encoding="utf-8").read()
        assert stale.startswith("candidate,base_fingerprint,") and "stale" not in stale, stale
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc = cli.main(["label", "--scenario", scene, "--set", "SELFTEST_TMP=" + tmp,
                           "--thresholds", thr_path, "--protocol", "s05", "--results", *globs,
                           "--requests", request_path, "--requests", second_req,
                           "--requests", changed_plan["requests"]])
        assert rc == 0 and "多个输入版本" in buf.getvalue(), buf.getvalue()[-600:]

        # ---- P1 回归：重复 seed 不改变晋级判断（调度与打标共用「同 seed 先取中位，再对 seed 取中位」）----
        sched_cfg = scn.data["scheduling"]["protocols"]["s05"]
        sched_cfg["initial_seeds"] = 3
        rep_csv = os.path.join(tmp, "rep.csv")
        with open(rep_csv, "w", encoding="utf-8") as fh:
            fh.write("id,sequence\nrep,M" + "A" * 108 + "GG\n")
        rep_plan = scheduling.plan(scn, rep_csv, os.path.join(tmp, "rep_plan"), protocol="s05")
        assert rep_plan["submissions"] == 3, rep_plan
        with open(rep_plan["requests"], encoding="utf-8") as fh:
            rep_by_seed = {r["seed"]: r for r in (json.loads(line) for line in fh if line.strip())}
        rep_globs, rep_caches = [], []
        for i in range(3):  # seed 1000 重复跑 3 次，读数都是 0.90
            root = f"rep_run{i}"
            _fake_result(tmp, rep_by_seed[1000]["job_name"], 1000, 0.90, root=root)
            rep_globs.append(os.path.join(tmp, root, "**", "*summary_confidence_sample_0.json"))
            info = identity.register(scn, os.path.join(tmp, f"rep_cache{i}"), engine_key="primary", protocol="s05",
                                     results_glob=rep_globs[-1], requests=[rep_plan["requests"]])
            rep_caches.append(info["cache"])
        for s in (1001, 1002):  # 其余两个 seed 各 0.20
            _fake_result(tmp, rep_by_seed[s]["job_name"], s, 0.20, root="rep_run9")
        rep_globs.append(os.path.join(tmp, "rep_run9", "**", "*summary_confidence_sample_0.json"))
        rep_caches.append(identity.register(scn, os.path.join(tmp, "rep_cache9"), engine_key="primary", protocol="s05",
                                            results_glob=rep_globs[-1], requests=[rep_plan["requests"]])["cache"])
        rep2 = scheduling.plan(scn, rep_csv, os.path.join(tmp, "rep_plan2"), protocol="s05", cache_paths=rep_caches)
        with open(rep2["decisions"], encoding="utf-8") as fh:
            rep_dec = next(r for r in csv.DictReader(fh) if r["id"] == "rep")
        # 旧版把 5 次读数一起取中位 → 0.90 误判晋级；现在 seed 为单位 → 0.20，不晋级
        assert float(rep_dec["cached_iptm_median"]) == 0.2 and rep_dec["decision"] == "reuse_complete", rep_dec
        assert rep_dec["n_cached"] == "5" and rep_dec["n_seeds_cached"] == "3", rep_dec  # 重复次数另行记录
        rep_rows = labeling.label(scn, thr, rep_globs, requests=[rep_plan["requests"]])
        assert len(rep_rows) == 1 and rep_rows[0]["median_iptm"] == 0.2 and rep_rows[0]["s05"] == "DROP", rep_rows
        assert rep_rows[0]["n_seeds"] == 3 and rep_rows[0]["n_readings"] == 5, rep_rows[0]  # 与调度同口径

        # ---- P1 回归：排了 3 个 seed 只返回 2 个 → PENDING（待完成），不判 PASS；首轮单 seed 分诊保留 ----
        part_csv = os.path.join(tmp, "part.csv")
        with open(part_csv, "w", encoding="utf-8") as fh:
            fh.write("id,sequence\npart,M" + "A" * 107 + "GGG\n")
        part_plan = scheduling.plan(scn, part_csv, os.path.join(tmp, "part_plan"), protocol="s05")
        assert part_plan["submissions"] == 3, part_plan
        for s in (1000, 1001):
            req = next(r for r in (json.loads(line) for line in open(part_plan["requests"], encoding="utf-8") if line.strip())
                       if r["seed"] == s)
            _fake_result(tmp, req["job_name"], s, 0.95, root="part_run")
        part_rows = labeling.label(scn, thr, [os.path.join(tmp, "part_run", "**", "*.json")],
                                   requests=[part_plan["requests"]])
        assert len(part_rows) == 1, part_rows
        part = part_rows[0]
        assert part["n_expected_seeds"] == 3 and part["n_seeds"] == 2, part
        assert part["s05"] == "PENDING" and part["status"] == "PENDING" and part["missing_seeds"] == "1002", part
        assert "补跑未齐" in part["reason"], part
        # PENDING 不给 S1 晋级信号：下游若只筛 s1_* 两列，不能提前推进未完成的候选（中位数保留供查看）
        assert part["s1_in_pool"] is None and part["s1_axis2_highconf"] is None, part
        assert part["median_iptm"] == 0.95, part
        summ = labeling.summarize_labels(part_rows)
        assert summ["PENDING"] == 1 and summ["PASS"] == 0 and summ["pending_jobs"] == ["part"], summ

        # ---- P1 回归：结果放错目录（把 seed 1002 的输出塞进 seed 1000 的作业目录）不认领任何预期 seed ----
        req1000 = next(r for r in (json.loads(line) for line in open(part_plan["requests"], encoding="utf-8") if line.strip())
                       if r["seed"] == 1000)
        req1002 = next(r for r in (json.loads(line) for line in open(part_plan["requests"], encoding="utf-8") if line.strip())
                       if r["seed"] == 1002)
        wrong_dir = os.path.join(tmp, "misplaced_run", "primary_out", "g0", req1000["job_name"],
                                 "seed_1002", "predictions")
        os.makedirs(wrong_dir)
        with open(os.path.join(wrong_dir, f"{req1002['job_name']}_summary_confidence_sample_0.json"), "w") as fh:
            json.dump({"iptm": 0.99}, fh)
        mis_glob = os.path.join(tmp, "misplaced_run", "**", "*summary_confidence_sample_0.json")
        mis_rows = labeling.label(scn, thr, [os.path.join(tmp, "part_run", "**", "*.json"), mis_glob],
                                  requests=[part_plan["requests"]])
        mis = mis_rows[0]
        # 旧版：目录里的 job 名命中清单 → 认领 seed 1002 → 3/3 PASS；现在核对 seed → 仍是 PENDING
        assert mis["s05"] == "PENDING" and mis["n_seeds"] == 2 and mis["missing_seeds"] == "1002", mis
        assert mis["n_misplaced"] == 1 and "放错目录" in mis["reason"], mis
        assert mis["s1_in_pool"] is None and mis["s1_axis2_highconf"] is None, mis
        assert labeling.summarize_labels(mis_rows)["misplaced_jobs"] == ["part"]
        # 几何同样不认领放错目录的结果：job 仍按缺结果合成记录
        recs_mis = geometry.collect_records(scn, os.path.join(tmp, "misplaced_run"),
                                            requests=[part_plan["requests"]])
        assert len(recs_mis) == 3 and all(r["missing_result"] for r in recs_mis), recs_mis

        # 补齐最后一个 seed → 恢复正常打标（S1 判定随之给出）
        req = next(r for r in (json.loads(line) for line in open(part_plan["requests"], encoding="utf-8") if line.strip())
                   if r["seed"] == 1002)
        _fake_result(tmp, req["job_name"], 1002, 0.95, root="part_run2")
        part_rows = labeling.label(scn, thr, [os.path.join(tmp, "part_run", "**", "*.json"),
                                              os.path.join(tmp, "part_run2", "**", "*.json")],
                                   requests=[part_plan["requests"]])
        assert part_rows[0]["s05"] == "PASS" and part_rows[0]["n_seeds"] == 3, part_rows
        assert part_rows[0]["s1_in_pool"] is True and part_rows[0]["s1_axis2_highconf"] is True, part_rows[0]
        sched_cfg["initial_seeds"] = 1  # 恢复：首轮单 seed 分诊口径不受影响

        # ---- P2 回归：重叠的 --results 路径按规范化文件路径去重，不同文件的独立重复测量保留 ----
        # far 只有 seed 1000：results/ 0.10 与 results_again/ 0.11 两份独立读数 → 中位 0.105
        far_glob = os.path.join(tmp, "results", "far--s05--primary--seed1000--*",
                                "seed_1000", "predictions", "*.json")
        ov_rows = labeling.label(scn, thr, [os.path.join(tmp, "results", "**", "*.json"), far_glob,
                                            os.path.join(tmp, "results_again", "**", "*.json")],
                                 requests=[request_path, second_req])
        far_ov = next(r for r in ov_rows if r["candidate"] == "far")
        # 旧版：far_glob 与 results/** 重叠 → 0.10 被计两遍 → 中位 0.10；现在按路径去重 → 0.105
        assert far_ov["n_readings"] == 2 and abs(far_ov["median_iptm"] - 0.105) < 1e-9, far_ov
        no_overlap = labeling.label(scn, thr, [os.path.join(tmp, "results", "**", "*.json"),
                                               os.path.join(tmp, "results_again", "**", "*.json")],
                                    requests=[request_path, second_req])
        assert next(r for r in no_overlap if r["candidate"] == "far")["median_iptm"] == far_ov["median_iptm"]

        # ---- P2 回归：显式空清单 ≠ 省略 --requests；空跑覆盖旧报告 ----
        empty_manifest = os.path.join(tmp, "empty_requests.jsonl")
        open(empty_manifest, "w").close()
        assert labeling.label(scn, thr, globs, requests=[empty_manifest]) == []  # 不读目录里 near/far/high 的结果
        assert len(labeling.label(scn, thr, globs)) == 7  # 省略清单 = 按作业名的兼容口径
        assert geometry.collect_records(scn, os.path.join(tmp, "results"), requests=[empty_manifest]) == []
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc = cli.main(["label", "--scenario", scene, "--set", "SELFTEST_TMP=" + tmp,
                           "--thresholds", thr_path, "--protocol", "s05", "--results", *globs,
                           "--requests", empty_manifest, "--csv", stale_csv])
        assert rc == 1 and "空清单" in buf.getvalue() and "没有任何可打标" in buf.getvalue(), buf.getvalue()
        assert "stale" not in open(stale_csv, encoding="utf-8").read()
        geom_out = os.path.join(tmp, "geom_out")
        os.makedirs(geom_out)
        stale_geom = os.path.join(geom_out, "geometry_summary.csv")
        with open(stale_geom, "w", encoding="utf-8") as fh:
            fh.write("stale\n1\n")
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc = cli.main(["geometry", "--scenario", scene, "--set", "SELFTEST_TMP=" + tmp,
                           "--root", os.path.join(tmp, "results"), "--requests", empty_manifest, "--out", geom_out])
        assert rc == 1 and "空清单" in buf.getvalue() and "旧报告" in buf.getvalue(), buf.getvalue()
        assert "stale" not in open(stale_geom, encoding="utf-8").read()
        assert os.path.isfile(os.path.join(geom_out, "geometry_report.md"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ============================================================
# 6b) 双引擎共用一份计划：分别登记缓存
# ============================================================
def _test_dual_engine_cache() -> None:
    from .. import identity, scheduling
    tmp = tempfile.mkdtemp(prefix="pdd_dual_")
    try:
        data = _synthetic_scenario_dict()
        data["engines"]["orthogonal"] = {"name": "DemoOD", "dialect": "opendde", "top_level": "list",
                                         "msa_mode": "query_only", "results": {"layout": "opendde"}}
        data["protocols"]["s1"] = {"engines": ["primary", "orthogonal"], "seeds": 3, "samples": 1, "assembly": "binary"}
        data["scheduling"] = {"protocols": {"s1": {"initial_seeds": 1}}}
        data["gates"] = {"s05": {"source": "s00"}, "s1": {"source": "s00"}}
        scene = _write_scene(tmp, data)
        scn = Scenario.load(scene, overrides={"SELFTEST_TMP": tmp})
        cand = os.path.join(tmp, "cand.csv")
        with open(cand, "w", encoding="utf-8") as fh:
            fh.write("id,sequence\ndual,M" + "A" * 109 + "\n")
        plan = scheduling.plan(scn, cand, os.path.join(tmp, "plan"), protocol="s1")
        assert plan["submissions"] == 2, plan  # Mol-1 与 OpenDDE 各 1 个作业
        with open(plan["requests"], encoding="utf-8") as fh:
            reqs = [json.loads(line) for line in fh if line.strip()]
        assert {r["engine_key"] for r in reqs} == {"primary", "orthogonal"}
        for req in reqs:
            _fake_result(tmp, req["job_name"], req["seed"], 0.61, root=f"results_{req['engine_key']}")
        caches = {}
        for ekey in ("primary", "orthogonal"):
            info = identity.register(scn, os.path.join(tmp, f"cache_{ekey}"), engine_key=ekey, protocol="s1",
                                     results_glob=os.path.join(tmp, f"results_{ekey}", "**", "*summary_confidence_sample_0.json"),
                                     requests=[plan["requests"]])
            assert info["registered"] == 1 and not info["missing"], info  # 旧版：另一引擎的行用当前引擎重算指纹 → 误报
            caches[ekey] = info["cache"]
        # 同一候选两个引擎的指纹不同（引擎进入身份），两份缓存可同时加载、互不冲突
        rows_p = identity.load_cache([caches["primary"]])
        rows_o = identity.load_cache([caches["orthogonal"]])
        fp_p = next(iter(rows_p)); fp_o = next(iter(rows_o))
        assert fp_p != fp_o
        assert set(identity.load_cache([caches["primary"], caches["orthogonal"]])) == {fp_p, fp_o}
        # 清单里没有该引擎/协议的作业 → 明确报错，而不是静默登记 0 条
        _expect_error(identity.register, scn, os.path.join(tmp, "cache_none"), engine_key="primary", protocol="s05",
                      results_glob=os.path.join(tmp, "results_primary", "**", "*.json"),
                      requests=[plan["requests"]], needle="没有引擎", what="清单无该协议作业")
        # 双引擎结果也能各自按候选 × 引擎归并打标（同一候选两条记录，engine_key 不同）
        thr = {"scenario": scn.data["id"], "status": "ready", "accepted": True,
               "protocol": {"name": "s1", "seeds": [1000, 1001, 1002]},
               "thresholds": {"s05_discard": {"value": 0.5}, "s05_review": {"value": 0.8}}}
        rows = labeling.label(scn, thr, [os.path.join(tmp, "results_primary", "**", "*.json")],
                              requests=[plan["requests"]])
        assert len(rows) == 1 and rows[0]["engine_key"] == "primary" and rows[0]["s05"] == "REVIEW", rows
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
# ============================================================
# 6c) 评估清单：已复用的历史作业 + 新提交作业 → label / geometry 不漏算复用的 seed
# ============================================================
def _test_evaluation_manifest() -> None:
    from .. import identity, scheduling
    tmp = tempfile.mkdtemp(prefix="pdd_eval_")
    try:
        data = _synthetic_scenario_dict()
        data["gates"] = {"s05": {"discard": 0.5, "review": 0.8, "source": "s00"}, "s1": {"source": "s00"}}
        data["scheduling"] = {"protocols": {"s05": {
            "initial_seeds": 1, "promotion_gate": "s05_review", "promotion_seeds": 5}}}
        scene = _write_scene(tmp, data)
        scn = Scenario.load(scene, overrides={"SELFTEST_TMP": tmp})
        cand = os.path.join(tmp, "cand.csv")
        with open(cand, "w", encoding="utf-8") as fh:
            fh.write("id,sequence\nev,M" + "A" * 108 + "GG\n")
        thr = {"scenario": scn.data["id"], "engine_key": "primary", "protocol": {"name": "s05",
               "seeds": [1000, 1001, 1002, 1003, 1004]}, "status": "ready", "accepted": True,
               "thresholds": {"s05_discard": {"value": 0.5}, "s05_review": {"value": 0.8}}}
        # 首轮：1 个作业，结果落在「历史目录」hist/ 并登记进缓存
        first = scheduling.plan(scn, cand, os.path.join(tmp, "p1"), protocol="s05")
        assert first["submissions"] == 1 and first["evaluation_jobs"] == 1 and first["evaluation_reused_jobs"] == 0
        reqs1 = [json.loads(line) for line in open(first["requests"], encoding="utf-8") if line.strip()]
        ev1 = [json.loads(line) for line in open(first["evaluation"], encoding="utf-8") if line.strip()]
        assert len(ev1) == 1 and ev1[0]["reused"] is False and ev1[0]["job_name"] == reqs1[0]["job_name"]
        _fake_result(tmp, reqs1[0]["job_name"], 1000, 0.90, root="hist")
        hist_glob = os.path.join(tmp, "hist", "**", "*summary_confidence_sample_0.json")
        cache = identity.register(scn, os.path.join(tmp, "cache"), engine_key="primary", protocol="s05",
                                  results_glob=hist_glob, requests=[first["requests"]])["cache"]
        # 第二轮：复用 seed 1000（0.90 ≥ 复核线 → 晋级补至 5），提交其余 4 个
        second = scheduling.plan(scn, cand, os.path.join(tmp, "p2"), protocol="s05", cache_paths=[cache])
        assert second["submissions"] == 4 and second["evaluation_jobs"] == 5 \
            and second["evaluation_reused_jobs"] == 1, second
        reqs2 = [json.loads(line) for line in open(second["requests"], encoding="utf-8") if line.strip()]
        ev2 = [json.loads(line) for line in open(second["evaluation"], encoding="utf-8") if line.strip()]
        reused = [r for r in ev2 if r["reused"]]
        assert len(reused) == 1 and reused[0]["seed"] == 1000 and reused[0]["job_name"] == reqs1[0]["job_name"]
        assert os.path.isabs(reused[0]["result_path"]) and reused[0]["result_path"].startswith(os.path.join(tmp, "hist"))
        assert reused[0]["result_sha256"] == identity.file_sha256(reused[0]["result_path"])
        assert sum(1 for r in ev2 if not r["reused"]) == 4 and all(r.get("input") for r in ev2 if not r["reused"])
        assert {r["seed"] for r in ev2} == {1000, 1001, 1002, 1003, 1004}
        # 新提交作业的结果落在 new/：1001/1002 = 0.90，1003/1004 = 0.40
        for r in reqs2:
            _fake_result(tmp, r["job_name"], r["seed"], 0.90 if r["seed"] in (1001, 1002) else 0.40, root="new")
        new_glob = os.path.join(tmp, "new", "**", "*summary_confidence_sample_0.json")
        # 只拿提交清单打标 → 4/4、中位 0.65 / REVIEW：漏掉了复用的 seed 1000
        sub_rows = labeling.label(scn, thr, [new_glob], requests=[second["requests"]])
        assert sub_rows[0]["n_seeds"] == 4 and sub_rows[0]["s05"] == "REVIEW", sub_rows
        # 拿评估清单打标：历史目录不在 --results 范围内也自动纳入 → 5/5、中位 0.90 / PASS
        evr = labeling.label(scn, thr, [new_glob], requests=[second["evaluation"]])[0]
        assert evr["n_seeds"] == 5 and evr["n_expected_seeds"] == 5 and evr["n_readings"] == 5, evr
        assert evr["median_iptm"] == 0.9 and evr["s05"] == "PASS" and evr["s1_axis2_highconf"] is None, evr
        # 历史目录也在 --results 里 → 同一文件只计一次
        both = labeling.label(scn, thr, [new_glob, hist_glob], requests=[second["evaluation"]])[0]
        assert both["n_readings"] == 5 and both["median_iptm"] == 0.9, both
        # 几何：--root 只给 new/，历史复用结果照样纳入（5 条记录，不重复、不合成缺结果）
        recs = geometry.collect_records(scn, os.path.join(tmp, "new"), requests=[second["evaluation"]])
        assert len(recs) == 5 and not any(r["missing_result"] for r in recs), recs
        assert sum(1 for r in recs if r["structure"] is None) == 5  # 合成结果没有 CIF → 评估时 INCOMPLETE
        # 全部命中缓存 → requests.jsonl 为空，evaluation.jsonl 仍有全部 5 个作业
        cache2 = identity.register(scn, os.path.join(tmp, "cache2"), engine_key="primary", protocol="s05",
                                   results_glob=new_glob, requests=[second["requests"]])["cache"]
        third = scheduling.plan(scn, cand, os.path.join(tmp, "p3"), protocol="s05", cache_paths=[cache, cache2])
        assert third["submissions"] == 0 and os.path.getsize(third["requests"]) == 0, third
        assert third["evaluation_jobs"] == 5 and third["evaluation_reused_jobs"] == 5, third
        all_hit = labeling.label(scn, thr, [], requests=[third["evaluation"]])
        assert len(all_hit) == 1 and all_hit[0]["n_seeds"] == 5 and all_hit[0]["s05"] == "PASS", all_hit
        assert labeling.label(scn, thr, [], requests=[third["requests"]]) == []  # 空提交清单 = 无计划作业
        # CLI：schedule 提示两份清单的用途；label 报告自动纳入的历史结果数
        import contextlib
        import io
        from .. import cli
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc = cli.main(["schedule", "--scenario", scene, "--set", "SELFTEST_TMP=" + tmp, "--protocol", "s05",
                           "--candidates", cand, "--cache", cache, "--cache", cache2, "--out", os.path.join(tmp, "p4")])
        assert rc == 0 and "evaluation.jsonl" in buf.getvalue() and "漏算" in buf.getvalue(), buf.getvalue()[-500:]
        thr_path = os.path.join(tmp, "thr.json")
        json.dump(thr, open(thr_path, "w"))
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc = cli.main(["label", "--scenario", scene, "--set", "SELFTEST_TMP=" + tmp, "--thresholds", thr_path,
                           "--results", new_glob, "--requests", second["evaluation"]])
        assert rc == 0 and "已自动纳入 1 份历史复用结果" in buf.getvalue(), buf.getvalue()
        # 历史结果文件被删 → 该 seed 按缺结果处理 → PENDING（缺 seed 1000），不拿别的读数顶替
        os.remove(reused[0]["result_path"])
        gone = labeling.label(scn, thr, [new_glob], requests=[second["evaluation"]])[0]
        assert gone["s05"] == "PENDING" and gone["n_seeds"] == 4 and gone["missing_seeds"] == "1000", gone
        # 历史结果内容被改（与登记时的 sha 不一致）→ 拒绝，与 load_cache 同口径
        _fake_result(tmp, reqs1[0]["job_name"], 1000, 0.10, root="hist")
        _expect_error(labeling.label, scn, thr, [new_glob], requests=[second["evaluation"]],
                      needle="内容已改变", what="历史复用结果被改")
        _expect_error(geometry.collect_records, scn, os.path.join(tmp, "new"), requests=[second["evaluation"]],
                      needle="内容已改变", what="几何读到被改的历史结果")
        # cache 不接受评估清单（历史复用作业无 input）
        _expect_error(identity.register, scn, os.path.join(tmp, "cache_ev"), engine_key="primary", protocol="s05",
                      results_glob=new_glob, requests=[second["evaluation"]], needle="没有 input", what="cache 误用评估清单")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ============================================================
# 6d) 历史多 seed 单作业 + 已登记路径白名单 + CIF 完整编号匹配
# ============================================================
def _test_multi_seed_history() -> None:
    from .. import identity, results as R, scheduling
    tmp = tempfile.mkdtemp(prefix="pdd_hist_")
    try:
        data = _synthetic_scenario_dict()
        data["gates"] = {"s05": {"discard": 0.5, "review": 0.8, "source": "s00"}, "s1": {"source": "s00"}}
        data["scheduling"] = {"protocols": {"s05": {
            "initial_seeds": 1, "promotion_gate": "s05_review", "promotion_seeds": 5}}}
        scene = _write_scene(tmp, data)
        scn = Scenario.load(scene, overrides={"SELFTEST_TMP": tmp})
        cand = os.path.join(tmp, "cand.csv")
        with open(cand, "w", encoding="utf-8") as fh:
            fh.write("id,sequence\nhist,M" + "A" * 106 + "GGG\n")
        thr = {"scenario": scn.data["id"], "engine_key": "primary", "protocol": {"name": "s05",
               "seeds": [1000, 1001, 1002, 1003, 1004]}, "status": "ready", "accepted": True,
               "thresholds": {"s05_discard": {"value": 0.5}, "s05_review": {"value": 0.8}}}

        # ---- 构造「一个历史作业名下有两个 seed」：旧式输入一份 JSON、modelSeeds 两个，经 --inputs-glob 登记 ----
        hist_name = "hist_legacy_job"
        hist_input = os.path.join(tmp, "hist_inputs")
        os.makedirs(hist_input)
        job = engine_inputs.build_job(scn, name=hist_name, engine_key="primary", assembly_name="binary",
                                      seeds=[1000, 1001], design_sequence="M" + "A" * 106 + "GGG",
                                      msa_dir=os.path.join(hist_input, "msa"))
        engine_inputs.dump_job(job, scn.engine("primary"), os.path.join(hist_input, "hist.json"))
        hist_glob = os.path.join(tmp, "hist_out", "**", "*summary_confidence_sample_0.json")
        _fake_result(tmp, hist_name, 1000, 0.80, root="hist_out")   # ≥ 复核线 → 触发晋级补至 5
        _fake_result(tmp, hist_name, 1001, 0.80, root="hist_out")
        cache = identity.register(scn, os.path.join(tmp, "cache"), engine_key="primary", protocol="s05",
                                  results_glob=hist_glob,
                                  inputs_glob=os.path.join(hist_input, "*.json"))["cache"]
        with open(cache, encoding="utf-8") as fh:
            crows = [json.loads(line) for line in fh if line.strip()]
        assert len(crows) == 2 and {r["seed"] for r in crows} == {1000, 1001}
        assert len({r["job_name"] for r in crows}) == 1 and len({r["fingerprint"] for r in crows}) == 2, \
            "历史多 seed 单作业：一个作业名对应多个逐 seed 不同的指纹"

        # ---- P1-a：旧版 load_request_map 按作业名建索引 → 同名多指纹 → 拒绝整份清单 ----
        plan = scheduling.plan(scn, cand, os.path.join(tmp, "plan"), protocol="s05", cache_paths=[cache])
        assert plan["submissions"] == 3 and plan["evaluation_reused_jobs"] == 2, plan
        ev = [json.loads(line) for line in open(plan["evaluation"], encoding="utf-8") if line.strip()]
        reused_rows = [r for r in ev if r["reused"]]
        assert len(reused_rows) == 2 and {r["seed"] for r in reused_rows} == {1000, 1001}
        assert len({r["job_name"] for r in reused_rows}) == 1
        # 清单索引不再因同名多 seed 而拒绝；仅「同一 (引擎, 协议, 作业名, seed) 对应不同指纹」才拒
        job_map = labeling.load_request_map([plan["evaluation"]])
        assert len(job_map) == 5, job_map
        same_key_dup = os.path.join(tmp, "dup.jsonl")
        with open(same_key_dup, "w", encoding="utf-8") as fh:
            a = dict(reused_rows[0]); b = dict(reused_rows[0], fingerprint="f" * 64)
            fh.write(json.dumps(a) + "\n" + json.dumps(b) + "\n")
        _expect_error(labeling.load_request_map, [same_key_dup], needle="对应多个输入指纹", what="同四元组不同指纹")
        for req in [r for r in ev if not r["reused"]]:
            _fake_result(tmp, req["job_name"], req["seed"], 0.80, root="new_out")
        new_glob = os.path.join(tmp, "new_out", "**", "*summary_confidence_sample_0.json")
        # label：同名多 seed 历史作业可评估，5/5
        rows = labeling.label(scn, thr, [new_glob], requests=[plan["evaluation"]])
        assert len(rows) == 1, rows
        assert rows[0]["n_seeds"] == 5 and rows[0]["n_expected_seeds"] == 5, rows[0]
        assert rows[0]["median_iptm"] == 0.8 and rows[0]["s05"] == "PASS", rows[0]
        assert rows[0]["n_misplaced"] == 0 and rows[0]["n_unregistered"] == 0, rows[0]
        # geometry：同样不再拒绝整份清单；5 条记录，其中 2 条是历史复用（合成结果无 CIF → 评估时 INCOMPLETE）
        recs = geometry.collect_records(scn, os.path.join(tmp, "new_out"), requests=[plan["evaluation"]])
        assert len(recs) == 5 and not any(r["missing_result"] for r in recs), recs
        assert sum(1 for r in recs if r["job"] == hist_name) == 2, recs
        assert {(r["job"], r["seed"]) for r in recs if r["job"] == hist_name} == {(hist_name, 1000), (hist_name, 1001)}

        # ---- P1-b：未登记的同名同 seed 文件不能混入历史复用结果，也不能顶替已登记文件 ----
        # 在另一个目录放一份同名同 seed（1000）的未登记结果，读数 0.10
        _fake_result(tmp, hist_name, 1000, 0.10, root="rogue_out")
        rogue_glob = os.path.join(tmp, "rogue_out", "**", "*summary_confidence_sample_0.json")
        # 旧版：扫描范围覆盖 rogue 目录 → 0.10 被当成 seed 1000 的独立读数 → 与 0.80 取中位 0.45 → REVIEW
        rows_rogue = labeling.label(scn, thr, [new_glob, rogue_glob], requests=[plan["evaluation"]])
        r0 = rows_rogue[0]
        assert r0["median_iptm"] == 0.8 and r0["s05"] == "PASS", r0
        assert r0["n_seeds"] == 5 and r0["n_readings"] == 5, r0
        assert r0["n_unregistered"] == 1 and "未登记" in r0["reason"], r0
        assert labeling.summarize_labels(rows_rogue)["unregistered_jobs"] == ["hist"]
        # 几何同样不认 rogue 文件：--root 只有 rogue_out，历史复用靠清单里已登记的路径纳入
        recs_rogue = geometry.collect_records(scn, os.path.join(tmp, "rogue_out"), requests=[plan["evaluation"]])
        r1000 = [r for r in recs_rogue if r["job"] == hist_name and r["seed"] == 1000]
        assert len(r1000) == 1 and r1000[0]["summary"]["iptm"] == 0.80, r1000  # 用的是已登记文件，不是 rogue 的 0.10
        assert not any(r["summary"] is not None and r["summary"].get("iptm") == 0.10 for r in recs_rogue), recs_rogue
        # 新提交的 3 个结果在 new_out（不在 --root 下）→ 按缺结果合成记录；两个历史 seed 已纳入
        assert sum(1 for r in recs_rogue if r["missing_result"]) == 3, recs_rogue
        assert {r["seed"] for r in recs_rogue if r["missing_result"]} == {1002, 1003, 1004}
        # 删除已登记文件：rogue 不能顶替，seed 1000 按缺结果处理 → PENDING（缺 1000）
        reg_path = next(p for p, _ in labeling.reused_results([plan["evaluation"]]))
        os.remove(reg_path)
        rows_gone = labeling.label(scn, thr, [new_glob, rogue_glob], requests=[plan["evaluation"]])[0]
        assert rows_gone["s05"] == "PENDING" and rows_gone["n_seeds"] == 4, rows_gone
        assert rows_gone["missing_seeds"] == "1000", rows_gone
        assert rows_gone["s1_in_pool"] is None and rows_gone["s1_axis2_highconf"] is None, rows_gone
        assert rows_gone["n_unregistered"] == 1, rows_gone  # rogue 仍被忽略，不顶替
        recs_gone = geometry.collect_records(scn, os.path.join(tmp, "new_out"), requests=[plan["evaluation"]])
        gone = [r for r in recs_gone if r["job"] == hist_name and r["seed"] == 1000]
        assert len(gone) == 1 and gone[0]["missing_result"] is True, recs_gone  # 合成缺结果，不拿 rogue 顶替

        # ---- 旧式无 seed 的清单行（兼容）：新提交行不带 seed 时 geometry 不合成多余的缺结果记录 ----
        legacy = os.path.join(tmp, "legacy.jsonl")
        with open(legacy, "w", encoding="utf-8") as fh:
            for r in ev:
                r2 = dict(r)
                if not r2["reused"]:
                    r2.pop("seed", None)
                fh.write(json.dumps(r2) + "\n")
        recs_leg = geometry.collect_records(scn, os.path.join(tmp, "new_out"), requests=[legacy])
        assert len(recs_leg) == 5, recs_leg  # 无 seed 的 3 行已被结果覆盖；只补已登记文件被删的 seed 1000
        assert {r["seed"] for r in recs_leg if r["missing_result"]} == {1000}, recs_leg

        # ---- P2：CIF 按完整编号匹配（sample 1 缺 CIF、目录里有 sample 10 的 CIF）----
        od = {"name": "DemoOD", "dialect": "opendde", "top_level": "list", "msa_mode": "query_only",
              "results": {"layout": "opendde"}}
        ms_dir = os.path.join(tmp, "idx_out", "primary_out", "g0", "jobIX", "seed_1000", "predictions")
        os.makedirs(ms_dir)
        for smp in (1, 10):
            with open(os.path.join(ms_dir, f"jobIX_summary_confidence_sample_{smp}.json"), "w") as fh:
                json.dump({"iptm": 0.5}, fh)
        open(os.path.join(ms_dir, "jobIX_sample_10.cif"), "w").close()
        ixx = {r["sample"]: r for r in R.scan_records(os.path.join(tmp, "idx_out"), od, sample=None)
               if r["job"] == "jobIX"}
        assert set(ixx) == {1, 10}, ixx
        # 旧版：子串 "_sample_1" 命中 "_sample_10" → sample 1 拿到 sample 10 的 CIF
        assert ixx[1]["structure"] is None, ixx
        assert ixx[10]["structure"] and ixx[10]["structure"].endswith("jobIX_sample_10.cif"), ixx
        assert R._sample_index("a_sample_10.cif") == 10 and R._sample_index("a_model.cif") is None
        # ---- v0.9.31 P1：同编号 CIF 混入别的作业（共用目录 / 拷错位置）----
        # ① 目录里只有「别的作业」的同编号 CIF、本作业的 CIF 不在 → 不拿别家文件顶替（修复前：sorted 首个）
        os.remove(os.path.join(ms_dir, "jobIX_sample_10.cif"))
        open(os.path.join(ms_dir, "jobOTHER_sample_10.cif"), "w").close()
        ix2 = {r["sample"]: r for r in R.scan_records(os.path.join(tmp, "idx_out"), od, sample=None)
               if r["job"] == "jobIX"}
        assert ix2[10]["structure"] is None, ix2[10]
        # ② 本作业与别作业的同编号 CIF 都在 → 按作业名前缀精确认领本作业那份
        open(os.path.join(ms_dir, "jobIX_sample_10.cif"), "w").close()
        ix3 = {r["sample"]: r for r in R.scan_records(os.path.join(tmp, "idx_out"), od, sample=None)
               if r["job"] == "jobIX"}
        assert ix3[10]["structure"] and ix3[10]["structure"].endswith("jobIX_sample_10.cif"), ix3[10]
        # ③ 同前缀的变体（带本作业前缀、编号也对，但不是标准文件名）不算结构：标准名在就取标准名，
        #    标准名不在就留空（v0.9.32：只认精确 `<job>_sample_<n>.cif`，不再用 startswith）
        os.remove(os.path.join(ms_dir, "jobOTHER_sample_10.cif"))
        variant = os.path.join(ms_dir, "jobIX_sample_10_copy.cif")
        open(variant, "w").close()
        ix4 = {r["sample"]: r for r in R.scan_records(os.path.join(tmp, "idx_out"), od, sample=None)
               if r["job"] == "jobIX"}
        assert ix4[10]["structure"] and ix4[10]["structure"].endswith("jobIX_sample_10.cif"), ix4[10]
        os.remove(os.path.join(ms_dir, "jobIX_sample_10.cif"))
        ix5 = {r["sample"]: r for r in R.scan_records(os.path.join(tmp, "idx_out"), od, sample=None)
               if r["job"] == "jobIX"}
        assert ix5[10]["structure"] is None, ix5[10]
        # ④ 作业名错配（v0.9.32 P1）：目录作业名 ≠ summary 文件名 → 不认领并记下两边名字
        mis_dir = os.path.join(tmp, "idx_out", "primary_out", "g0", "jobM", "seed_1000", "predictions")
        os.makedirs(mis_dir)
        with open(os.path.join(mis_dir, "jobM_rerun_summary_confidence_sample_0.json"), "w") as fh:
            json.dump({"iptm": 0.7}, fh)
        recs_m = [r for r in R.scan_records(os.path.join(tmp, "idx_out"), od, sample=None) if r["job"] == "jobM"]
        assert len(recs_m) == 1 and recs_m[0]["name_mismatch"]["dir_job"] == "jobM" \
            and recs_m[0]["name_mismatch"]["file_job"] == "jobM_rerun", recs_m
        # ⑤ 样本编号取末尾：候选名本身含 `_sample_42`、文件后缀 `_sample_0.cif` → 认 0
        tail_dir = os.path.join(tmp, "idx_out", "primary_out", "g0", "cand_sample_42", "seed_1000", "predictions")
        os.makedirs(tail_dir)
        with open(os.path.join(tail_dir, "cand_sample_42_summary_confidence_sample_0.json"), "w") as fh:
            json.dump({"iptm": 0.6}, fh)
        open(os.path.join(tail_dir, "cand_sample_42_sample_0.cif"), "w").close()
        recs_t = [r for r in R.scan_records(os.path.join(tmp, "idx_out"), od, sample=None)
                  if r["job"] == "cand_sample_42"]
        assert len(recs_t) == 1 and recs_t[0]["sample"] == 0 and recs_t[0]["structure"], recs_t
        assert R._sample_index("cand_sample_42_sample_0.cif") == 0
        # ⑥ 标准布局缺带编号 CIF（v0.9.33 P1）：目录里只有无编号的 other.cif → 缺结构，
        #    不走「单样本目录」回退取排序首个（修复前：本地直读 / 历史目录会认领别家结构并登记复用）
        un_dir = os.path.join(tmp, "idx_out", "primary_out", "g0", "jobUN", "seed_1000", "predictions")
        os.makedirs(un_dir)
        with open(os.path.join(un_dir, "jobUN_summary_confidence_sample_0.json"), "w") as fh:
            json.dump({"iptm": 0.8}, fh)
        open(os.path.join(un_dir, "other.cif"), "w").close()
        recs_u = [r for r in R.scan_records(os.path.join(tmp, "idx_out"), od, sample=None) if r["job"] == "jobUN"]
        assert len(recs_u) == 1 and recs_u[0]["structure"] is None, recs_u
        # ⑦ 多份无编号 CIF 同样不认领
        open(os.path.join(un_dir, "other2.cif"), "w").close()
        recs_u = [r for r in R.scan_records(os.path.join(tmp, "idx_out"), od, sample=None) if r["job"] == "jobUN"]
        assert recs_u[0]["structure"] is None, recs_u
        # ⑧ 标准文件与无编号文件并存 → 取标准文件
        open(os.path.join(un_dir, "jobUN_sample_0.cif"), "w").close()
        recs_u = [r for r in R.scan_records(os.path.join(tmp, "idx_out"), od, sample=None) if r["job"] == "jobUN"]
        assert recs_u[0]["structure"] and recs_u[0]["structure"].endswith("jobUN_sample_0.cif"), recs_u
        # ⑨ AF3 单样本目录（CIF 不带编号）保持原有规则
        af_dir = os.path.join(tmp, "idx_out", "primary_out", "g0", "jobAF2", "seed-1000_sample-0")
        os.makedirs(af_dir)
        with open(os.path.join(af_dir, "jobAF2_summary_confidences.json"), "w") as fh:
            json.dump({"iptm": 0.7}, fh)
        open(os.path.join(af_dir, "jobAF2_model.cif"), "w").close()
        af3 = {"name": "AF3", "dialect": "alphafold3", "top_level": "dict", "msa_mode": "unpaired",
               "results": {"layout": "af3"}}
        recs_af = [r for r in R.scan_records(os.path.join(tmp, "idx_out"), af3, sample=None) if r["job"] == "jobAF2"]
        assert len(recs_af) == 1 and recs_af[0]["structure"], recs_af
        # ⑩ atom_plddt 含 ±inf（v0.9.33 P2）：1e999 读成 inf，判无效（修复前只查 NaN）
        with open(os.path.join(tmp, "inf_fd.json"), "w") as fh:
            fh.write('{"token_pair_pae": [[0.1, 0.2], [0.3, 0.4]], "atom_plddt": [1e999, 0.5]}')
        assert "非有限数值" in (identity.full_data_problem(os.path.join(tmp, "inf_fd.json")) or ""), \
            identity.full_data_problem(os.path.join(tmp, "inf_fd.json"))
        with open(os.path.join(tmp, "ok_fd.json"), "w") as fh:
            fh.write('{"token_pair_pae": [[0.1, 0.2], [0.3, 0.4]], "atom_plddt": [0.5, 0.6]}')
        assert identity.full_data_problem(os.path.join(tmp, "ok_fd.json")) is None
        # ⑪ 旧缓存只读体检 + 调度隔离（v0.9.33 P2）：升级前登记的坏记录不再占满本轮计划
        from .. import scheduling as _SCH
        scn_a = Scenario.load(_write_scene(tmp, _synthetic_scenario_dict()), overrides={"SELFTEST_TMP": tmp})
        aud_cand = os.path.join(tmp, "aud_cand.csv")
        with open(aud_cand, "w", encoding="utf-8") as fh:
            fh.write("id,sequence\naud,M" + "A" * 109 + "\n")
        aud_plan = _SCH.plan(scn_a, aud_cand, os.path.join(tmp, "aud_plan"), protocol="s05")
        with open(aud_plan["requests"], encoding="utf-8") as fh:
            aud_rows = [json.loads(line) for line in fh if line.strip()]
        aud_chains = {"A": 30, "B": 30}
        for r in aud_rows:
            dd = os.path.join(tmp, "aud_out", "primary_out", "g0", r["job_name"], f"seed_{r['seed']}", "predictions")
            os.makedirs(dd, exist_ok=True)
            with open(os.path.join(dd, f"{r['job_name']}_summary_confidence_sample_0.json"), "w") as fh:
                json.dump({"iptm": 0.9}, fh)
            _write_mmcif(os.path.join(dd, f"{r['job_name']}_sample_0.cif"), aud_chains)
            _write_full_data(os.path.join(dd, f"{r['job_name']}_full_data_sample_0.json"), aud_chains, 0.3, 4.0)
        aud_cache = identity.register(scn_a, os.path.join(tmp, "aud_cache"), engine_key="primary", protocol="s05",
                                      results_glob=os.path.join(tmp, "aud_out", "**",
                                                                "*summary_confidence_sample_0.json"),
                                      requests=[aud_plan["requests"]])
        assert identity.audit_cache([aud_cache["cache"]]) == [], identity.audit_cache([aud_cache["cache"]])
        aud_plan2 = _SCH.plan(scn_a, aud_cand, os.path.join(tmp, "aud_plan2"), protocol="s05",
                              cache_paths=[aud_cache["cache"]])
        assert aud_plan2["submissions"] == 0 and not aud_plan2["cache_audit"], aud_plan2   # 正常缓存继续复用
        v_fd = os.path.join(tmp, "aud_out", "primary_out", "g0", aud_rows[0]["job_name"],
                            f"seed_{aud_rows[0]['seed']}", "predictions",
                            f"{aud_rows[0]['job_name']}_full_data_sample_0.json")
        with open(v_fd, encoding="utf-8") as fh:
            d_v = json.load(fh)
        d_v["atom_plddt"] = "x"          # 升级前登记、升级后文件被写坏：旧缓存读取不会发现（只核 summary 哈希）
        with open(v_fd, "w", encoding="utf-8") as fh:
            json.dump(d_v, fh)
        probs = identity.audit_cache([aud_cache["cache"]])
        # v0.9.34 P2：登记的原料内容变化 → 尽早报告（哈希不符优先于「无效」），不自动接受变化后的内容
        assert len(probs) == 1 and probs[0]["kind"] == "recoverable" and "full_data" in probs[0]["reason"], probs
        assert probs[0]["cache"] == aud_cache["cache"] and probs[0]["result_path"] and probs[0]["line"] >= 1, probs
        aud_plan3 = _SCH.plan(scn_a, aud_cand, os.path.join(tmp, "aud_plan3"), protocol="s05",
                              cache_paths=[aud_cache["cache"]])
        assert aud_plan3["submissions"] == 1 and len(aud_plan3["cache_audit"]) == 1, aud_plan3   # 只隔离坏记录
        ca0 = aud_plan3["cache_audit"][0]
        assert ca0["cache"] == aud_cache["cache"] and ca0["result_path"] and ca0["kind"] == "recoverable", ca0
        # 补跑作业名带运行标识（v0.9.34 P1）：与被替代的旧文件可区分；被隔离记录的身份写进清单行
        ev3 = [json.loads(line) for line in open(aud_plan3["evaluation"], encoding="utf-8") if line.strip()]
        new3 = [r for r in ev3 if not r["reused"]]
        assert len(new3) == 1 and new3[0]["job_name"] != aud_rows[0]["job_name"] \
            and new3[0]["job_name"].startswith(aud_rows[0]["job_name"] + "--r"), new3
        assert new3[0]["fingerprint"] == aud_rows[0]["fingerprint"], (new3[0]["fingerprint"], aud_rows[0])  # 输入指纹不变
        assert new3[0]["superseded"] and new3[0]["superseded"][0]["result_path"] == \
            os.path.join(tmp, "aud_out", "primary_out", "g0", aud_rows[0]["job_name"],
                         f"seed_{aud_rows[0]['seed']}", "predictions",
                         f"{aud_rows[0]['job_name']}_summary_confidence_sample_0.json"), new3[0]["superseded"]
        # ⑫ 场景校验的类型守卫（v0.9.33 P3）：gates / gates.s1 误写成字符串 → 交 schema 报错，不是 AttributeError
        bad_g = _synthetic_scenario_dict()
        bad_g["gates"] = "oops"
        _expect_error(Scenario.load, _write_scene(tmp, bad_g), needle="", what="gates 写成字符串",
                      overrides={"SELFTEST_TMP": tmp})
        bad_g2 = _synthetic_scenario_dict()
        bad_g2["gates"]["s1"] = "oops"
        _expect_error(Scenario.load, _write_scene(tmp, bad_g2), needle="", what="gates.s1 写成字符串",
                      overrides={"SELFTEST_TMP": tmp})

        # ⑬ 补跑与被替代的旧文件可区分（v0.9.34 P1）：补跑前两种扫描范围都 PENDING；补跑后都只纳入 5 条有效读数
        #     （修复前：宽范围扫描把被隔离的旧文件当成新提交行的结果 → 5/5 PASS；补跑后新旧两条按同 seed 取中位）
        os.makedirs(os.path.join(tmp, "aud_new"), exist_ok=True)
        narrow = os.path.join(tmp, "aud_new", "**", "*summary_confidence_sample_0.json")
        wide = os.path.join(tmp, "aud_*", "**", "*summary_confidence_sample_0.json")
        before_n = labeling.label(scn_a, thr, [narrow], requests=[aud_plan3["evaluation"]])[0]
        before_w = labeling.label(scn_a, thr, [wide], requests=[aud_plan3["evaluation"]])[0]
        for r in (before_n, before_w):
            assert r["s05"] == labeling.PENDING and r["n_seeds"] == 4 and r["n_readings"] == 4, r
            assert r["missing_seeds"] == str(aud_rows[0]["seed"]), r
            assert r["s1_in_pool"] is None and r["s1_axis2_highconf"] is None, r
        assert "已被体检隔离的旧结果" in before_w["reason"] and "已被体检隔离的旧结果" not in before_n["reason"], \
            (before_n["reason"], before_w["reason"])
        recs_bn = geometry.collect_records(scn_a, os.path.join(tmp, "aud_new"), requests=[aud_plan3["evaluation"]])
        recs_bw = geometry.collect_records(scn_a, os.path.join(tmp, "aud_*"), requests=[aud_plan3["evaluation"]])
        assert len(recs_bn) == len(recs_bw) == 5 and \
            sum(1 for x in recs_bw if x["missing_result"]) == 1, (recs_bn, recs_bw)
        # 补跑结果回来（新作业名带运行标识）
        n3 = new3[0]
        dd_new = os.path.join(tmp, "aud_new", "primary_out", "g0", n3["job_name"], f"seed_{n3['seed']}", "predictions")
        os.makedirs(dd_new, exist_ok=True)
        with open(os.path.join(dd_new, f"{n3['job_name']}_summary_confidence_sample_0.json"), "w") as fh:
            json.dump({"iptm": 0.1}, fh)
        _write_mmcif(os.path.join(dd_new, f"{n3['job_name']}_sample_0.cif"), aud_chains)
        _write_full_data(os.path.join(dd_new, f"{n3['job_name']}_full_data_sample_0.json"), aud_chains, 0.3, 4.0)
        after_n = labeling.label(scn_a, thr, [narrow], requests=[aud_plan3["evaluation"]])[0]
        after_w = labeling.label(scn_a, thr, [wide], requests=[aud_plan3["evaluation"]])[0]
        for r in (after_n, after_w):
            assert r["n_seeds"] == 5 and r["n_readings"] == 5 and r["missing_seeds"] == "-", r
        assert after_n["median_iptm"] == after_w["median_iptm"] == 0.9, (after_n, after_w)
        assert after_n["s05"] == after_w["s05"] == "PASS", (after_n, after_w)
        assert after_n["s1_in_pool"] == after_w["s1_in_pool"] and after_n["s1_axis2_highconf"] == after_w["s1_axis2_highconf"]
        recs_an = geometry.collect_records(scn_a, os.path.join(tmp, "aud_new"), requests=[aud_plan3["evaluation"]])
        recs_aw = geometry.collect_records(scn_a, os.path.join(tmp, "aud_*"), requests=[aud_plan3["evaluation"]])
        assert len(recs_an) == len(recs_aw) == 5 and not any(x["missing_result"] for x in recs_aw), (recs_an, recs_aw)
        # 合法的多次独立复跑仍保留：同作业名同 seed 的两份未隔离结果按同 seed 取中位
        _write_full_data(v_fd, aud_chains, 0.3, 4.0)      # 把被隔离的旧 full_data 恢复原样（后续断言只数新隔离的记录）
        with open(os.path.join(dd_new, f"{n3['job_name']}_summary_confidence_sample_0.json"), "w") as fh:
            json.dump({"iptm": 0.5}, fh)
        dup_dir = os.path.join(tmp, "aud_new", "primary_out", "g1", n3["job_name"], f"seed_{n3['seed']}", "predictions")
        os.makedirs(dup_dir, exist_ok=True)
        with open(os.path.join(dup_dir, f"{n3['job_name']}_summary_confidence_sample_0.json"), "w") as fh:
            json.dump({"iptm": 0.7}, fh)
        dup_rows = labeling.label(scn_a, thr, [narrow], requests=[aud_plan3["evaluation"]])[0]
        assert dup_rows["n_seeds"] == 5 and dup_rows["n_readings"] == 6, dup_rows   # 0.5 与 0.7 → 同 seed 中位 0.6

        # ⑭ 清单体系冲突（v0.9.34 P1-2）：协议声明固定体系时清单只能省略（继承）或填同一个；
        #     同键多行体系 / 指纹冲突统一拒绝，结果与行顺序、多份清单传入顺序无关
        d_asm = _synthetic_scenario_dict()
        d_asm["id"] = "asm-demo"
        d_asm["assemblies"]["ternary"] = {"chains": [{"id": "A", "role": "binder", "source": "design"},
                                                     {"id": "B", "role": "target", "source": "target"},
                                                     {"id": "C", "role": "target", "source": "target"}]}
        d_asm["protocols"]["s05"]["assembly"] = "binary"
        scn_asm = Scenario.load(_write_scene(tmp, d_asm, name="asm-demo"), overrides={"SELFTEST_TMP": tmp})
        base_row = {"id": "c", "job_name": "J", "engine_key": "primary", "protocol": "s05", "seed": 1000,
                    "reused": False, "fingerprint": "a" * 64, "base_fingerprint": "b" * 64}

        def _asm_manifest(name: str, rows: List[Dict[str, Any]]) -> str:
            p = os.path.join(tmp, name)
            with open(p, "w", encoding="utf-8") as fh:
                for r in rows:
                    fh.write(json.dumps({**base_row, **r}) + "\n")
            return p

        _expect_error(labeling.load_request_map, [_asm_manifest("asm_wrong.jsonl", [{"assembly": "ternary"}])],
                      scn_asm, needle="与协议 's05' 声明的体系 'binary' 不符", what="清单体系与协议声明不符")
        _expect_error(labeling.load_request_map, [_asm_manifest("asm_undeclared.jsonl", [{"assembly": "nope"}])],
                      scn_asm, needle="未在场景声明", what="清单体系未在场景声明")
        # 协议**未**声明固定体系时，两种已声明体系都合法——同键多行体系不同仍须拒绝（两种顺序一致）
        d_asm2 = json.loads(json.dumps(d_asm))
        d_asm2["id"] = "asm-demo-free"
        d_asm2["protocols"]["s05"].pop("assembly")
        scn_asm2 = Scenario.load(_write_scene(tmp, d_asm2, name="asm-demo-free"), overrides={"SELFTEST_TMP": tmp})
        for i, order in enumerate((("binary", "ternary"), ("ternary", "binary"))):
            _expect_error(labeling.load_request_map,
                          [_asm_manifest(f"asm_conflict{i}.jsonl", [{"assembly": a} for a in order])],
                          scn_asm2, needle="对应多个体系", what=f"同键多行体系冲突（顺序 {order}）")
        _expect_error(labeling.load_request_map,
                      [_asm_manifest("asm_fp.jsonl", [{"fingerprint": "a" * 64}, {"fingerprint": "c" * 64}])],
                      scn_asm2, needle="对应多个输入指纹", what="同键多行指纹冲突")
        ok_meta = labeling.load_request_map(
            [_asm_manifest("asm_ok.jsonl", [{"assembly": "binary"}, {"assembly": "binary"}])], scn_asm)
        assert len(ok_meta[("primary", "s05", "J", 1000)]["rows"]) == 2, ok_meta      # 合法多份历史测量全部保留
        inh = labeling.load_request_map([_asm_manifest("asm_inherit.jsonl", [{}])], scn_asm)
        assert inh[("primary", "s05", "J", 1000)]["assembly"] == "binary", inh          # 省略 → 继承协议

        # ⑮ 可恢复 vs 必须中止（v0.9.34 P2）：缺失 / 格式损坏 / 原料不可用只隔离一条；来源冲突与内容变化整批中止
        aud_rows_all = {r["seed"]: r for r in aud_rows}
        good_rows = [json.loads(line) for line in open(aud_cache["cache"], encoding="utf-8") if line.strip()]
        # ① 结果文件缺失 → 部分计划（复用 4、新提交 1），不再整批中止
        gone_seed = aud_rows[1]["seed"]
        gone_path = os.path.join(tmp, "aud_out", "primary_out", "g0", aud_rows[1]["job_name"],
                                 f"seed_{gone_seed}", "predictions",
                                 f"{aud_rows[1]['job_name']}_summary_confidence_sample_0.json")
        os.rename(gone_path, gone_path + ".bak")
        plan_gone = _SCH.plan(scn_a, aud_cand, os.path.join(tmp, "aud_plan_gone"), protocol="s05",
                              cache_paths=[aud_cache["cache"]])
        assert plan_gone["submissions"] == 1 and len(plan_gone["cache_audit"]) >= 1, plan_gone
        assert any("结果文件缺失" in p["reason"] and p["kind"] == "recoverable" for p in plan_gone["cache_audit"]), \
            plan_gone["cache_audit"]
        ev_gone = [json.loads(line) for line in open(plan_gone["evaluation"], encoding="utf-8") if line.strip()]
        assert any(r["job_name"].startswith(aud_rows[1]["job_name"] + "--r") for r in ev_gone if not r["reused"]), ev_gone
        os.rename(gone_path + ".bak", gone_path)
        # ② 追加损坏的 JSONL 行 → 可恢复；归属不到（base/seed/路径缺失）时本轮新提交保守带运行标识
        partial = os.path.join(tmp, "aud_partial.jsonl")
        with open(partial, "w", encoding="utf-8") as fh:
            for r in good_rows:
                if int(r["seed"]) != int(aud_rows[2]["seed"]):      # 去掉一条合法登记 → 该 seed 本轮补跑
                    fh.write(json.dumps(r, ensure_ascii=False) + "\n")
            fh.write("{ not json\n")
        plan_part = _SCH.plan(scn_a, aud_cand, os.path.join(tmp, "aud_plan_part"), protocol="s05",
                              cache_paths=[partial])
        assert plan_part["submissions"] == 1 and plan_part["resubmitted_jobs"] == 1, plan_part
        assert any("行不是 JSON" in p["reason"] for p in plan_part["cache_audit"]), plan_part["cache_audit"]
        ev_part = [json.loads(line) for line in open(plan_part["evaluation"], encoding="utf-8") if line.strip()]
        fb_row = [r for r in ev_part if not r["reused"]][0]
        assert fb_row.get("resubmit_tag") and not fb_row.get("superseded"), fb_row
        # ③ 登记后改动 summary 内容 → 必须中止（内容变化）
        changed_seed = aud_rows[3]["seed"]
        changed_path = os.path.join(tmp, "aud_out", "primary_out", "g0", aud_rows[3]["job_name"],
                                    f"seed_{changed_seed}", "predictions",
                                    f"{aud_rows[3]['job_name']}_summary_confidence_sample_0.json")
        with open(changed_path, "w", encoding="utf-8") as fh:
            json.dump({"iptm": 0.123}, fh)
        _expect_error(_SCH.plan, scn_a, aud_cand, os.path.join(tmp, "aud_plan_changed"), protocol="s05",
                      cache_paths=[aud_cache["cache"]], needle="内容已改变", what="登记后改动 summary 内容")
        with open(changed_path, "w", encoding="utf-8") as fh:
            json.dump({"iptm": 0.9}, fh)
        # ④ 登记的原料哈希变化 / 布局不再认领登记的结构 → 可恢复（尽早报告，不自动接受变化后的内容）
        st_path = os.path.join(tmp, "aud_out", "primary_out", "g0", aud_rows[4]["job_name"],
                               f"seed_{aud_rows[4]['seed']}", "predictions",
                               f"{aud_rows[4]['job_name']}_sample_0.cif")
        _write_mmcif(st_path, {"A": 31, "B": 30})                 # 内容变了但仍可解析
        plan_st = _SCH.plan(scn_a, aud_cand, os.path.join(tmp, "aud_plan_st"), protocol="s05",
                            cache_paths=[aud_cache["cache"]])
        assert plan_st["submissions"] == 1 and any("结构内容已改变" in p["reason"] for p in plan_st["cache_audit"]), \
            plan_st["cache_audit"]
        os.rename(st_path, os.path.join(os.path.dirname(st_path), "other.cif"))   # 改成布局不会认领的无编号文件
        plan_lay = _SCH.plan(scn_a, aud_cand, os.path.join(tmp, "aud_plan_lay"), protocol="s05",
                             cache_paths=[aud_cache["cache"]])
        assert plan_lay["submissions"] == 1 and \
            any("登记的结构文件缺失" in p["reason"] for p in plan_lay["cache_audit"]), plan_lay["cache_audit"]
        # 布局核对：登记的结构**仍在**但不是当前布局会认领的那一份（v0.9.32 登记的无编号 other.cif 这类旧记录）
        _write_mmcif(st_path, aud_chains)                        # 先恢复原样（内容与登记一致）
        other_cif = os.path.join(os.path.dirname(st_path), "other.cif")
        shutil.copyfile(st_path, other_cif)
        lay_cache = os.path.join(tmp, "aud_lay.jsonl")
        with open(lay_cache, "w", encoding="utf-8") as fh:
            for r in good_rows:
                r2 = dict(r)
                if int(r["seed"]) == int(aud_rows[4]["seed"]):
                    r2["structure_path"] = other_cif
                    r2["structure_sha256"] = identity.file_sha256(other_cif)
                fh.write(json.dumps(r2, ensure_ascii=False) + "\n")
        plan_lay2 = _SCH.plan(scn_a, aud_cand, os.path.join(tmp, "aud_plan_lay2"), protocol="s05",
                              cache_paths=[lay_cache])
        assert plan_lay2["submissions"] == 1 and \
            any("不是当前布局会认领" in p["reason"] for p in plan_lay2["cache_audit"]), plan_lay2["cache_audit"]

        # ⑯ 未确认旧式登记条数进导出表（v0.9.34 P3：文档提到的 n_unconfirmed 此前只在 reason 里）
        csv_p = os.path.join(tmp, "aud_labels.csv")
        labeling.label(scn_a, thr, [narrow], requests=[aud_plan3["evaluation"]], csv_path=csv_p)
        with open(csv_p, encoding="utf-8") as fh:
            header = fh.readline().strip().split(",")
        assert "n_unconfirmed" in header, header
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ============================================================
# 7) AF3 MSA 封装 / 落盘校验 / 内容指纹 / 按协议选择对照 seeds
# ============================================================
