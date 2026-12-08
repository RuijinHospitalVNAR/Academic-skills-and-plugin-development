"""selftest — 核心自检：证明「核心不含场景值」且「新增场景只靠配置即可跑通」。

检查项:
  1. schema 可加载且能校验一份最小合法配置
  2. 非法配置被拒绝（缺必填 / 未知字段 / 越界 / 引用不存在的引擎或体系）
  3. 核心源码与 schema 中不含场景 token（靶点名/项目名/具体阈值数字）
  4. 用一份**合成场景**（虚构靶点与序列）跑通 validate → build-controls → calibrate → label
  5. 占位符解析：未提供时报错，提供后通过
"""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import tempfile
from typing import Any, Dict, List

from . import calibration, engine_inputs, labeling, schema
from .scenario import Scenario, ScenarioError

CORE_DIR = os.path.dirname(os.path.abspath(__file__))

# 场景 token 黑名单：出现在核心代码/文档里即视为耦合泄漏
FORBIDDEN_TOKENS = [
    "MC4R", "MC2R", "GLP1R", "GLP-1R", "TNFR1", "pN162", "8QJ2", "7PIU", "6W25", "7F4D",
    "alpha-MSH", "α-MSH", "SHU9119", "DOM1h", "1206", "1208", "P32245", "VNAR-CD3E", "ALCAM",
    "HER3", "HCG", "A9", "beam_v3", "vnar_beam_final",
]
# 允许出现在核心里的通用词（骨架类型名等），不计入泄漏
ALLOWED_SUBSTRINGS = ["VHH", "VNAR"]


def _core_files() -> List[str]:
    """被检查的核心文件（selftest.py 自身持有黑名单，不参与检查）。"""
    files = [f for f in glob.glob(os.path.join(CORE_DIR, "*.py"))
             if os.path.basename(f) != "selftest.py"]
    files += glob.glob(os.path.join(os.path.dirname(CORE_DIR), "schema", "*.json"))
    return files


def check_no_scenario_tokens() -> List[str]:
    errs: List[str] = []
    for f in _core_files():
        txt = open(f, encoding="utf-8").read()
        for tok in FORBIDDEN_TOKENS:
            if tok in txt:
                errs.append(f"{os.path.basename(f)}: 出现场景 token {tok!r}")
    return errs


def _synthetic_scenario_dict() -> Dict[str, Any]:
    """一份完全虚构的场景（用于证明核心不依赖任何真实项目）。"""
    return {
        "schema_version": 1,
        "id": "selftest-demo",
        "name": "合成自检场景",
        "scaffold": {"type": "VHH", "length_range": [100, 140]},
        "target": {
            "name": "DEMO_TARGET",
            "construct": {"name": "demo_construct", "sequence": "M" + "A" * 119},
            "msa": {"kind": "none"},
            "pocket": {"residues": [10, 20, 30], "numbering": "auth"},
            "epitope": {"core": [10, 20], "extended": [30], "numbering": "auth"},
        },
        "assemblies": {
            "binary": {"chains": [{"id": "A", "role": "binder", "source": "design"},
                                  {"id": "B", "role": "target", "source": "target"}]},
        },
        "engines": {
            "primary": {"name": "DemoEngine", "dialect": "mol", "top_level": "list",
                        "msa_mode": "query_only",
                        "results": {"layout": "mol1"}},
        },
        "protocols": {"seed_root": 1000, "s05": {"seeds": 5}, "s1": {"seeds": 20}},
        "calibration": {
            "controls": [
                {"name": "pos_demo", "role": "positive", "scaffold": "VHH",
                 "same_binding_mode": True, "sequence": "M" + "G" * 110},
                {"name": "neg_demo", "role": "negative", "sequence": "M" + "S" * 105},
            ],
            "background": {"dedup_by": "job", "min_seeds": 3,
                           "strata": [{"name": "demo_pool", "results_glob": "<SELFTEST_TMP>/bg/*/seed_*/predictions/*summary_confidence_sample_0.json"}]},
        },
        "gates": {"s05": {"source": "s00"}, "s1": {"source": "s00"}},
        "geometry": {"enabled": True, "contact_cutoff": 5.0,
                     "criteria": {"min_contacts": 3, "epitope_jaccard_min": 0.1}},
        "docs": {"handoff": "none"},
    }


def _write_synthetic(tmp: str) -> str:
    d = os.path.join(tmp, "selftest-demo")
    os.makedirs(d, exist_ok=True)
    import yaml
    with open(os.path.join(d, "scenario.yaml"), "w", encoding="utf-8") as fh:
        yaml.safe_dump(_synthetic_scenario_dict(), fh, allow_unicode=True, sort_keys=False)
    return d


def _fake_results(tmp: str) -> None:
    """造一批符合 mol1 布局的假结果：对照 + 背景。"""
    def one(job: str, seed: int, iptm: float) -> None:
        d = os.path.join(tmp, "out", "primary_out", "shard_g0", job, f"seed_{seed}", "predictions")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, f"{job}_summary_confidence_sample_0.json"), "w", encoding="utf-8") as fh:
            json.dump({"iptm": iptm, "ptm": iptm, "chain_pair_iptm": [[1.0, iptm], [iptm, 1.0]]}, fh)

    for s in range(1000, 1005):
        one("pos_demo", s, 0.90 + 0.001 * (s - 1000))
        one("neg_demo", s, 0.20 + 0.001 * (s - 1000))
    for i in range(12):
        for s in range(1000, 1003):
            one(f"bg_{i:02d}", s, 0.30 + 0.03 * i + 0.002 * (s - 1000))
    # 背景层 glob 指向 <SELFTEST_TMP>/bg/...，这里建等价目录
    bg = os.path.join(tmp, "bg")
    os.makedirs(bg, exist_ok=True)
    src = os.path.join(tmp, "out", "primary_out", "shard_g0")
    for job in os.listdir(src):
        if job.startswith("bg_"):
            shutil.copytree(os.path.join(src, job), os.path.join(bg, job), dirs_exist_ok=True)


def _test_scheduling() -> None:
    """去重、缓存和补种子的端到端契约；不调用任何真实引擎。"""
    import csv
    import yaml
    from . import identity, scheduling
    tmp = tempfile.mkdtemp(prefix="pdd_schedule_")
    try:
        data = _synthetic_scenario_dict()
        data["scheduling"] = {"protocols": {"s05": {
            "initial_seeds": 1, "near_gate": "s05_discard", "near_margin": 0.05,
            "near_gate_seeds": 3, "promotion_gate": "s05_review", "promotion_seeds": 3}}}
        scene = os.path.join(tmp, "selftest-demo")
        os.makedirs(scene)
        with open(os.path.join(scene, "scenario.yaml"), "w", encoding="utf-8") as fh:
            yaml.safe_dump(data, fh, allow_unicode=True)
        scn = Scenario.load(scene, overrides={"SELFTEST_TMP": tmp})
        candidates = os.path.join(tmp, "candidates.csv")
        with open(candidates, "w", encoding="utf-8") as fh:
            fh.write("id,sequence\nnear,M" + "A" * 109 + "\nfar,M" + "C" * 109 +
                     "\nhigh,M" + "D" * 109 + "\nnear_alias,M" + "A" * 109 + "\n")
        first = scheduling.plan(scn, candidates, os.path.join(tmp, "first"), protocol="s05")
        assert first["submissions"] == 3 and first["duplicate_sequences"] == 1, first
        request_path = os.path.join(tmp, "first", "requests.jsonl")
        with open(request_path, encoding="utf-8") as fh:
            requests = [json.loads(line) for line in fh if line.strip()]
        for req in requests:
            name, seed = req["job_name"], req["seed"]
            pred = os.path.join(tmp, "results", name, f"seed_{seed}", "predictions")
            os.makedirs(pred, exist_ok=True)
            score = {"near": 0.52, "far": 0.1, "high": 0.9}[req["id"]]
            with open(os.path.join(pred, f"{name}_summary_confidence_sample_0.json"), "w") as fh:
                json.dump({"iptm": score}, fh)
        cached = identity.register(scn, os.path.join(tmp, "cache"), engine_key="primary", protocol="s05",
                                   results_glob=os.path.join(tmp, "results", "**", "*summary_confidence_sample_0.json"),
                                   requests=[request_path])
        assert cached["registered"] == 3 and not cached["missing"], cached
        thresholds = {"scenario": scn.data["id"], "thresholds": {
            "s05_discard": {"value": 0.5}, "s05_review": {"value": 0.8}}}
        args = dict(protocol="s05", cache_paths=[cached["cache"]], thresholds=thresholds)
        second = scheduling.plan(scn, candidates, os.path.join(tmp, "second"), **args)
        assert second["submissions"] == 4 and second["cached_results"] == 3, second
        with open(second["decisions"], encoding="utf-8") as fh:
            decisions = {r["id"]: r for r in csv.DictReader(fh)}
        assert decisions["near"]["decision"] == "near_gate_topup" and decisions["near"]["n_submit"] == "2"
        assert decisions["high"]["decision"] == "promotion_topup" and decisions["high"]["n_submit"] == "2"
        assert decisions["far"]["decision"] == "reuse_complete" and decisions["far"]["n_submit"] == "0"
        assert decisions["near_alias"]["decision"] == "duplicate_sequence"
        third = scheduling.plan(scn, candidates, os.path.join(tmp, "third"), **args)
        assert third["submissions"] == second["submissions"]
        # CLI 的无阈值分支必须与直接调用一致，且只生成计划、不运行引擎。
        import contextlib
        import io
        from . import cli
        with contextlib.redirect_stdout(io.StringIO()):
            rc = cli.main(["schedule", "--scenario", scene, "--set", "SELFTEST_TMP=" + tmp,
                           "--protocol", "s05", "--candidates", candidates, "--cache", cached["cache"],
                           "--out", os.path.join(tmp, "cli_plan")])
        assert rc == 0
        with open(os.path.join(tmp, "cli_plan", "plan.json"), encoding="utf-8") as fh:
            assert json.load(fh)["submissions"] == 0
        inputs = [next(identity.iter_input_jobs(r["input"])) for r in requests]
        assert len({j["sequences"][0]["proteinChain"]["unpairedMsaPath"] for j in inputs}) == 3, \
            "不同序列不得覆盖同一份 query-only MSA"
        # 历史同 seed 重复读数保留合并，但不触发新提交。
        for req in requests:
            name, seed = req["job_name"], req["seed"]
            pred = os.path.join(tmp, "results_again", name, f"seed_{seed}", "predictions")
            os.makedirs(pred, exist_ok=True)
            with open(os.path.join(pred, f"{name}_summary_confidence_sample_0.json"), "w") as fh:
                json.dump({"iptm": {"near": 0.53, "far": 0.11, "high": 0.91}[req["id"]]}, fh)
        cached2 = identity.register(scn, os.path.join(tmp, "cache2"), engine_key="primary", protocol="s05",
                                    results_glob=os.path.join(tmp, "results_again", "**", "*summary_confidence_sample_0.json"),
                                    requests=[request_path])
        fourth = scheduling.plan(scn, candidates, os.path.join(tmp, "fourth"), protocol="s05",
                                 cache_paths=[cached["cache"], cached2["cache"]], thresholds=thresholds)
        assert fourth["submissions"] == 4 and fourth["cached_results"] == 6, fourth
        job = next(identity.iter_input_jobs(requests[0]["input"]))
        fp1 = identity.fingerprints(scn, job, "primary", "s05", requests[0]["seed"])
        scn.data["engines"]["primary"]["version"] = 2
        fp2 = identity.fingerprints(scn, job, "primary", "s05", requests[0]["seed"])
        assert fp1 != fp2
        msa_path = job["sequences"][0]["proteinChain"]["unpairedMsaPath"]
        with open(msa_path, encoding="utf-8") as fh:
            original_msa = fh.read()
        with open(msa_path, "a", encoding="utf-8") as fh:
            fh.write(">changed\n" + job["sequences"][0]["proteinChain"]["sequence"] + "\n")
        assert identity.fingerprints(scn, job, "primary", "s05", requests[0]["seed"]) != fp2
        with open(msa_path, "w", encoding="utf-8") as fh:
            fh.write(original_msa)
        with open(cached["cache"], encoding="utf-8") as fh:
            cache_rows = [json.loads(line) for line in fh if line.strip()]
        # 门值必须与协议/引擎同口径，跨口径直接拒绝。
        for bad in ({"scenario": scn.data["id"], "engine_key": "nope", "thresholds": {}},
                    {"scenario": scn.data["id"], "protocol": {"name": "s1"}, "thresholds": {}}):
            try:
                scheduling.plan(scn, candidates, os.path.join(tmp, "bad_thr"), protocol="s05",
                                cache_paths=[cached["cache"]], thresholds=bad)
            except ValueError:
                pass
            else:
                raise AssertionError(f"阈值表口径不符必须拒绝: {bad}")
        # 候选 ID 规范化后碰撞必须拒绝，避免静默覆盖 job 输入。
        collide = os.path.join(tmp, "collide.fasta")
        with open(collide, "w", encoding="utf-8") as fh:
            fh.write(">A/B\n" + "ACDEFGHIK" * 12 + "\n>A_B\n" + "ACDEFGHIK" * 12 + "L\n")
        try:
            scheduling.plan(scn, collide, os.path.join(tmp, "collide_plan"), protocol="s05")
        except ValueError:
            pass
        else:
            raise AssertionError("候选 ID 规范化后碰撞必须拒绝")
        # 计划后改动输入（序列变化）必须拒绝把旧结果登记给新输入。
        planned_input = requests[0]["input"]
        with open(planned_input, encoding="utf-8") as fh:
            backup = fh.read()
        payload = json.loads(backup)
        payload[0]["sequences"][0]["proteinChain"]["sequence"] += "GG"
        with open(planned_input, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
        try:
            identity.register(scn, os.path.join(tmp, "cache_drift"), engine_key="primary", protocol="s05",
                              results_glob=os.path.join(tmp, "results", "**", "*summary_confidence_sample_0.json"),
                              requests=[request_path])
        except ValueError:
            pass
        else:
            raise AssertionError("输入在计划后改变时必须拒绝登记旧结果")
        finally:
            with open(planned_input, "w", encoding="utf-8") as fh:
                fh.write(backup)
        # 缓存里的 iptm 必须是数值，null/字符串一律拒绝。
        bad_cache = os.path.join(tmp, "bad_cache.jsonl")
        with open(bad_cache, "w", encoding="utf-8") as fh:
            row = dict(cache_rows[0])
            row["iptm"] = None
            fh.write(json.dumps(row) + "\n")
        try:
            identity.load_cache([bad_cache])
        except ValueError:
            pass
        else:
            raise AssertionError("iptm 非数值的缓存必须拒绝")
        changed = next(r["result_path"] for r in cache_rows if r["job_name"].startswith("far--"))
        with open(changed, "w", encoding="utf-8") as fh:
            json.dump({"iptm": -999.0}, fh)
        try:
            identity.load_cache([cached["cache"]])
        except ValueError:
            pass
        else:
            raise AssertionError("结果文件改变后必须拒绝缓存")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run(verbose: bool = True) -> int:
    fails: List[str] = []

    def say(msg: str) -> None:
        if verbose:
            print(msg)

    # 1) schema 校验最小合法配置
    errs = schema.validate_scenario_dict(_synthetic_scenario_dict())
    if errs:
        fails += [f"合法配置被拒: {e}" for e in errs]
    say(f"[1] schema 校验合成配置: {'通过' if not errs else '失败'}")

    # 2) 非法配置必须被拒（schema 层 + 语义层，走 Scenario.load 全链）
    bad_cases = {
        "缺必填字段": lambda d: d.pop("target"),
        "未知字段": lambda d: d.update({"bogus": 1}),
        "数值越界": lambda d: d["protocols"]["s05"].update({"seeds": 0}),
        "引用不存在的引擎": lambda d: d["protocols"]["s05"].update({"engine": "nope"}),
        "引用不存在的体系": lambda d: d["protocols"]["s05"].update({"assembly": "nope"}),
        "id 与目录名不符": lambda d: d.update({"id": "other-id"}),
        "design 链角色错误": lambda d: d["assemblies"]["binary"]["chains"][1].update({"source": "design"}),
        "精修位置与定稿冲突": lambda d: d.update({"refinement": {"enabled": True, "position": "end"}}),
        "调度初始种子超范围": lambda d: d.update({"scheduling": {"protocols": {"s05": {"initial_seeds": 6}}}}),
        "随机种子协议缺少显式调度种子": lambda d: (d["protocols"]["s05"].update({"seeds_mode": "any"}),
                                                  d.update({"scheduling": {"protocols": {"s05": {"initial_seeds": 1}}}})),
        "晋级门缺少目标种子数": lambda d: d.update({"scheduling": {"protocols": {"s05": {"promotion_gate": "s05_review"}}}}),
    }
    import yaml
    bad_root = tempfile.mkdtemp(prefix="pdd_bad_")
    rejected = 0
    for name, mutate in bad_cases.items():
        d = json.loads(json.dumps(_synthetic_scenario_dict()))
        mutate(d)
        sub = os.path.join(bad_root, "selftest-demo")
        os.makedirs(sub, exist_ok=True)
        with open(os.path.join(sub, "scenario.yaml"), "w", encoding="utf-8") as fh:
            yaml.safe_dump(d, fh, allow_unicode=True, sort_keys=False)
        try:
            Scenario.load(sub, overrides={"SELFTEST_TMP": bad_root})
        except ScenarioError:
            rejected += 1
        except Exception as e:  # noqa: BLE001
            fails.append(f"非法配置 {name} 抛出了非 ScenarioError: {type(e).__name__}: {e}")
        else:
            fails.append(f"非法配置未被拒绝: {name}")
    shutil.rmtree(bad_root, ignore_errors=True)
    say(f"[2] 非法配置拒绝: {rejected}/{len(bad_cases)} 被正确拒绝")

    # 3) 核心无场景 token
    tok_errs = check_no_scenario_tokens()
    fails += tok_errs
    say(f"[3] 核心无场景 token: {'通过' if not tok_errs else '失败'}")

    # 4) 端到端：合成场景跑通
    tmp = tempfile.mkdtemp(prefix="pdd_selftest_")
    try:
        d = _write_synthetic(tmp)
        _fake_results(tmp)
        scn = Scenario.load(d, overrides={"SELFTEST_TMP": tmp})
        if getattr(scn, "_errors", []):
            fails += [f"合成场景语义校验: {e}" for e in scn._errors]  # type: ignore[attr-defined]
        man = engine_inputs.build_controls(scn, os.path.join(tmp, "out"), engine_key="primary",
                                           assembly_name="binary", protocol="s05")
        werrs = engine_inputs.verify_written(scn, os.path.join(tmp, "out"), "primary")
        if werrs:
            fails += [f"对照落盘校验: {e}" for e in werrs]
        thr = calibration.derive(scn, os.path.join(tmp, "out"), engine_key="primary", protocol="s05")
        t = thr["thresholds"]
        if not (t["s05_discard"]["value"] < t["s05_review"]["value"]):
            fails.append("阈值顺序异常: 弃置线应低于复核线")
        if not thr["checks"].get("separation", {}).get("pass"):
            fails.append("合成数据的分离度校验应通过")
        if not t["s1_axis2_highconf"]["same_type_control"]:
            fails.append("同型判定应为 True（合成阳性与设计同骨架同模式）")
        if t["s1_axis2_highconf"]["value"] != max(t["s1_axis2_highconf"]["inputs"]["bg_band_mid"],
                                                 t["s1_axis2_highconf"]["inputs"]["positive_plus_offset"]):
            fails.append("同型时轴二门应取 max(背景项, 阳性项)")
        rows = labeling.label(scn, thr, [os.path.join(tmp, "bg", "*", "seed_*", "predictions",
                                                     "*summary_confidence_sample_0.json")],
                              engine_key="primary")
        if not rows:
            fails.append("label 未产出任何行")
        say(f"[4] 端到端（合成场景）: 对照 {len(man['jobs'])} 个、背景 n={thr['background']['n']}、"
            f"弃置 {t['s05_discard']['value']} / 复核 {t['s05_review']['value']} / "
            f"轴二 {t['s1_axis2_highconf']['value']}、打标 {len(rows)} 条")
    except Exception as e:  # noqa: BLE001
        fails.append(f"端到端异常: {type(e).__name__}: {e}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # 5) 占位符
    tmp2 = tempfile.mkdtemp(prefix="pdd_ph_")
    try:
        d = _write_synthetic(tmp2)
        try:
            Scenario.load(d)
            fails.append("未提供占位符时应报错")
        except Exception as e:  # noqa: BLE001
            if "SELFTEST_TMP" not in str(e):
                fails.append(f"占位符报错信息未指明缺失项: {e}")
        say("[5] 占位符解析: 通过")
    finally:
        shutil.rmtree(tmp2, ignore_errors=True)

    # 6) 提交前去重、缓存复用与按需补种子
    try:
        _test_scheduling()
        say("[6] 提交前去重 / 缓存复用 / 近门与晋级补种子: 通过")
    except Exception as e:  # noqa: BLE001
        fails.append(f"调度自检异常: {type(e).__name__}: {e}")

    if fails:
        print("自检失败:")
        for f in fails:
            print("  -", f)
        return 1
    print("自检全部通过")
    return 0
