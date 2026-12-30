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

from .test_ipsae_cli import _aggregate_rows, _write_mmcif, _write_full_data, _ipsae_expected

def _test_order_independence() -> None:
    from .. import identity, scheduling
    tmp = tempfile.mkdtemp(prefix="pdd_order_")
    try:
        chains = {"A": 30, "B": 30}
        seeds = [1000, 1001, 1002, 1003, 1004]

        def scene(ipsae: bool) -> str:
            """同一目录、同一 id（指纹含 scenario id），只切换 ipSAE 门（门不进指纹）"""
            d = _synthetic_scenario_dict()
            g = {"discard": 0.5, "review": 0.8, "source": "manual"}
            if ipsae:
                g["ipsae"] = {"primary": {"binary": {"discard": 0.2, "review": 0.45, "variant": "max"}}}
            d["gates"] = {"s05": g, "s1": {"source": "s00"}}
            return _write_scene(tmp, d, name="selftest-demo")

        def result(root: str, job: str, seed: int, iptm: float, *, pae: bool = True, cif: bool = True) -> None:
            dd = os.path.join(root, "primary_out", "g0", job, f"seed_{seed}", "predictions")
            os.makedirs(dd, exist_ok=True)
            with open(os.path.join(dd, f"{job}_summary_confidence_sample_0.json"), "w", encoding="utf-8") as fh:
                json.dump({"iptm": iptm, "ptm": iptm}, fh)
            if cif:
                _write_mmcif(os.path.join(dd, f"{job}_sample_0.cif"), chains)
            if pae:
                _write_full_data(os.path.join(dd, f"{job}_full_data_sample_0.json"), chains, 0.3, 4.0)

        def jsonl(path: str) -> List[Dict[str, Any]]:
            with open(path, encoding="utf-8") as fh:
                return [json.loads(line) for line in fh if line.strip()]

        cand = os.path.join(tmp, "cand.csv")
        with open(cand, "w", encoding="utf-8") as fh:
            fh.write("id,sequence\nord,M" + "A" * 109 + "\n")
        thr = {"scenario": "selftest-demo", "engine_key": "primary",
               "protocol": {"name": "s05", "seeds": seeds}, "status": "ready", "accepted": True,
               "thresholds": {"s05_discard": {"value": 0.5}, "s05_review": {"value": 0.8}}}

        # ---- A：两份缓存指向同一 summary（路径与哈希都相同）；旧登记无原料、新登记有原料 ----
        #      修复前「哪个缓存在前」决定复用哪条：旧在前 → 提示 5 个 seed 需补原料 / INCOMPLETE
        scn_off = Scenario.load(scene(False), overrides={"SELFTEST_TMP": tmp})
        plan = scheduling.plan(scn_off, cand, os.path.join(tmp, "plan"), protocol="s05")
        rows = jsonl(plan["requests"])
        assert len(rows) == 5, rows
        root = os.path.join(tmp, "out")
        for r in rows:
            result(root, r["job_name"], r["seed"], 0.9, pae=False)       # 历史结果当时缺 full_data
        glob = os.path.join(root, "**", "*summary_confidence_sample_0.json")
        inputs = os.path.join(tmp, "inputs")
        os.makedirs(inputs, exist_ok=True)
        for r in rows:
            shutil.copyfile(r["input"], os.path.join(inputs, os.path.basename(r["input"])))
        old_cache = identity.register(scn_off, os.path.join(tmp, "cache_old"), engine_key="primary",
                                      protocol="s05", results_glob=glob,
                                      inputs_glob=os.path.join(inputs, "*.json"))["cache"]
        for r in rows:                                                     # 恢复配套文件后重新登记（启用门）
            dd = os.path.join(root, "primary_out", "g0", r["job_name"], f"seed_{r['seed']}", "predictions")
            _write_full_data(os.path.join(dd, f"{r['job_name']}_full_data_sample_0.json"), chains, 0.3, 4.0)
        scn_on = Scenario.load(scene(True), overrides={"SELFTEST_TMP": tmp})
        new_cache = identity.register(scn_on, os.path.join(tmp, "cache_new"), engine_key="primary",
                                      protocol="s05", results_glob=glob, requests=[plan["requests"]])["cache"]
        merged = os.path.join(tmp, "merged.jsonl")
        merged_rev = os.path.join(tmp, "merged_rev.jsonl")
        with open(merged, "w", encoding="utf-8") as fh:
            for src in (old_cache, new_cache):
                fh.write(open(src, encoding="utf-8").read())
        with open(merged_rev, "w", encoding="utf-8") as fh:
            for src in (new_cache, old_cache):
                fh.write(open(src, encoding="utf-8").read())
        outcomes = []
        for i, (tag, caches) in enumerate((("旧在前", [old_cache, new_cache]), ("新在前", [new_cache, old_cache]),
                                           ("单文件旧在前", [merged]), ("单文件新在前", [merged_rev]))):
            p = scheduling.plan(scn_on, cand, os.path.join(tmp, f"planA{i}"), protocol="s05", cache_paths=caches)
            r0 = labeling.label(scn_on, thr, [glob], requests=[p["evaluation"]])[0]
            outcomes.append((len(p["cache_audit"]), p["evaluation_reused_jobs"], p["submissions"],
                             json.dumps(p.get("ipsae_rerun_seeds"), sort_keys=True),
                             r0["status"], r0["s05"], r0["n_readings"]))
        assert len(set(outcomes)) == 1, outcomes          # 体检结论 / 复用数 / 补跑数 / ipsae_rerun / 打标一致
        assert outcomes[0][1] == 5 and outcomes[0][2] == 0 and outcomes[0][4] == "OK", outcomes

        # ---- B：同一路径改写后重新登记 —— 两种顺序都必须给出同一结论 ----
        for what in ("summary", "full_data", "cif"):
            base = os.path.join(tmp, f"b_{what}")
            shutil.copytree(root, base)
            tgt = rows[0]
            dd = os.path.join(base, "primary_out", "g0", tgt["job_name"], f"seed_{tgt['seed']}", "predictions")
            bglob = os.path.join(base, "**", "*summary_confidence_sample_0.json")
            c1 = identity.register(scn_on, os.path.join(tmp, f"c1_{what}"), engine_key="primary", protocol="s05",
                                   results_glob=bglob, requests=[plan["requests"]])["cache"]
            if what == "summary":
                with open(os.path.join(dd, f"{tgt['job_name']}_summary_confidence_sample_0.json"), "w",
                          encoding="utf-8") as fh:
                    json.dump({"iptm": 0.5}, fh)
            elif what == "full_data":
                _write_full_data(os.path.join(dd, f"{tgt['job_name']}_full_data_sample_0.json"), chains, 0.9, 9.0)
            else:
                _write_mmcif(os.path.join(dd, f"{tgt['job_name']}_sample_0.cif"), {"A": 31, "B": 30})
            c2 = identity.register(scn_on, os.path.join(tmp, f"c2_{what}"), engine_key="primary", protocol="s05",
                                   results_glob=bglob, requests=[plan["requests"]])["cache"]
            for i, caches in enumerate(([c1, c2], [c2, c1])):
                out_dir = os.path.join(tmp, f"pb_{what}_{i}")
                if what == "summary":
                    _expect_error(scheduling.plan, scn_on, cand, out_dir, protocol="s05", cache_paths=caches,
                                  needle="内容已改变", what=f"summary 改写（顺序 {i}）必须中止")
                    continue
                p = scheduling.plan(scn_on, cand, out_dir, protocol="s05", cache_paths=caches)
                assert p["evaluation_reused_jobs"] == 4 and p["submissions"] == 1, (what, i, p)
                assert p["cache_audit"] and "配套文件登记冲突" in p["cache_audit"][0]["reason"], p["cache_audit"]
                assert p["cache_audit"][0]["cache"] in (c1, c2) and p["cache_audit"][0]["line"] >= 1

        # ---- 清单顺序：同一作业同时出现「本轮新提交」与「历史复用」两种身份 → 双向都拒绝 ----
        planA = scheduling.plan(scn_on, cand, os.path.join(tmp, "planM"), protocol="s05")
        rootA = os.path.join(tmp, "outA")
        for r in jsonl(planA["requests"]):
            result(rootA, r["job_name"], r["seed"], 0.90)
        globA = os.path.join(rootA, "**", "*summary_confidence_sample_0.json")
        identity.register(scn_on, os.path.join(tmp, "cacheA"), engine_key="primary", protocol="s05",
                          results_glob=globA, requests=[planA["requests"]])
        planB = scheduling.plan(scn_on, cand, os.path.join(tmp, "planN"), protocol="s05",
                                cache_paths=[os.path.join(tmp, "cacheA", "cache.jsonl")])
        for tag, reqs in (("A→B", [planA["evaluation"], planB["evaluation"]]),
                          ("B→A", [planB["evaluation"], planA["evaluation"]])):
            _expect_error(labeling.load_request_map, reqs, scn_on, needle="两种", what=f"同键新增+复用（{tag}）")
            _expect_error(geometry.collect_records, scn_on, rootA, requests=reqs, needle="两种",
                          what=f"几何同键新增+复用（{tag}）")
        # 单份最新清单不受影响；同一清单重复合并（多条合法复用登记）仍只计一次
        r_single = labeling.label(scn_on, thr, [globA], requests=[planB["evaluation"]])[0]
        assert r_single["n_seeds"] == 5 and r_single["n_readings"] == 5 and r_single["s05"] == "PASS", r_single
        two_b = os.path.join(tmp, "two_b.jsonl")
        with open(two_b, "w", encoding="utf-8") as fh:
            fh.write(open(planB["evaluation"], encoding="utf-8").read() * 2)
        r_two = labeling.label(scn_on, thr, [globA], requests=[two_b])[0]
        assert r_two["n_readings"] == 5 and r_two["s05"] == "PASS", r_two

        # ---- 异常登记：带文件名与行号的诊断，不抛 TypeError / KeyError；坏行进入隔离 ----
        good = jsonl(os.path.join(tmp, "cacheA", "cache.jsonl"))
        cases = (("null 哈希", lambda r: r.update(result_sha256=None), "result_sha256"),
                 ("空哈希", lambda r: r.update(result_sha256=""), "哈希"),
                 ("缓存 iptm 被改", lambda r: r.update(iptm=0.1), "iptm"),
                 ("seed=null", lambda r: r.update(seed=None), "seed"),
                 ("缺 job_name", lambda r: r.pop("job_name"), "job_name"),
                 ("format_version=null", lambda r: r.update(format_version=None), "format_version"),
                 ("result_path=null", lambda r: r.update(result_path=None), "result_path"),
                 ("fingerprint=[]", lambda r: r.update(fingerprint=[]), "fingerprint"))
        for i, (name, mutate, needle) in enumerate(cases):
            path = os.path.join(tmp, f"bad_{i}.jsonl")
            with open(path, "w", encoding="utf-8") as fh:
                for k, r in enumerate(good):
                    r2 = dict(r)
                    if k < 3:
                        mutate(r2)
                    fh.write(json.dumps(r2, ensure_ascii=False) + "\n")
            probs = identity.audit_cache([path])                    # 只读体检不抛异常
            assert len(probs) == 3 and all(p["kind"] == "recoverable" and p["cache"] == path
                                           for p in probs), (name, probs)
            assert sorted(p["line"] for p in probs) == [1, 2, 3], (name, probs)   # 带缓存文件名与行号
            assert any(needle in p["reason"] for p in probs), (name, probs)
            p = scheduling.plan(scn_on, cand, os.path.join(tmp, f"pv_{i}"), protocol="s05", cache_paths=[path])
            assert p["evaluation_reused_jobs"] == 2 and p["submissions"] == 3, (name, p)
        # 指纹一条有一条无 → 无法确认来源，统一拒绝
        mix = os.path.join(tmp, "mix.jsonl")
        ev_rows = jsonl(planB["evaluation"])
        with open(mix, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(ev_rows[0], ensure_ascii=False) + "\n")
            r2 = dict(ev_rows[0])
            r2.pop("fingerprint")
            fh.write(json.dumps(r2, ensure_ascii=False) + "\n")
        _expect_error(labeling.load_request_map, [mix], scn_on, needle="一条带输入指纹", what="指纹有无混用")

        # ---- 被替代的旧作业从预期集合移除（§3）：旧作业行不再让几何多报一条缺失 ----
        iso_plan = scheduling.plan(scn_on, cand, os.path.join(tmp, "iso_plan"), protocol="s05")
        iso_rows = jsonl(iso_plan["requests"])
        iso_root = os.path.join(tmp, "iso_out")
        for r in iso_rows:
            result(iso_root, r["job_name"], r["seed"], 0.9)
        iso_cache = identity.register(scn_on, os.path.join(tmp, "iso_cache"), engine_key="primary", protocol="s05",
                                      results_glob=os.path.join(iso_root, "**",
                                                                "*summary_confidence_sample_0.json"),
                                      requests=[iso_plan["requests"]])["cache"]
        victim = iso_rows[0]
        os.remove(os.path.join(iso_root, "primary_out", "g0", victim["job_name"], f"seed_{victim['seed']}",
                               "predictions", f"{victim['job_name']}_full_data_sample_0.json"))
        iso_plan2 = scheduling.plan(scn_on, cand, os.path.join(tmp, "iso_plan2"), protocol="s05",
                                    cache_paths=[iso_cache])
        assert iso_plan2["submissions"] == 1 and iso_plan2["resubmitted_jobs"] == 1, iso_plan2
        first_only = os.path.join(tmp, "first_only.jsonl")
        with open(first_only, "w", encoding="utf-8") as fh:
            for r in jsonl(iso_plan["evaluation"]):
                if r["job_name"] == victim["job_name"]:
                    fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        both = [first_only, iso_plan2["evaluation"]]
        before = geometry.collect_records(scn_on, iso_root, requests=both)
        assert len(before) == 5 and sum(1 for x in before if x["missing_result"]) == 1, before   # 只报缺 1 项
        new_row = next(r for r in jsonl(iso_plan2["evaluation"]) if not r["reused"])
        result(iso_root, new_row["job_name"], new_row["seed"], 0.1)
        after = geometry.collect_records(scn_on, iso_root, requests=both)
        assert len(after) == 5 and not any(x["missing_result"] for x in after), after
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ============================================================
# 6f) 候选 ID 冲突 / 组合改写的 fatal 优先级 / 配套文件哈希要求 / 登记身份与布局核对（v0.9.36）
# ============================================================
def _test_identity_and_cache_priority() -> None:
    from .. import identity, scheduling
    tmp = tempfile.mkdtemp(prefix="pdd_ident_")
    try:
        chains = {"A": 30, "B": 30}
        seeds = [1000, 1001, 1002, 1003, 1004]

        def result(root: str, job: str, seed: int, iptm: float) -> None:
            dd = os.path.join(root, "primary_out", "g0", job, f"seed_{seed}", "predictions")
            os.makedirs(dd, exist_ok=True)
            with open(os.path.join(dd, f"{job}_summary_confidence_sample_0.json"), "w", encoding="utf-8") as fh:
                json.dump({"iptm": iptm, "ptm": iptm}, fh)
            _write_mmcif(os.path.join(dd, f"{job}_sample_0.cif"), chains)
            _write_full_data(os.path.join(dd, f"{job}_full_data_sample_0.json"), chains, 0.3, 4.0)

        def jsonl(path: str) -> List[Dict[str, Any]]:
            with open(path, encoding="utf-8") as fh:
                return [json.loads(line) for line in fh if line.strip()]

        def cand(name: str) -> str:
            p = os.path.join(tmp, f"{name}.csv")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(f"id,sequence\n{name},M" + "A" * 109 + "\n")
            return p

        scn = Scenario.load(_write_scene(tmp, _synthetic_scenario_dict()), overrides={"SELFTEST_TMP": tmp})
        thr = {"scenario": "selftest-demo", "engine_key": "primary",
               "protocol": {"name": "s05", "seeds": seeds}, "status": "ready", "accepted": True,
               "thresholds": {"s05_discard": {"value": 0.5}, "s05_review": {"value": 0.8}}}
        plan0 = scheduling.plan(scn, cand("A"), os.path.join(tmp, "plan0"), protocol="s05")
        rows0 = jsonl(plan0["requests"])
        root = os.path.join(tmp, "out")
        for r in rows0:
            result(root, r["job_name"], r["seed"], 0.90)
        glob = os.path.join(root, "**", "*summary_confidence_sample_0.json")
        cache = identity.register(scn, os.path.join(tmp, "cache"), engine_key="primary", protocol="s05",
                                  results_glob=glob, requests=[plan0["requests"]])["cache"]

        # ---- ① 同一历史作业被两个候选 ID 复用 → 双向都拒绝（v0.9.36 P1-1）----
        planA = scheduling.plan(scn, cand("A"), os.path.join(tmp, "planA"), protocol="s05", cache_paths=[cache])
        planB = scheduling.plan(scn, cand("B"), os.path.join(tmp, "planB"), protocol="s05", cache_paths=[cache])
        assert all(r["reused"] for r in jsonl(planA["evaluation"])) and \
            all(r["reused"] for r in jsonl(planB["evaluation"])), (planA, planB)
        for tag, reqs in (("A→B", [planA["evaluation"], planB["evaluation"]]),
                          ("B→A", [planB["evaluation"], planA["evaluation"]])):
            _expect_error(labeling.load_request_map, reqs, scn, needle="多个候选 ID", what=f"同键不同候选 ID（{tag}）")
            _expect_error(geometry.collect_records, scn, root, requests=reqs, needle="多个候选 ID",
                          what=f"几何同键不同候选 ID（{tag}）")
        # 单份清单不受影响；候选表同时写 A、B（去重后只留代表 ID）也不产生冲突
        both_cand = os.path.join(tmp, "both.csv")
        with open(both_cand, "w", encoding="utf-8") as fh:
            fh.write("id,sequence\nA,M" + "A" * 109 + "\nB,M" + "A" * 109 + "\n")
        plan_both = scheduling.plan(scn, both_cand, os.path.join(tmp, "plan_both"), protocol="s05",
                                    cache_paths=[cache])
        assert plan_both["duplicate_sequences"] == 1 and plan_both["submissions"] == 0, plan_both
        r_one = labeling.label(scn, thr, [glob], requests=[planA["evaluation"]])[0]
        assert r_one["n_seeds"] == 5 and r_one["n_readings"] == 5 and r_one["s05"] == "PASS", r_one

        # ---- ② 组合改写：summary 哈希矛盾优先于配套文件冲突 → 两种顺序都中止（v0.9.36 P1-2）----
        for combo in (("summary", "full_data"), ("summary", "cif"), ("summary", "full_data", "cif")):
            tag = "_".join(combo)
            base = os.path.join(tmp, f"b_{tag}")
            shutil.copytree(root, base)
            tgt = rows0[0]
            dd = os.path.join(base, "primary_out", "g0", tgt["job_name"], f"seed_{tgt['seed']}", "predictions")
            bglob = os.path.join(base, "**", "*summary_confidence_sample_0.json")
            c1 = identity.register(scn, os.path.join(tmp, f"c1_{tag}"), engine_key="primary", protocol="s05",
                                   results_glob=bglob, requests=[plan0["requests"]])["cache"]
            if "summary" in combo:
                with open(os.path.join(dd, f"{tgt['job_name']}_summary_confidence_sample_0.json"), "w",
                          encoding="utf-8") as fh:
                    json.dump({"iptm": 0.5}, fh)
            if "full_data" in combo:
                _write_full_data(os.path.join(dd, f"{tgt['job_name']}_full_data_sample_0.json"), chains, 0.9, 9.0)
            if "cif" in combo:
                _write_mmcif(os.path.join(dd, f"{tgt['job_name']}_sample_0.cif"), {"A": 31, "B": 30})
            c2 = identity.register(scn, os.path.join(tmp, f"c2_{tag}"), engine_key="primary", protocol="s05",
                                   results_glob=bglob, requests=[plan0["requests"]])["cache"]
            for i, caches in enumerate(([c1, c2], [c2, c1])):
                _expect_error(scheduling.plan, scn, cand("A"), os.path.join(tmp, f"pb_{tag}_{i}"), protocol="s05",
                              cache_paths=caches, needle="必须中止", what=f"组合改写 {combo}（顺序 {i}）")
                probs = identity.audit_cache(caches)
                assert any(p["kind"] == "fatal" and c1 in p["cache"] or p["kind"] == "fatal" for p in probs), probs
        # 仅配套文件变化仍局部恢复（同路径两次登记、配套文件哈希冲突 → 保守隔离该路径）
        dd2 = os.path.join(root, "primary_out", "g0", rows0[0]["job_name"], f"seed_{rows0[0]['seed']}", "predictions")
        fd2 = os.path.join(dd2, f"{rows0[0]['job_name']}_full_data_sample_0.json")
        with open(fd2, encoding="utf-8") as fh:
            keep_fd = fh.read()
        _write_full_data(fd2, chains, 0.9, 9.0)
        c3 = identity.register(scn, os.path.join(tmp, "c3"), engine_key="primary", protocol="s05",
                               results_glob=glob, requests=[plan0["requests"]])["cache"]
        p3 = scheduling.plan(scn, cand("A"), os.path.join(tmp, "p3"), protocol="s05", cache_paths=[cache, c3])
        assert p3["evaluation_reused_jobs"] == 4 and p3["submissions"] == 1, p3
        with open(fd2, "w", encoding="utf-8") as fh:
            fh.write(keep_fd)

        # ---- ③ 声明了配套文件路径就必须带有效哈希（v0.9.36 P2-§4.1）----
        good = jsonl(cache)
        for name, mutate in (("空串", lambda r: r.update(pae_sha256="")),
                             ("null", lambda r: r.update(pae_sha256=None)),
                             ("删除键", lambda r: r.pop("pae_sha256", None))):
            path = os.path.join(tmp, f"h_{name}.jsonl")
            with open(path, "w", encoding="utf-8") as fh:
                for r in good:
                    r2 = dict(r)
                    mutate(r2)
                    fh.write(json.dumps(r2, ensure_ascii=False) + "\n")
            probs = identity.audit_cache([path])
            assert len(probs) == 5 and all(p["kind"] == "recoverable"
                                           and ("哈希缺失或格式非法" in p["reason"] or "字段类型非法" in p["reason"])
                                           for p in probs), (name, probs)
            p = scheduling.plan(scn, cand("A"), os.path.join(tmp, f"ph_{name}"), protocol="s05", cache_paths=[path])
            assert p["evaluation_reused_jobs"] == 0 and p["submissions"] == 5, (name, p)
            # 打标侧同样不认无哈希的原料（异常文件不得参与评估）
            meta = labeling.reused_assets([p["evaluation"]])
            assert meta == {}, (name, meta)

        # ---- ④ 登记的作业名 / seed 与布局解析不一致 → 归属不明，隔离且不用于补跑身份（v0.9.36 P2-§4.2）----
        tampered = os.path.join(tmp, "tampered.jsonl")
        with open(tampered, "w", encoding="utf-8") as fh:
            for i, r in enumerate(good):
                r2 = dict(r)
                if i == 0:
                    r2["seed"] = 1001 if r["seed"] != 1001 else 1002
                fh.write(json.dumps(r2, ensure_ascii=False) + "\n")
        probs = identity.audit_cache([tampered], engines={"primary": scn.engine("primary")})
        assert len(probs) == 1 and probs[0]["untrusted_identity"] is True and "归属不明" in probs[0]["reason"], probs
        p4 = scheduling.plan(scn, cand("A"), os.path.join(tmp, "p4"), protocol="s05", cache_paths=[tampered])
        assert p4["submissions"] == 1 and p4["resubmitted_jobs"] == 1, p4
        new4 = next(r for r in jsonl(p4["evaluation"]) if not r["reused"])
        # v0.9.37 P2-§3：不可信记录不用于指定补跑 seed 归属（保守运行标识），但已知异常路径要写入 superseded
        # 以便打标 / 几何排除（修复前既不隔离身份，也不排除异常路径，补跑返回前旧文件可顶替 PASS）
        assert new4.get("resubmit_tag") and new4.get("superseded"), new4
        sup4 = new4["superseded"][0]
        assert sup4["job_name"] == good[0]["job_name"] and sup4["result_path"] == good[0]["result_path"], sup4
        assert sup4["fingerprint"] == good[0]["fingerprint"] and \
            sup4["base_fingerprint"] == good[0]["base_fingerprint"], sup4
        assert new4["seed"] == good[0]["seed"], (new4, good[0])

        # ---- ⑤ 可选字段类型异常：诊断而非 TypeError；调度不再对已判坏的 seed 调用 int() ----
        for name, mutate in (("engine_key=[]", lambda r: r.update(engine_key=[])),
                             ("pae_path=5", lambda r: r.update(pae_path=5)),
                             ("pae_sha256=[]", lambda r: r.update(pae_sha256=[])),
                             ("seed='oops'", lambda r: r.update(seed="oops")),
                             ("seed=[]", lambda r: r.update(seed=[]))):
            path = os.path.join(tmp, f"t_{abs(hash(name)) % 99999}.jsonl")
            with open(path, "w", encoding="utf-8") as fh:
                for i, r in enumerate(good):
                    r2 = dict(r)
                    if i == 0:
                        mutate(r2)
                    fh.write(json.dumps(r2, ensure_ascii=False) + "\n")
            probs = identity.audit_cache([path])                      # 不抛异常
            assert len(probs) == 1 and probs[0]["kind"] == "recoverable" and "字段类型非法" in probs[0]["reason"], \
                (name, probs)
            p5 = scheduling.plan(scn, cand("A"), os.path.join(tmp, f"p5_{abs(hash(name)) % 99999}"), protocol="s05",
                                 cache_paths=[path])                  # 不再 ValueError / TypeError
            assert p5["evaluation_reused_jobs"] == 4 and p5["submissions"] == 1, (name, p5)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ============================================================
# 6g) 按记录核对替代关系 / 缺哈希合并诊断 / 身份未核实（v0.9.37）
# ============================================================
def _test_supersession_and_identity_trust() -> None:
    from .. import identity, scheduling
    tmp = tempfile.mkdtemp(prefix="pdd_sup_")
    try:
        chains = {"A": 30, "B": 30}
        seeds = [1000, 1001, 1002, 1003, 1004]
        d = _synthetic_scenario_dict()
        d["gates"] = {"s05": {"discard": 0.5, "review": 0.8, "source": "manual"}, "s1": {"source": "s00"}}
        scn = Scenario.load(_write_scene(tmp, d), overrides={"SELFTEST_TMP": tmp})
        thr = {"scenario": "selftest-demo", "engine_key": "primary",
               "protocol": {"name": "s05", "seeds": seeds}, "status": "ready", "accepted": True,
               "thresholds": {"s05_discard": {"value": 0.5}, "s05_review": {"value": 0.8},
                              "s1_pool_floor": {"value": 0.4}, "s1_axis2_highconf": {"value": 0.6}}}
        engines = {k: scn.engine(k) for k in scn.engines()}

        def result(root: str, job: str, seed: int, iptm: float, *, full: bool = True) -> None:
            dd = os.path.join(root, "primary_out", "g0", job, f"seed_{seed}", "predictions")
            os.makedirs(dd, exist_ok=True)
            with open(os.path.join(dd, f"{job}_summary_confidence_sample_0.json"), "w", encoding="utf-8") as fh:
                json.dump({"iptm": iptm, "ptm": iptm}, fh)
            _write_mmcif(os.path.join(dd, f"{job}_sample_0.cif"), chains, gap=5.0)
            if full:
                _write_full_data(os.path.join(dd, f"{job}_full_data_sample_0.json"), chains, 0.3, 4.0)

        def jsonl(path: str) -> List[Dict[str, Any]]:
            with open(path, encoding="utf-8") as fh:
                return [json.loads(line) for line in fh if line.strip()]

        def dump(path: str, rows: List[Dict[str, Any]]) -> str:
            with open(path, "w", encoding="utf-8") as fh:
                for r in rows:
                    fh.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
            return path

        def cand(name: str, suffix: str) -> str:
            p = os.path.join(tmp, f"{name}_{suffix}.csv")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(f"id,sequence\n{name},M" + suffix * 109 + "\n")
            return p

        def cand_ab() -> str:
            p = os.path.join(tmp, "AB.csv")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("id,sequence\nA,M" + "A" * 109 + "\nB,M" + "C" * 109 + "\n")
            return p

        def summaries(root: str) -> str:
            return os.path.join(root, "**", "*summary_confidence_sample_0.json")

        def label_map(globs, reqs) -> Dict[str, Dict[str, Any]]:
            return {r["candidate"]: r for r in labeling.label(scn, thr, globs, requests=reqs)}

        def geo_map(root: str, reqs) -> Dict[str, Dict[str, Any]]:
            recs = geometry.collect_records(scn, root, requests=reqs)
            _, summ = geometry.evaluate_batch(scn, recs)
            return {r["candidate"]: r for r in summ}

        # ---- ① 两个不同输入（A/B）共享前 N 个历史作业名（N = 0 / 2 / 5）----
        # v0.9.36 按作业名 + seed 整组移除：N=2 时 B 从 5/5 缩成 3/3、中位 0.10 → 0.90；
        # N=5 时 B 整行消失。修复后按记录核对输入指纹 / 规范化路径，只排除真正被替代的旧路径。
        for n_shared in (0, 2, 5):
            tag = f"sh{n_shared}"
            p_a0 = scheduling.plan(scn, cand("A", "A"), os.path.join(tmp, f"{tag}_pa0"), protocol="s05")
            p_b0 = scheduling.plan(scn, cand("B", "C"), os.path.join(tmp, f"{tag}_pb0"), protocol="s05")

            def patch(rows: List[Dict[str, Any]], base_dir: str, n: int = n_shared) -> List[Dict[str, Any]]:
                out = []
                for i, r in enumerate(rows):
                    r = dict(r)
                    if i < n:
                        legacy = f"legacy--s05--primary--seed{r['seed']}"
                        r["job_name"] = legacy
                        ip = r.get("input")
                        if ip and not os.path.isabs(ip):
                            ip = os.path.join(base_dir, ip)
                        if ip and os.path.isfile(ip):
                            with open(ip, encoding="utf-8") as fh:
                                job = json.load(fh)                 # job 输入 JSON 是列表
                            for item in (job if isinstance(job, list) else [job]):
                                if isinstance(item, dict):
                                    item["name"] = legacy
                            with open(ip, "w", encoding="utf-8") as fh:
                                json.dump(job, fh)
                    out.append(r)
                return out

            req_a = patch(jsonl(p_a0["requests"]), os.path.dirname(p_a0["requests"]))
            req_b = patch(jsonl(p_b0["requests"]), os.path.dirname(p_b0["requests"]))
            root_a, root_b = os.path.join(tmp, f"{tag}_ha"), os.path.join(tmp, f"{tag}_hb")
            vals_b = [0.10, 0.10, 0.10, 0.90, 0.90]
            for r in req_a:
                result(root_a, r["job_name"], r["seed"], 0.90)
            for r, v in zip(req_b, vals_b):
                result(root_b, r["job_name"], r["seed"], v)
            req_a_p = dump(os.path.join(os.path.dirname(p_a0["requests"]), f"{tag}_reqa.jsonl"), req_a)
            req_b_p = dump(os.path.join(os.path.dirname(p_b0["requests"]), f"{tag}_reqb.jsonl"), req_b)
            cache_a = identity.register(scn, os.path.join(tmp, f"{tag}_ca"), engine_key="primary",
                                        protocol="s05", results_glob=summaries(root_a),
                                        requests=[req_a_p])["cache"]
            cache_b = identity.register(scn, os.path.join(tmp, f"{tag}_cb"), engine_key="primary",
                                        protocol="s05", results_glob=summaries(root_b),
                                        requests=[req_b_p])["cache"]
            for r in req_a[:n_shared]:
                os.remove(os.path.join(root_a, "primary_out", "g0", r["job_name"], f"seed_{r['seed']}",
                                       "predictions", f"{r['job_name']}_full_data_sample_0.json"))
            pj = scheduling.plan(scn, cand_ab(), os.path.join(tmp, f"{tag}_joint"), protocol="s05",
                                 cache_paths=[cache_a, cache_b])
            ev = jsonl(pj["evaluation"])
            assert sum(1 for r in ev if r["reused"]) == 10 - n_shared and \
                sum(1 for r in ev if not r["reused"]) == n_shared, (n_shared, pj)
            assert sum(1 for r in ev if r["id"] == "A") == 5 and \
                sum(1 for r in ev if r["id"] == "B") == 5, (n_shared, ev)
            if not n_shared:
                out = label_map([summaries(root_a), summaries(root_b)], [pj["evaluation"]])
                assert out["B"]["n_seeds"] == 5 and out["B"]["n_readings"] == 5 \
                    and out["B"]["median_iptm"] == 0.10 and out["B"]["s05"] == "DROP", out["B"]
                assert out["A"]["n_seeds"] == 5 and out["A"]["median_iptm"] == 0.90 \
                    and out["A"]["s05"] == "PASS", out["A"]
                gb = geo_map(root_a, [pj["evaluation"]])
                assert gb["B"]["n_seeds"] == 5 and gb["B"]["geometry_status"] == "PASS", gb["B"]
                continue
            new_rows = [r for r in ev if not r["reused"]]
            assert all(r.get("resubmit_tag") and r.get("superseded") for r in new_rows), (n_shared, new_rows)
            for r in new_rows:
                assert all(e.get("fingerprint") and e.get("base_fingerprint") and e.get("result_path")
                           and e["result_path"].startswith(os.path.abspath(root_a))
                           for e in r["superseded"]), (n_shared, r)
            new_root = os.path.join(tmp, f"{tag}_new")
            for r in new_rows:
                result(new_root, r["job_name"], r["seed"], 0.90)
            globs = [summaries(root_a), summaries(root_b), summaries(new_root)]
            out = label_map(globs, [pj["evaluation"]])
            # B 在双方联合运行时必须与单独评估一致（5/5、5 条读数、中位 0.10、DROP），不得缩成 3/3
            assert out["B"]["n_seeds"] == 5 and out["B"]["n_expected_seeds"] == 5 \
                and out["B"]["n_readings"] == 5 and out["B"]["median_iptm"] == 0.10 \
                and out["B"]["s05"] == "DROP", (n_shared, out["B"])
            assert out["A"]["n_seeds"] == 5 and out["A"]["n_expected_seeds"] == 5 \
                and out["A"]["n_readings"] == 5 and out["A"]["median_iptm"] == 0.90 \
                and out["A"]["s05"] == "PASS", (n_shared, out["A"])
            g = geo_map(new_root, [pj["evaluation"]])
            assert g["B"]["n_seeds"] == 5 and g["B"]["n_expected_seeds"] == 5 \
                and g["B"]["n_missing_results"] == 0 and g["B"]["geometry_status"] == "PASS", \
                (n_shared, g["B"])
            assert g["A"]["n_seeds"] == 5 and g["A"]["geometry_status"] == "PASS", (n_shared, g["A"])
            pr = scheduling.plan(scn, cand_ab(), os.path.join(tmp, f"{tag}_jr"), protocol="s05",
                                 cache_paths=[cache_b, cache_a])
            evr = jsonl(pr["evaluation"])

            def sig(rows: List[Dict[str, Any]]) -> List[Any]:
                return sorted((r["id"], r["seed"], r["job_name"], bool(r["reused"]),
                               tuple(sorted(e.get("result_path", "")
                                            for e in (r.get("superseded") or []))))
                              for r in rows)

            assert sig(ev) == sig(evr), n_shared           # 交换两个缓存顺序结果一致

        # ---- ② 同一输入的独立复跑（同 seed 两条有效路径）：只排除被点名的旧路径 ----
        p0 = scheduling.plan(scn, cand("A", "A"), os.path.join(tmp, "ind_p0"), protocol="s05")
        rows0 = jsonl(p0["requests"])
        r1 = os.path.join(tmp, "ind_r1")
        vals = {1000: 0.10, 1001: 0.10, 1002: 0.10, 1003: 0.90, 1004: 0.90}
        for r in rows0:
            result(r1, r["job_name"], r["seed"], vals[r["seed"]])
        c1 = identity.register(scn, os.path.join(tmp, "ind_c1"), engine_key="primary", protocol="s05",
                               results_glob=summaries(r1), requests=[p0["requests"]])["cache"]
        arow0 = rows0[0]
        os.remove(os.path.join(r1, "primary_out", "g0", arow0["job_name"], f"seed_{arow0['seed']}",
                               "predictions", f"{arow0['job_name']}_full_data_sample_0.json"))
        r2 = os.path.join(tmp, "ind_r2")
        result(r2, arow0["job_name"], arow0["seed"], 0.90)
        c2 = identity.register(scn, os.path.join(tmp, "ind_c2"), engine_key="primary", protocol="s05",
                               results_glob=summaries(r2), requests=[p0["requests"]])["cache"]
        pa = scheduling.plan(scn, cand("A", "A"), os.path.join(tmp, "ind_pa"), protocol="s05", cache_paths=[c1])
        eva = jsonl(pa["evaluation"])
        new_a = [r for r in eva if not r["reused"]]
        assert sum(1 for r in eva if r["reused"]) == 4 and len(new_a) == 1 \
            and pa["resubmitted_jobs"] == 1, pa
        exp_old = os.path.abspath(os.path.join(r1, "primary_out", "g0", arow0["job_name"],
                                               f"seed_{arow0['seed']}", "predictions",
                                               f"{arow0['job_name']}_summary_confidence_sample_0.json"))
        sup_a = new_a[0].get("superseded") or []
        assert len(sup_a) == 1 and sup_a[0].get("result_path") == exp_old, (sup_a, exp_old)
        r3 = os.path.join(tmp, "ind_r3")
        for r in new_a:
            result(r3, r["job_name"], r["seed"], 0.10)
        c3 = identity.register(scn, os.path.join(tmp, "ind_c3"), engine_key="primary", protocol="s05",
                               results_glob=summaries(r3), requests=[pa["requests"]])["cache"]
        pb = scheduling.plan(scn, cand("A", "A"), os.path.join(tmp, "ind_pb"), protocol="s05",
                             cache_paths=[c1, c2])
        evb = jsonl(pb["evaluation"])
        seed1000 = [r for r in evb if r["seed"] == 1000]
        assert len(evb) == 5 and all(r["reused"] for r in evb) and len(seed1000) == 1 \
            and seed1000[0]["result_path"].startswith(os.path.abspath(r2)), evb
        globs3 = [summaries(r1), summaries(r2), summaries(r3)]
        for tag, reqs in (("补跑→复用", [pa["evaluation"], pb["evaluation"]]),
                          ("复用→补跑", [pb["evaluation"], pa["evaluation"]])):
            out = label_map(globs3, reqs)["A"]
            assert out["n_seeds"] == 5 and out["n_expected_seeds"] == 5 and out["n_readings"] == 6 \
                and out["median_iptm"] == 0.50 and out["s05"] == "REVIEW", (tag, out)
        pall = scheduling.plan(scn, cand("A", "A"), os.path.join(tmp, "ind_pall"), protocol="s05",
                               cache_paths=[c1, c2, c3])
        evall = jsonl(pall["evaluation"])
        assert len(evall) == 6 and all(r["reused"] for r in evall), evall
        out = label_map(globs3, [pall["evaluation"]])["A"]
        assert out["n_seeds"] == 5 and out["n_readings"] == 6 and out["median_iptm"] == 0.50 \
            and out["s05"] == "REVIEW", out

        # ---- ③ 预期 seed 集合不得被缩小；信息不足时拒绝含糊的合并 ----
        self_row = dict(evb[0])
        self_row["superseded"] = [{
            "job_name": self_row["job_name"], "result_path": self_row["result_path"],
            "fingerprint": self_row["fingerprint"], "base_fingerprint": self_row["base_fingerprint"],
            "result_sha256": self_row.get("result_sha256")}]
        shrink = dump(os.path.join(tmp, "shrink.jsonl"), [self_row] + evb[1:])
        _expect_error(labeling.load_request_map, [shrink], scn, needle="预期数被缩小",
                      what="移除唯一 seed 行")
        bad_entry = dict(evb[0])
        bad_entry["superseded"] = [{
            "job_name": evb[0]["job_name"], "result_path": evb[0]["result_path"],
            "fingerprint": evb[0]["fingerprint"], "base_fingerprint": None}]
        amb1 = dump(os.path.join(tmp, "amb1.jsonl"), [bad_entry] + evb[1:])
        _expect_error(labeling.load_request_map, [amb1], scn, needle="拒绝含糊的合并",
                      what="条目指纹不完整")

        # ---- ④ 同一路径完整登记 + 缺哈希登记：诊断不抛 TypeError，保留无关有效记录 ----
        p2 = scheduling.plan(scn, cand("A", "A"), os.path.join(tmp, "s2_p0"), protocol="s05")
        rows2 = jsonl(p2["requests"])
        root2 = os.path.join(tmp, "s2_root")
        for r in rows2:
            result(root2, r["job_name"], r["seed"], 0.90)
        good = identity.register(scn, os.path.join(tmp, "s2_good"), engine_key="primary", protocol="s05",
                                 results_glob=summaries(root2), requests=[p2["requests"]])["cache"]
        good_rows = jsonl(good)
        for mode in ("missing", "null", "empty"):
            mut = dict(good_rows[0])
            if mode == "missing":
                mut.pop("pae_sha256", None)
            elif mode == "null":
                mut["pae_sha256"] = None
            else:
                mut["pae_sha256"] = ""
            cgood = dump(os.path.join(tmp, f"s2_{mode}_good.jsonl"), good_rows)
            cbad = dump(os.path.join(tmp, f"s2_{mode}_bad.jsonl"), [mut])
            cmf = dump(os.path.join(tmp, f"s2_{mode}_fwd.jsonl"), good_rows + [mut])
            cmr = dump(os.path.join(tmp, f"s2_{mode}_rev.jsonl"), [mut] + good_rows)
            for k, (tag, paths) in enumerate((("good,bad", [cgood, cbad]), ("bad,good", [cbad, cgood]),
                                              ("合并正序", [cmf]), ("合并逆序", [cmr]))):
                probs = identity.audit_cache(paths, engines=engines)      # 不得抛 TypeError
                assert not any(p.get("kind") == "fatal" for p in probs), (mode, tag, probs)
                assert any("pae_sha256" in str(p.get("reason")) or "哈希" in str(p.get("reason"))
                           for p in probs), (mode, tag, probs)
                pp = scheduling.plan(scn, cand("A", "A"), os.path.join(tmp, f"p2_{mode}_{k}"),
                                     protocol="s05", cache_paths=paths)
                assert pp["evaluation_reused_jobs"] >= 4, (mode, tag, pp)  # 无关有效记录仍保留
            if mode == "missing":
                sp = good_rows[0]["result_path"]
                with open(sp, encoding="utf-8") as fh:
                    orig = fh.read()
                with open(sp, "w", encoding="utf-8") as fh:
                    json.dump({"iptm": 0.11, "ptm": 0.11}, fh)
                try:
                    probs_f = identity.audit_cache([cgood, cbad], engines=engines)
                    assert any(p.get("kind") == "fatal" for p in probs_f), probs_f
                    _expect_error(scheduling.plan, scn, cand("A", "A"), os.path.join(tmp, "s2_fatal"),
                                  protocol="s05", cache_paths=[cgood, cbad], needle="必须中止",
                                  what="缺哈希合并 + summary 哈希矛盾")
                finally:
                    with open(sp, "w", encoding="utf-8") as fh:
                        fh.write(orig)

        # ---- ⑤ 身份未核实（seed 被改 / 缺哈希 / 缓存 iptm 被改 / engine 缺失或未知）----
        # 补跑返回前两种扫描范围都保持 PENDING（旧异常文件不得顶替）；异常路径写入 superseded 供排除。
        p3 = scheduling.plan(scn, cand("A", "A"), os.path.join(tmp, "s3_p0"), protocol="s05")
        rows3 = jsonl(p3["requests"])
        root3 = os.path.join(tmp, "s3_hist")
        for r in rows3:
            result(root3, r["job_name"], r["seed"], 0.90)
        good3 = identity.register(scn, os.path.join(tmp, "s3_good"), engine_key="primary", protocol="s05",
                                  results_glob=summaries(root3), requests=[p3["requests"]])["cache"]
        rows_good3 = jsonl(good3)
        variants = (
            ("①a seed改错+缺pae_sha256", {"seed": 1001}, True),
            ("①b seed改错+缺pae_sha256+改iptm", {"seed": 1001, "iptm": 0.10}, True),
            ("②a seed改错+缺engine_key", {"seed": 1001, "_pop": ["engine_key"]}, False),
            ("②b seed改错+未知engine_key", {"seed": 1001, "engine_key": "ghost"}, False),
        )
        for idx, (name, mut, drop_pae) in enumerate(variants):
            rows_v = [dict(r) for r in rows_good3]
            row0 = rows_v[0]
            for k, v in mut.items():
                if k == "_pop":
                    for kk in v:
                        row0.pop(kk, None)
                else:
                    row0[k] = v
            if drop_pae:
                row0.pop("pae_sha256", None)
            cpath = dump(os.path.join(tmp, f"s3_c{idx}.jsonl"), rows_v)
            probs = identity.audit_cache([cpath], engines=engines)
            mine = [p for p in probs if p.get("result_path") == rows_good3[0]["result_path"]]
            assert len(mine) >= 1 and all(p.get("kind") == "recoverable" for p in mine) \
                and any(p.get("untrusted_identity") for p in mine), (name, mine)
            pp = scheduling.plan(scn, cand("A", "A"), os.path.join(tmp, f"s3_var{idx}"), protocol="s05",
                                 cache_paths=[cpath])
            ev = jsonl(pp["evaluation"])
            new3 = [r for r in ev if not r["reused"]]
            assert sum(1 for r in ev if r["reused"]) == 4 and len(new3) == 1 \
                and pp["resubmitted_jobs"] == 1, (name, pp)
            assert new3[0].get("resubmit_tag") and new3[0].get("superseded") \
                and all(e.get("result_path") and e.get("fingerprint") and e.get("base_fingerprint")
                        for e in new3[0]["superseded"]), (name, new3[0])
            new_root = os.path.join(tmp, f"s3_new{idx}")
            os.makedirs(new_root, exist_ok=True)
            for tag, globs in (("空新目录", [summaries(new_root)]),
                               ("共同父目录", [summaries(root3), summaries(new_root)])):
                out = label_map(globs, [pp["evaluation"]])["A"]
                assert out["s05"] == "PENDING" and out["n_seeds"] == 4 \
                    and out["n_expected_seeds"] == 5 and out["n_readings"] == 4, (name, tag, out)
            gn = geo_map(new_root, [pp["evaluation"]])["A"]
            assert gn["n_seeds"] == 4 and gn["n_expected_seeds"] == 5 \
                and gn["n_missing_results"] == 1 and gn["geometry_status"] == "PENDING", (name, gn)
            for r in new3:
                result(new_root, r["job_name"], r["seed"], 0.90)
            out = label_map([summaries(root3), summaries(new_root)], [pp["evaluation"]])["A"]
            assert out["n_seeds"] == 5 and out["n_expected_seeds"] == 5 and out["n_readings"] == 5 \
                and out["median_iptm"] == 0.90 and out["s05"] == "PASS", (name, out)
            gf = geo_map(new_root, [pp["evaluation"]])["A"]
            assert gf["n_seeds"] == 5 and gf["n_expected_seeds"] == 5 \
                and gf["n_missing_results"] == 0 and gf["geometry_status"] == "PASS", (name, gf)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)



# ============================================================
# 6h) 身份未经核验为默认状态 / 同路径坏副本不排除已核验登记 / 多清单合并按记录消费（v0.9.38）
# ============================================================
def _test_identity_default_unverified() -> None:
    from .. import identity, scheduling
    tmp = tempfile.mkdtemp(prefix="pdd_trust_")
    try:
        chains = {"A": 30, "B": 30}
        seeds = [1000, 1001, 1002, 1003, 1004]
        d = _synthetic_scenario_dict()
        d["gates"] = {"s05": {"discard": 0.5, "review": 0.8, "source": "manual"}, "s1": {"source": "s00"}}
        scn = Scenario.load(_write_scene(tmp, d), overrides={"SELFTEST_TMP": tmp})
        thr = {"scenario": "selftest-demo", "engine_key": "primary",
               "protocol": {"name": "s05", "seeds": seeds}, "status": "ready", "accepted": True,
               "thresholds": {"s05_discard": {"value": 0.5}, "s05_review": {"value": 0.8},
                              "s1_pool_floor": {"value": 0.4}, "s1_axis2_highconf": {"value": 0.6}}}
        engines = {k: scn.engine(k) for k in scn.engines()}

        def result(root: str, job: str, seed: int, iptm: float) -> str:
            dd = os.path.join(root, "primary_out", "g0", job, f"seed_{seed}", "predictions")
            os.makedirs(dd, exist_ok=True)
            with open(os.path.join(dd, f"{job}_summary_confidence_sample_0.json"), "w", encoding="utf-8") as fh:
                json.dump({"iptm": iptm, "ptm": iptm}, fh)
            _write_mmcif(os.path.join(dd, f"{job}_sample_0.cif"), chains, gap=5.0)
            fd = os.path.join(dd, f"{job}_full_data_sample_0.json")
            _write_full_data(fd, chains, 0.3, 4.0)
            return fd

        def jsonl(path: str) -> List[Dict[str, Any]]:
            with open(path, encoding="utf-8") as fh:
                return [json.loads(line) for line in fh if line.strip()]

        def dump(path: str, rows: List[Dict[str, Any]]) -> str:
            with open(path, "w", encoding="utf-8") as fh:
                for r in rows:
                    fh.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
            return path

        cand = os.path.join(tmp, "A.csv")
        with open(cand, "w", encoding="utf-8") as fh:
            fh.write("id,sequence\nA,M" + "A" * 109 + "\n")

        def summaries(root: str) -> str:
            return os.path.join(root, "**", "*summary_confidence_sample_0.json")

        def plan(name: str, caches: Optional[List[str]] = None) -> Dict[str, Any]:
            return scheduling.plan(scn, cand, os.path.join(tmp, name), protocol="s05", cache_paths=caches or [])

        def register(name: str, root: str, reqs: List[str]) -> str:
            return identity.register(scn, os.path.join(tmp, name), engine_key="primary", protocol="s05",
                                     results_glob=summaries(root), requests=reqs)["cache"]

        def label_one(globs, reqs) -> Dict[str, Any]:
            return {r["candidate"]: r for r in labeling.label(scn, thr, globs, requests=reqs)}["A"]

        def geo_one(root: str, reqs) -> Dict[str, Any]:
            recs = geometry.collect_records(scn, root, requests=reqs)
            _, summ = geometry.evaluate_batch(scn, recs)
            return {r["candidate"]: r for r in summ}["A"]

        def pending_before(name: str, new_root: str, old_root: str, ev: str, victim_path: str) -> None:
            """补跑返回前：只扫新目录 / 扫共同父目录都保持 PENDING 4/5，几何缺 1。"""
            for tag, globs in (("空新目录", [summaries(new_root)]), ("共同父目录", [summaries(old_root), summaries(new_root)])):
                out = label_one(globs, [ev])
                assert out["s05"] == "PENDING" and out["n_seeds"] == 4 and out["n_expected_seeds"] == 5 \
                    and out["n_readings"] == 4, (name, tag, out)
                g = geo_one(tmp if tag == "共同父目录" else new_root, [ev])
                assert g["n_seeds"] == 4 and g["n_expected_seeds"] == 5 and g["n_missing_results"] == 1 \
                    and g["geometry_status"] == "PENDING", (name, tag, g)

        # 基线：5 个 seed 的完整登记（seed 1000 的记录是后续各变体的篡改对象）
        p0 = plan("p0")
        rows0 = jsonl(p0["requests"])
        root0 = os.path.join(tmp, "root0")
        full0 = {r["seed"]: result(root0, r["job_name"], r["seed"], 0.90) for r in rows0}
        good = jsonl(register("c0", root0, [p0["requests"]]))
        assert len(good) == 5 and identity.audit_cache([os.path.join(tmp, "c0", "cache.jsonl")], engines=engines) == []
        victim = next(r for r in good if r["seed"] == 1000)
        victim_idx = next(i for i, r in enumerate(good) if r["seed"] == 1000)   # 登记顺序按目录扫描，不按 seed
        job0 = next(r for r in rows0 if r["seed"] == 1000)["job_name"]

        # ---- ① 身份未经核验是默认状态：结构损坏 / 类型异常的早退分支不再按自报 seed 归属 ----
        # v0.9.37 的早退分支（缺字段 / 类型非法）不带 untrusted_identity，调度器按自报 seed 归属：seed 被改成
        # 1001 且 pae_sha256=null 的行挂到已有有效结果的 1001 上，真正要补的 1000 沿用旧作业名且无补跑标识，
        # 旧文件在补跑前就能让扫共同父目录的打标 / 几何 / 验收全部通过
        variants = (
            ("仅 seed 错位", {"seed": 1001}, ()),
            ("仅哈希 null", {"pae_sha256": None}, ()),
            ("seed 错位 + 删哈希键", {"seed": 1001}, ("pae_sha256",)),
            ("seed 错位 + 哈希 null", {"seed": 1001, "pae_sha256": None}, ()),
            ("seed 错位 + iptm 存成字符串", {"seed": 1001, "iptm": "0.9"}, ()),
            ("seed 错位 + engine_key 空数组", {"seed": 1001, "engine_key": []}, ()),
        )
        for i, (name, mut, pop) in enumerate(variants):
            rows_v = [dict(r) for r in good]
            for k, v in mut.items():
                rows_v[victim_idx][k] = v
            for k in pop:
                rows_v[victim_idx].pop(k, None)
            cpath = dump(os.path.join(tmp, f"v{i}.jsonl"), rows_v)
            probs = identity.audit_cache([cpath], engines=engines)
            mine = [p for p in probs if p.get("result_path") == victim["result_path"]]
            assert len(probs) == 1 and len(mine) == 1 and mine[0]["kind"] == "recoverable" \
                and mine[0].get("untrusted_identity") is True and mine[0].get("identity_verified") is False, (name, probs)
            pp = plan(f"vp{i}", [cpath])
            ev = jsonl(pp["evaluation"])
            new = [r for r in ev if not r["reused"]]
            assert sum(1 for r in ev if r["reused"]) == 4 and len(new) == 1 and new[0]["seed"] == 1000 \
                and pp["resubmitted_jobs"] == 1 and new[0].get("resubmit_tag"), (name, pp)
            assert new[0]["job_name"] != job0 and "--r" in new[0]["job_name"] and new[0]["job_name"].startswith(job0), \
                (name, new[0]["job_name"])
            sup = new[0]["superseded"]
            assert len(sup) == 1 and sup[0]["result_path"] == victim["result_path"] \
                and sup[0]["fingerprint"] == victim["fingerprint"] \
                and sup[0]["base_fingerprint"] == victim["base_fingerprint"], (name, sup)
            assert all(a.get("identity_verified") is False for a in pp["cache_audit"]), (name, pp["cache_audit"])
            new_root = os.path.join(tmp, f"vnew{i}")
            os.makedirs(new_root, exist_ok=True)
            pending_before(name, new_root, root0, pp["evaluation"], victim["result_path"])
            for r in new:
                result(new_root, r["job_name"], r["seed"], 0.90)
            out = label_one([summaries(root0), summaries(new_root)], [pp["evaluation"]])
            assert out["n_seeds"] == 5 and out["n_expected_seeds"] == 5 and out["n_readings"] == 5 \
                and out["median_iptm"] == 0.90 and out["s05"] == "PASS", (name, out)
            g = geo_one(new_root, [pp["evaluation"]])
            assert g["n_seeds"] == 5 and g["n_missing_results"] == 0 and g["geometry_status"] == "PASS", (name, g)

        # ---- ② 同一路径既有已核验登记又有坏副本：只隔离坏副本，不排除已核验的复用路径 ----
        # v0.9.37 把坏副本（seed=null）的同一路径写进 1004 补跑行的 superseded，排除集合跨 seed 生效，
        # 1000 的已核验读数被打标 / 几何跳过——新作业全部收齐后仍 4/5
        four = [r for r in good if r["seed"] != 1004]
        c_four = dump(os.path.join(tmp, "four.jsonl"), four)
        c_bad = dump(os.path.join(tmp, "bad.jsonl"), [dict(victim, seed=None)])
        for k, paths in enumerate(([c_four], [c_four, c_bad], [c_bad, c_four])):
            probs = identity.audit_cache(paths, engines=engines)
            if len(paths) == 1:
                assert probs == [], probs
            else:
                assert len(probs) == 1 and probs[0].get("duplicate_of_verified") is True \
                    and probs[0].get("identity_verified") is False and "路径不排除" in probs[0]["reason"], probs
            pp = plan(f"cp{k}", paths)
            ev = jsonl(pp["evaluation"])
            new = [r for r in ev if not r["reused"]]
            assert sum(1 for r in ev if r["reused"]) == 4 and len(new) == 1 and new[0]["seed"] == 1004 \
                and pp["submissions"] == 1, (k, pp)
            assert not new[0].get("superseded") and not new[0].get("resubmit_tag"), (k, new[0])
            assert bool([a for a in pp["cache_audit"] if a.get("duplicate_of_verified")]) == (len(paths) > 1), pp["cache_audit"]
            new_root = os.path.join(tmp, f"cnew{k}")
            for r in new:
                result(new_root, r["job_name"], r["seed"], 0.90)
            out = label_one([summaries(new_root)], [pp["evaluation"]])       # 只扫新目录也能看到复用读数
            assert out["n_seeds"] == 5 and out["n_expected_seeds"] == 5 and out["n_readings"] == 5 \
                and out["s05"] == "PASS", (k, out)
            g = geo_one(new_root, [pp["evaluation"]])
            assert g["n_seeds"] == 5 and g["n_missing_results"] == 0 and g["geometry_status"] == "PASS", (k, g)
        # 坏副本的输入指纹 / summary 哈希格式有效却与已核验登记不同 → 来源冲突，按现有严重冲突规则中止
        for j, conf in enumerate((dict(victim, seed=None, fingerprint="f" * 64),
                                  dict(victim, seed=None, result_sha256="a" * 64))):
            c_conf = dump(os.path.join(tmp, f"conf{j}.jsonl"), [conf])
            probs = identity.audit_cache([c_four, c_conf], engines=engines)
            assert any(p.get("kind") == "fatal" and "来源冲突" in p["reason"] for p in probs), (j, probs)
            _expect_error(scheduling.plan, scn, cand, os.path.join(tmp, f"conflict{j}"), protocol="s05",
                          cache_paths=[c_four, c_conf], needle="必须中止", what=f"坏副本与已核验登记矛盾 {j}")

        # ---- ③ 旧提交 + 补跑 + 同名独立复跑三份清单合并：按记录消费，被替代的旧提交不再回到预期集合 ----
        four_b = dump(os.path.join(tmp, "four_b.jsonl"), [r for r in good if r["seed"] != 1000])   # 1001–1004 有效
        first = plan("first", [four_b])
        assert first["submissions"] == 1 and jsonl(first["requests"])[0]["job_name"] == job0
        indep = os.path.join(tmp, "indep")
        for r in jsonl(first["requests"]):
            result(indep, r["job_name"], r["seed"], 0.90)
        c_other = register("c_other", indep, [first["requests"]])
        repeat = plan("repeat", [four_b, c_other])
        assert repeat["submissions"] == 0 and repeat["evaluation_reused_jobs"] == 5
        prev = os.path.join(tmp, "prev")
        for r in jsonl(first["requests"]):
            result(prev, r["job_name"], r["seed"], 0.90)
        c_orig = register("c_orig", prev, [first["requests"]])
        os.remove(os.path.join(prev, "primary_out", "g0", job0, "seed_1000", "predictions", f"{job0}_full_data_sample_0.json"))
        latest = plan("latest", [four_b, c_orig])
        new_l = [r for r in jsonl(latest["evaluation"]) if not r["reused"]]
        assert len(new_l) == 1 and new_l[0].get("resubmit_tag") and len(new_l[0]["superseded"]) == 1 \
            and os.path.abspath(new_l[0]["superseded"][0]["result_path"]) == os.path.abspath(
                victim["result_path"].replace(root0, prev)), (new_l, victim)
        m_new = os.path.join(tmp, "m_new")
        for r in new_l:
            result(m_new, r["job_name"], r["seed"], 0.90)
        globs_m = [summaries(root0), summaries(indep), summaries(prev), summaries(m_new)]
        for tag, plans, n_read in (("仅补跑", [latest], 5), ("首次提交+补跑", [first, latest], 5),
                                   ("补跑+独立复跑", [latest, repeat], 6),
                                   ("首次提交+补跑+独立复跑", [first, latest, repeat], 6),
                                   ("独立复跑+补跑+首次提交", [repeat, latest, first], 6)):
            reqs = [p["evaluation"] for p in plans]
            jm = labeling.load_request_map(reqs, scn=scn)
            n_new = sum(1 for meta in jm.values() for r in meta["rows"] if not r["reused"])
            assert n_new == 1, (tag, n_new)            # 旧提交行已移除，只剩本轮补跑的 1 条新提交
            # 排除集合按物理文件身份记（v0.9.39 P1-§2）
            assert labeling.superseded_paths(jm) == {identity.file_key(
                        os.path.join(prev, "primary_out", "g0", job0, "seed_1000", "predictions",
                                     f"{job0}_summary_confidence_sample_0.json"))}, (tag, labeling.superseded_paths(jm))
            out = label_one(globs_m, reqs)
            assert out["n_seeds"] == 5 and out["n_expected_seeds"] == 5 and out["n_readings"] == n_read \
                and out["median_iptm"] == 0.90 and out["s05"] == "PASS", (tag, out)
            g = geo_one(tmp, reqs)
            assert g["n_seeds"] == 5 and g["n_missing_results"] == 0 and g["geometry_status"] == "PASS", (tag, g)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ============================================================
# 6i) 物理文件身份（软链接 / 硬链接别名）/ 双指纹归属核对 / 坏路径字段 / 复用输出目录 / 无效摘要格式（v0.9.39）
# ============================================================
def _test_physical_identity_and_fingerprint_checks() -> None:
    from .. import identity, scheduling
    tmp = tempfile.mkdtemp(prefix="pdd_phys_")
    try:
        chains = {"A": 30, "B": 30}
        seeds = [1000, 1001, 1002, 1003, 1004]
        d = _synthetic_scenario_dict()
        d["gates"] = {"s05": {"discard": 0.5, "review": 0.8, "source": "manual"}, "s1": {"source": "s00"}}
        scn = Scenario.load(_write_scene(tmp, d), overrides={"SELFTEST_TMP": tmp})
        thr = {"scenario": "selftest-demo", "engine_key": "primary",
               "protocol": {"name": "s05", "seeds": seeds}, "status": "ready", "accepted": True,
               "thresholds": {"s05_discard": {"value": 0.5}, "s05_review": {"value": 0.8},
                              "s1_pool_floor": {"value": 0.4}, "s1_axis2_highconf": {"value": 0.6}}}
        engines = {k: scn.engine(k) for k in scn.engines()}

        def result(root: str, job: str, seed: int, iptm: float) -> str:
            dd = os.path.join(root, "primary_out", "g0", job, f"seed_{seed}", "predictions")
            os.makedirs(dd, exist_ok=True)
            with open(os.path.join(dd, f"{job}_summary_confidence_sample_0.json"), "w", encoding="utf-8") as fh:
                json.dump({"iptm": iptm, "ptm": iptm}, fh)
            _write_mmcif(os.path.join(dd, f"{job}_sample_0.cif"), chains, gap=5.0)
            fd = os.path.join(dd, f"{job}_full_data_sample_0.json")
            _write_full_data(fd, chains, 0.3, 4.0)
            return fd

        def jsonl(path: str) -> List[Dict[str, Any]]:
            with open(path, encoding="utf-8") as fh:
                return [json.loads(line) for line in fh if line.strip()]

        def dump(path: str, rows: List[Dict[str, Any]]) -> str:
            with open(path, "w", encoding="utf-8") as fh:
                for r in rows:
                    fh.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
            return path

        def cand_file(name: str, letter: str) -> str:
            p = os.path.join(tmp, f"{name}.csv")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(f"id,sequence\n{name},M" + letter * 109 + "\n")
            return p

        cand_a = cand_file("A", "A")
        cand_b = cand_file("B", "G")

        def summaries(root: str) -> str:
            return os.path.join(root, "**", "*summary_confidence_sample_0.json")

        def plan(name: str, cand: str = cand_a, caches: Optional[List[str]] = None) -> Dict[str, Any]:
            return scheduling.plan(scn, cand, os.path.join(tmp, name), protocol="s05", cache_paths=caches or [])

        def register(name: str, root: str, reqs: List[str]) -> str:
            return identity.register(scn, os.path.join(tmp, name), engine_key="primary", protocol="s05",
                                     results_glob=summaries(root), requests=reqs)["cache"]

        def label_rows(globs, reqs) -> Dict[str, Dict[str, Any]]:
            return {r["candidate"]: r for r in labeling.label(scn, thr, globs, requests=reqs)}

        def geo_rows(root: str, reqs) -> Dict[str, Dict[str, Any]]:
            recs = geometry.collect_records(scn, root, requests=reqs)
            _, summ = geometry.evaluate_batch(scn, recs)
            return {r["candidate"]: r for r in summ}

        # 基线：A 的 5 个 seed（H，0.90）
        p0 = plan("p0")
        rows0 = jsonl(p0["requests"])
        root_h = os.path.join(tmp, "rootH")
        for r in rows0:
            result(root_h, r["job_name"], r["seed"], 0.90)
        c_h = register("cH", root_h, [p0["requests"]])
        good = jsonl(c_h)
        assert identity.audit_cache([c_h], engines=engines) == []
        # L：独立文件、同作业名、低读数 0.05
        root_l = os.path.join(tmp, "rootL")
        for r in rows0:
            result(root_l, r["job_name"], r["seed"], 0.05)
        c_l = register("cL", root_l, [p0["requests"]])
        # 软链接目录 → 同一物理文件；硬链接副本 → 同一物理文件；H2：独立生成且同值（真正独立的重复测量）
        alias = os.path.join(tmp, "aliasH")
        os.symlink(root_h, alias)
        c_s = register("cS", alias, [p0["requests"]])
        hard = os.path.join(tmp, "hardH")
        shutil.copytree(root_h, hard, copy_function=os.link)
        c_hd = register("cHd", hard, [p0["requests"]])
        root_h2 = os.path.join(tmp, "rootH2")
        for r in rows0:
            result(root_h2, r["job_name"], r["seed"], 0.90)
        c_h2 = register("cH2", root_h2, [p0["requests"]])
        phys = set()
        for r in jsonl(c_h):
            st = os.stat(r["result_path"])
            phys.add((st.st_dev, st.st_ino))
        assert len(phys) == 5

        # ---- ① 别名只算一份；独立同值读数保留（v0.9.39 P1-§2）----
        # 修复前按绝对路径字符串分组 / 去重：H 经别名再登记一次就被当成独立读数计两次（10 → 15，中位 0.475 → 0.90，DROP → PASS）
        for k, (paths, n_expect) in enumerate((([c_h, c_l], 10), ([c_h, c_h, c_l], 10), ([c_h, c_s, c_l], 10),
                                               ([c_l, c_s, c_h], 10), ([c_h, c_hd, c_l], 10), ([c_h, c_h2, c_l], 15))):
            pp = plan(f"alias{k}", caches=paths)
            assert pp["evaluation_reused_jobs"] == n_expect and pp["submissions"] == 0, (k, pp)
            ev = jsonl(pp["evaluation"])
            phys_eval = set()
            for r in ev:
                st = os.stat(r["result_path"])
                phys_eval.add((st.st_dev, st.st_ino))
            assert len(phys_eval) == n_expect, (k, len(phys_eval))
            out = label_rows([summaries(root_l)], [pp["evaluation"]])["A"]        # 只扫新目录，复用行并入读取
            median, verdict = (0.475, "DROP") if n_expect == 10 else (0.90, "PASS")
            assert out["n_seeds"] == 5 and out["n_expected_seeds"] == 5 and out["n_readings"] == n_expect \
                and abs(out["median_iptm"] - median) < 1e-9 and out["s05"] == verdict, (k, out)
            # 重叠 glob（真实目录 + 软链接目录 + 硬链接目录）不得重复计数
            out2 = label_rows([summaries(root_h), summaries(alias), summaries(hard), summaries(root_l)], [pp["evaluation"]])["A"]
            assert out2["n_readings"] == n_expect, (k, out2)
            g = geo_rows(alias, [pp["evaluation"]])["A"]
            assert g["n_seeds"] == 5 and g["n_missing_results"] == 0 and g["geometry_status"] == "PASS", (k, g)

        # ---- ② 基础指纹错配：两道检查（v0.9.39 P1-§3）----
        p_b = plan("pB", cand=cand_b)
        rows_b = jsonl(p_b["requests"])
        root_b = os.path.join(tmp, "rootB")
        for r in rows_b:
            result(root_b, r["job_name"], r["seed"], 0.90)
        b_all = jsonl(register("cB", root_b, [p_b["requests"]]))
        b4 = dump(os.path.join(tmp, "b4.jsonl"), [r for r in b_all if r["seed"] != 1000])
        exp_b = next(r for r in rows_b if r["seed"] == 1000)
        a_rec = next(r for r in good if r["seed"] == 1000)
        assert a_rec["fingerprint"] != exp_b["fingerprint"]
        c_first = dump(os.path.join(tmp, "first.jsonl"), [a_rec])
        wrong = dict(a_rec, base_fingerprint=exp_b["base_fingerprint"])
        c_mixed = dump(os.path.join(tmp, "mixed.jsonl"), [wrong])
        c_broken = dump(os.path.join(tmp, "broken.jsonl"), [dict(wrong, seed=None)])
        c_other = dump(os.path.join(tmp, "other.jsonl"), [dict(wrong, fingerprint=exp_b["fingerprint"])])
        for name, extra in (("clean", [c_first]), ("single", [c_mixed])):
            pp = plan(f"fp_{name}", cand=cand_b, caches=[b4, *extra])
            ev = jsonl(pp["evaluation"])
            new = [r for r in ev if not r["reused"]]
            assert pp["submissions"] == 1 and len(new) == 1 and new[0]["seed"] == 1000 \
                and new[0]["fingerprint"] == exp_b["fingerprint"], (name, pp)
            assert all(r["fingerprint"] == next(x for x in rows_b if x["seed"] == r["seed"])["fingerprint"]
                       for r in ev), name                                     # B 的评估行不再混入 A 的指纹
            if name == "single":
                assert new[0].get("resubmit_tag") and new[0].get("superseded") \
                    and new[0]["superseded"][0]["result_path"] == a_rec["result_path"], (name, new[0])
            else:
                assert pp["resubmitted_jobs"] == 0 and not new[0].get("superseded"), (name, new[0])
            if name == "single":
                audit = [a for a in pp["cache_audit"] if a.get("seed") == 1000]
                assert len(audit) == 1 and "重算结果不一致" in audit[0]["reason"] \
                    and audit[0]["cache"] == c_mixed, (name, pp["cache_audit"])
            else:
                assert pp["cache_audit"] == [], (name, pp["cache_audit"])
            new_root = os.path.join(tmp, f"fpnew_{name}")
            os.makedirs(new_root, exist_ok=True)
            out = label_rows([summaries(new_root)], [pp["evaluation"]])["B"]
            assert out["s05"] == "PENDING" and out["n_seeds"] == 4 and out["n_expected_seeds"] == 5 \
                and out["n_readings"] == 4, (name, out)
        for j, (paths, needle) in enumerate((([b4, c_first, c_mixed], "基础指纹"), ([b4, c_mixed, c_first], "基础指纹"),
                                             ([b4, c_first, c_broken], "来源冲突"), ([b4, c_first, c_other], "输入指纹"))):
            probs = identity.audit_cache(paths, engines=engines)
            assert any(p.get("kind") == "fatal" and needle in p["reason"] for p in probs), (j, probs)
            _expect_error(scheduling.plan, scn, cand_b, os.path.join(tmp, f"fpconf{j}"), protocol="s05",
                          cache_paths=paths, needle="来源冲突", what=f"同物理结果指纹矛盾 {j}")

        # ---- ③ 非字符串 result_path：原值留在审计、不进排除集合、保留补跑标识、补齐后可评估（v0.9.39 P2-§5）----
        for i, bad in enumerate((123, ["x"], {"a": 1})):
            rows_v = [dict(r) for r in good]
            rows_v[0]["result_path"] = bad
            cpath = dump(os.path.join(tmp, f"badpath{i}.jsonl"), rows_v)
            probs = identity.audit_cache([cpath], engines=engines)
            assert len(probs) == 1 and probs[0]["result_path"] == bad and "字段类型非法" in probs[0]["reason"], (bad, probs)
            pp = plan(f"badpath{i}", caches=[cpath])
            assert pp["submissions"] == 1 and pp["resubmitted_jobs"] == 1, (bad, pp)
            new = [r for r in jsonl(pp["evaluation"]) if not r["reused"]]
            assert len(new) == 1 and new[0].get("resubmit_tag"), (bad, new)
            for e in new[0].get("superseded") or []:
                assert not e.get("result_path") or isinstance(e["result_path"], str), (bad, e)
            audit = [a for a in pp["cache_audit"] if a.get("result_path") == bad]
            assert len(audit) == 1 and audit[0]["line"] == 1, (bad, pp["cache_audit"])
            new_root = os.path.join(tmp, f"badnew{i}")
            for r in new:
                result(new_root, r["job_name"], r["seed"], 0.90)
            for tag, globs in (("空新目录", [summaries(new_root)]), ("共同父目录", [summaries(root_h), summaries(new_root)])):
                out = label_rows(globs, [pp["evaluation"]])["A"]
                assert out["n_seeds"] == 5 and out["n_expected_seeds"] == 5 and out["n_readings"] == 5 \
                    and out["s05"] == "PASS", (bad, tag, out)
            g = geo_rows(new_root, [pp["evaluation"]])["A"]
            assert g["n_seeds"] == 5 and g["n_missing_results"] == 0 and g["geometry_status"] == "PASS", (bad, g)
        # 历史清单行 / superseded 条目里的坏路径：带文件与行号的诊断，不抛异常堆栈
        pp_ok = plan("cleanplan")
        rows_m = jsonl(pp_ok["evaluation"])
        rows_m[0]["result_path"] = 123
        bad_manifest = dump(os.path.join(tmp, "bad_manifest.jsonl"), rows_m)
        _expect_error(labeling.load_request_map, [bad_manifest], scn, needle="不是字符串", what="历史清单坏路径")
        rows_m2 = jsonl(pp_ok["evaluation"])
        rows_m2[0]["superseded"] = [{"job_name": "x", "result_path": 123, "fingerprint": "f" * 64,
                                    "base_fingerprint": "b" * 64}]
        assert labeling.superseded_paths(labeling.load_request_map(
            [dump(os.path.join(tmp, "bad_sup.jsonl"), rows_m2)], scn=scn)) == set()

        # ---- ④ 复用输出目录：清单外旧任务直接拒绝；新目录照常（v0.9.39 P2-§4）----
        c_four = dump(os.path.join(tmp, "four.jsonl"), [r for r in good if r["seed"] != 1000])
        reuse_dir = os.path.join(tmp, "reuse_out")
        first = scheduling.plan(scn, cand_a, reuse_dir, protocol="s05")
        assert first["submissions"] == 5
        for label, caches in (("复用 4 补 1", [c_four]), ("全部复用", [c_h])):
            _expect_error(scheduling.plan, scn, cand_a, reuse_dir, protocol="s05", cache_paths=caches,
                          needle="清单之外的旧任务", what=f"复用输出目录 {label}")
        fresh = scheduling.plan(scn, cand_a, os.path.join(tmp, "fresh_out"), protocol="s05", cache_paths=[c_four])
        assert fresh["submissions"] == 1
        found = {os.path.abspath(p) for p in glob.glob(os.path.join(fresh["jobs"], "**", "*.json"), recursive=True)}
        assert found == {os.path.abspath(r["input"]) for r in jsonl(fresh["requests"])}, found
        # 同一目录、同一份缓存重跑（幂等）：作业名一致 → 不算残留
        again = scheduling.plan(scn, cand_a, os.path.join(tmp, "fresh_out"), protocol="s05", cache_paths=[c_four])
        assert again["submissions"] == 1

        # ---- ⑤ 损坏副本的无效摘要：格式非法不算证据；有效且不同仍中止（v0.9.39 P3-§6）----
        victim = next(r for r in good if r["seed"] == 1000)
        for key in ("fingerprint", "base_fingerprint", "result_sha256"):
            c_bad = dump(os.path.join(tmp, f"trunc_{key}.jsonl"), [dict(victim, seed=None, **{key: "truncated"})])
            probs = identity.audit_cache([c_h, c_bad], engines=engines)
            assert all(p.get("kind") == "recoverable" for p in probs) and any(p.get("duplicate_of_verified") for p in probs), \
                (key, probs)
            pp = plan(f"trunc_{key}", caches=[c_h, c_bad])
            assert (pp["submissions"], pp["evaluation_reused_jobs"]) == (0, 5), (key, pp)
        for j, conf in enumerate((dict(victim, seed=None, fingerprint="f" * 64),
                                  dict(victim, seed=None, base_fingerprint="a" * 64),
                                  dict(victim, seed=None, result_sha256="a" * 64))):
            c_conf = dump(os.path.join(tmp, f"validdiff{j}.jsonl"), [conf])
            probs = identity.audit_cache([c_h, c_conf], engines=engines)
            assert any(p.get("kind") == "fatal" for p in probs), (j, probs)
            _expect_error(scheduling.plan, scn, cand_a, os.path.join(tmp, f"validdiff{j}"), protocol="s05",
                          cache_paths=[c_h, c_conf], needle="必须中止", what=f"有效但矛盾的摘要 {j}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


