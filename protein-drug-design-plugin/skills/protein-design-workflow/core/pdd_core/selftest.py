"""selftest — 核心自检：证明「核心不含场景值」且「新增场景只靠配置即可跑通」。

检查项:
  1. schema 可加载且能校验一份最小合法配置
  2. 非法配置被拒绝（缺必填 / 未知字段 / 越界 / 引用不存在的引擎或体系 / 协议 samples>1 /
     ipSAE 线引用未声明的引擎或体系、弃置线不小于复核线 / 调度近门引用 ipSAE 线）
  3. 核心源码与 schema 中不含场景 token（靶点名/项目名/具体阈值数字）
  4. 用一份**合成场景**（虚构靶点与序列）跑通 validate → build-controls → calibrate → apply-gates → label
  5. 占位符解析：未提供时报错，提供后通过
  6. 提交前去重、缓存复用、按需补种子、缓存归属、阈值元数据、候选×输入版本打标、预期 seed 集合、
     重复 seed 与调度同口径、空清单语义、结果归属（放错目录不认领）、重叠 glob 去重、PENDING 无 S1 信号
  6b. 双引擎共用一份计划时分别登记缓存
  6c. 评估清单 evaluation.jsonl：已复用的历史作业 + 新提交作业 → label/geometry 不漏算复用的 seed
  6d. 同名多 seed 历史作业（清单按 引擎/协议/作业名/seed 四元组索引）可评估；历史复用只认清单登记过的
      文件路径（未登记的同名同 seed 文件计入 n_unregistered 并忽略，已登记文件缺失 → PENDING/缺结果）；
      CIF 按完整样本编号整数匹配（sample 1 不会拿 sample 10 的结构）
  7. AF3 v1 MSA 内联 / v2 路径封装、落盘校验、按内容计算的指纹、按协议选择的对照 seeds
  8. 几何判定：缺必需读数 / 样本解析失败 → INCOMPLETE；补跑未齐 → PENDING；按候选×输入指纹分组；
     已排期无 summary 的作业合成记录不消失；按协议过滤清单；放错目录不认领；
     多样本结构按完整样本编号匹配（缺本样本 CIF → INCOMPLETE，不拿别的样本顶替）
  9. 接口置信度 ipSAE：官方 ipsae.py 进程内封装与官方 CLI 对拍、与独立闭式解对拍；
     label 第二轴（任一轴越线即降级、缺 PAE → INCOMPLETE、部分 seed 缺读数按其余 seed 判并注明、
     阈值表线优先于场景 gates、只报告不改标签）；geometry 判据（min_ipsae、variant 口径、只报告不判门）；
     门线按「引擎 × 体系」解析，不跨引擎、不跨体系；调度只看 ipTM 轴；
     PAE 政策（登记核验：缺失/损坏 JSON/非方阵/内部非法值拒绝，token_pair_pae 同样接受）；PAE 覆盖下限（null = 0.6）；
     旧格式缓存（只登记 summary）不参与 ipSAE 打标、重新登记后恢复；相对路径复用原料不误报；
     同名同 seed 多批复跑登记全保留（读数按 seed 取中位，标签不随清单顺序翻转）；
     跨协议清单合并按登记行认领（各归各组不串）；旧缓存缺 PAE 时 schedule 提示需补跑的 seed；
     新旧缓存混用时 ipSAE 跳过逐文件判定（有效复跑不受旧批次连坐，顺序无关）；
     其他协议的已登记结果不顶替本轮未返回的新作业；双引擎共用目录时单引擎评估不串读
     （label 与 geometry 共用 claim_scan_record 归属逻辑）；
     合并多协议时 geometry 缺失 seed 按「引擎×协议×作业×seed」四元组记（s1 缺 seed 不被 s05 盖掉 → PENDING）；
     其他协议的 summary/PAE 损坏不中断本次协议的评估（哈希核验限定选中的引擎与协议）；
     CLI 端到端（subprocess 驱动 label/geometry）：跨协议清单的复用统计只计本协议、退出码与输出文件正确；
     seed 子集运行：核验 / 纳入 / 统计限定所选 seed（子集外文件损坏不中断子集评估，统计只计实际纳入）；
     缺 seed 字段的旧式清单在 seed 子集口径下跳过并提示重新登记（未经核验的 summary 不被认领）；
     子集评估 2/2 不再误报 2/5 PENDING（区分「未选择」与「未返回」），S1 晋级信号保留完整批次要求；
     新旧清单混用：同路径重复登记优先保留带 seed 行（顺序无关）、旧记录计入候选完整性
     （有无法确认的计划记录 → S1 晋级列留空）、全旧清单 + --seeds 子集外文件不核验；
     旧记录未确认从清单统计（文件缺失 / 不在 --results 范围同样 S1 留空）；
     同路径重复旧登记不生成缺失记录（geometry 不误报缺份）；同路径异哈希 = 登记冲突（两序报错）
"""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import tempfile
from typing import Any, Dict, List, Optional

from . import calibration, engine_inputs, geometry, labeling, schema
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


def _write_scene(tmp: str, data: Dict[str, Any], name: str = "selftest-demo") -> str:
    import yaml
    d = os.path.join(tmp, name)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "scenario.yaml"), "w", encoding="utf-8") as fh:
        yaml.safe_dump(data, fh, allow_unicode=True, sort_keys=False)
    return d


def _fake_result(tmp: str, job: str, seed: int, iptm: float, root: str = "out") -> str:
    d = os.path.join(tmp, root, "primary_out", "shard_g0", job, f"seed_{seed}", "predictions")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, f"{job}_summary_confidence_sample_0.json")
    with open(p, "w", encoding="utf-8") as fh:
        json.dump({"iptm": iptm, "ptm": iptm, "chain_pair_iptm": [[1.0, iptm], [iptm, 1.0]]}, fh)
    return p


def _fake_results(tmp: str) -> None:
    """造一批符合 mol1 布局的假结果：对照 + 背景。"""
    for s in range(1000, 1005):
        _fake_result(tmp, "pos_demo", s, 0.90 + 0.001 * (s - 1000))
        _fake_result(tmp, "neg_demo", s, 0.20 + 0.001 * (s - 1000))
    for i in range(12):
        for s in range(1000, 1003):
            _fake_result(tmp, f"bg_{i:02d}", s, 0.30 + 0.03 * i + 0.002 * (s - 1000))
    # 背景层 glob 指向 <SELFTEST_TMP>/bg/...，这里建等价目录
    bg = os.path.join(tmp, "bg")
    os.makedirs(bg, exist_ok=True)
    src = os.path.join(tmp, "out", "primary_out", "shard_g0")
    for job in os.listdir(src):
        if job.startswith("bg_"):
            shutil.copytree(os.path.join(src, job), os.path.join(bg, job), dirs_exist_ok=True)


def _expect_error(fn, *args, needle: str = "", what: str = "", **kw) -> None:
    try:
        fn(*args, **kw)
    except (ValueError, ScenarioError) as e:
        if needle and needle not in str(e):
            raise AssertionError(f"{what}: 报错信息应含 {needle!r}，实际: {e}")
        return
    raise AssertionError(f"{what}: 应拒绝")


# ============================================================
# 6) 调度 / 缓存归属 / 阈值元数据 / 候选级打标
# ============================================================
def _test_scheduling() -> None:
    import csv
    from . import identity, scheduling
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
        from . import cli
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
        from . import cli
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
    from . import identity, scheduling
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
    from . import identity, scheduling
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
        from . import cli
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
    from . import identity, results as R, scheduling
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
        from . import scheduling as _SCH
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
def _af3_scenario(tmp: str) -> Dict[str, Any]:
    data = _synthetic_scenario_dict()
    target_seq = data["target"]["construct"]["sequence"]
    msa_path = os.path.join(tmp, "target.a3m")
    with open(msa_path, "w", encoding="utf-8") as fh:
        fh.write(f">query\n{target_seq}\n>homolog_1\n{target_seq[:-1]}-\n")
    data["target"]["msa"] = {"path": msa_path, "n_seqs": 2, "kind": "unpaired"}
    data["engines"]["orthogonal"] = {"name": "DemoAF3", "dialect": "alphafold3", "top_level": "dict",
                                     "version": 1, "msa_mode": "unpaired", "results": {"layout": "af3"}}
    data["protocols"].setdefault("extra", {})["s05_af3"] = {"engine": "orthogonal", "seeds": 3}
    data["calibration"]["controls"][0]["seed_list"] = [77001]
    data["calibration"]["controls"][0]["seed_list_protocols"] = ["s05"]
    data["calibration"]["controls"][0]["n_seeds"] = 1  # 已按协议绑定 → 未绑定的 s05_af3 不按 n_seeds 截断
    return data


def _test_af3_msa() -> None:
    import hashlib
    from . import identity
    tmp = tempfile.mkdtemp(prefix="pdd_af3_")
    try:
        scene = _write_scene(tmp, _af3_scenario(tmp))
        scn = Scenario.load(scene, overrides={"SELFTEST_TMP": tmp})
        target_msa_text = open(scn.target_msa(), encoding="utf-8").read()
        binder_seq = "M" + "G" * 110
        # dry-run：query-only a3m 尚未落盘，内联正文仍可预览，且不落盘
        dry_job = engine_inputs.build_job(scn, name="pos_demo", engine_key="orthogonal", assembly_name="binary",
                                          seeds=[1000], design_sequence=binder_seq,
                                          msa_dir=os.path.join(tmp, "dry", "msa"), dry_run=True)
        assert not os.path.isdir(os.path.join(tmp, "dry")), "dry-run 不得落盘 MSA"
        assert dry_job["sequences"][0]["protein"]["unpairedMsa"] == f">query\n{binder_seq}\n"
        dry_man = engine_inputs.build_controls(scn, os.path.join(tmp, "dry_panel"), engine_key="orthogonal",
                                               protocol="s05_af3", dry_run=True)
        assert len(dry_man["jobs"]) == 2 and not os.path.isdir(os.path.join(tmp, "dry_panel"))
        # 正式生成：AF3 v1 → unpairedMsa 为 A3M 正文；每对照按协议选择 seeds
        man = engine_inputs.build_controls(scn, os.path.join(tmp, "panel"), engine_key="orthogonal", protocol="s05_af3")
        pos = next(j for j in man["jobs"] if j["name"] == "pos_demo")
        assert pos["seeds"] == [1000, 1001, 1002] and pos["seed_source"] == "protocol", pos  # seed_list 只绑定 s05
        d = json.load(open(pos["path"], encoding="utf-8"))
        assert isinstance(d, dict) and d["dialect"] == "alphafold3" and d["modelSeeds"] == [1000, 1001, 1002]
        binder, target = d["sequences"][0]["protein"], d["sequences"][1]["protein"]
        assert "unpairedMsaPath" not in binder and "unpairedMsaPath" not in target
        assert target["unpairedMsa"] == target_msa_text, "靶点 MSA 应内联为正文"
        assert binder["unpairedMsa"] == f">query\n{binder_seq}\n"
        assert binder["pairedMsa"] == "" and target["pairedMsa"] == "" and binder["templates"] == []
        assert engine_inputs.verify_written(scn, os.path.join(tmp, "panel"), "orthogonal") == []
        neg = next(j for j in man["jobs"] if j["name"] == "neg_demo")
        assert neg["seed_source"] == "protocol" and neg["seeds"] == pos["seeds"]
        # 对照 seed_list 绑定的协议（s05）仍用对照自己的 seeds
        man_mol = engine_inputs.build_controls(scn, os.path.join(tmp, "panel_mol"), engine_key="primary", protocol="s05")
        pos_mol = next(j for j in man_mol["jobs"] if j["name"] == "pos_demo")
        assert pos_mol["seeds"] == [77001] and pos_mol["seed_source"] == "seed_list", pos_mol
        # Mol-1 / OD 的 JSON 与修复前逐字段一致（proteinChain + unpairedMsaPath，顶层 list）
        mol = json.load(open(pos_mol["path"], encoding="utf-8"))
        chain = mol[0]["sequences"][0]["proteinChain"]
        assert isinstance(mol, list) and mol[0]["dialect"] == "mol"
        assert chain == {"id": ["A"], "count": 1, "sequence": binder_seq, "unpairedMsaPath": chain["unpairedMsaPath"]}
        assert os.path.isfile(chain["unpairedMsaPath"])
        # 落盘校验按字段类型分支：内联正文 query 不一致 / 同链双封装 / 路径不存在 都要报
        bad_dir = os.path.join(tmp, "bad")
        sub = os.path.join(bad_dir, "orthogonal_input")
        os.makedirs(sub)
        raw = json.loads(json.dumps(d))
        raw["sequences"][0]["protein"]["unpairedMsa"] = ">query\n" + "A" * 110 + "\n"
        json.dump(raw, open(os.path.join(sub, "pos_demo.json"), "w"))
        json.dump(d, open(os.path.join(sub, "neg_demo.json"), "w"))
        errs = engine_inputs.verify_written(scn, bad_dir, "orthogonal")
        assert any("unpairedMsa 的 query 与链序列不一致" in e for e in errs), errs
        raw["sequences"][0]["protein"]["unpairedMsaPath"] = scn.target_msa()
        json.dump(raw, open(os.path.join(sub, "pos_demo.json"), "w"))
        errs = engine_inputs.verify_written(scn, bad_dir, "orthogonal")
        assert any("同时给出" in e for e in errs), errs
        raw["sequences"][0]["protein"].pop("unpairedMsa")
        raw["sequences"][0]["protein"]["unpairedMsaPath"] = os.path.join(tmp, "missing.a3m")
        json.dump(raw, open(os.path.join(sub, "pos_demo.json"), "w"))
        errs = engine_inputs.verify_written(scn, bad_dir, "orthogonal")
        assert any("路径不存在" in e for e in errs), errs
        # 指纹：内联（v1）与路径（v2）封装同一份正文 → 同一身份；改 MSA 正文 → 身份改变
        job_v1 = engine_inputs.build_job(scn, name="pos_demo", engine_key="orthogonal", assembly_name="binary",
                                         seeds=[1000], design_sequence=binder_seq, msa_dir=os.path.join(tmp, "panel", "msa"))
        af3_v2 = dict(scn.engine("orthogonal"), version=2, msa_delivery="path")
        scn.data["engines"]["orthogonal"]["msa_delivery"] = "path"
        job_v2 = engine_inputs.build_job(scn, name="pos_demo_renamed", engine_key="orthogonal", assembly_name="binary",
                                         seeds=[1001], design_sequence=binder_seq, msa_dir=os.path.join(tmp, "panel", "msa"))
        scn.data["engines"]["orthogonal"].pop("msa_delivery")
        v2b, v2t = job_v2["sequences"][0]["protein"], job_v2["sequences"][1]["protein"]
        # v2 路径模式：绝对路径（AF3 从 JSON 目录解析相对路径会找不到）+ pairedMsa: "" 显式禁用（不写 pairedMsaPath: ""）
        assert os.path.isabs(v2b["unpairedMsaPath"]) and os.path.isabs(v2t["unpairedMsaPath"]), (v2b, v2t)
        assert v2b["pairedMsa"] == "" and v2t["pairedMsa"] == ""
        assert "pairedMsaPath" not in v2b and "unpairedMsa" not in v2b
        # v2 路径模式整份对照输入落盘后可通过校验（路径字段查文件 + query 一致）
        scn.data["engines"]["orthogonal"]["msa_delivery"] = "path"
        engine_inputs.build_controls(scn, os.path.join(tmp, "panel_v2"), engine_key="orthogonal", protocol="s05_af3")
        assert engine_inputs.verify_written(scn, os.path.join(tmp, "panel_v2"), "orthogonal") == []
        scn.data["engines"]["orthogonal"].pop("msa_delivery")
        p1 = identity.normalized_payload(job_v1, scn.engine("orthogonal"))
        p2 = identity.normalized_payload(job_v2, af3_v2)
        assert p1["sequences"] == p2["sequences"], (p1["sequences"], p2["sequences"])
        want = {"unpaired": hashlib.sha256(target_msa_text.encode()).hexdigest(), "paired": ""}
        assert p1["sequences"][1]["protein"]["msa"] == want, p1["sequences"][1]["protein"]["msa"]
        # 显式空串（无外部 MSA）与字段缺省（引擎自动生成）是不同身份
        no_msa = json.loads(json.dumps(job_v1))
        no_msa["sequences"][1]["protein"]["unpairedMsa"] = ""
        auto = json.loads(json.dumps(job_v1))
        auto["sequences"][1]["protein"].pop("unpairedMsa")
        pn = identity.normalized_payload(no_msa, scn.engine("orthogonal"))["sequences"][1]["protein"]
        pa = identity.normalized_payload(auto, scn.engine("orthogonal"))["sequences"][1]["protein"]
        assert pn["msa"] == {"unpaired": "", "paired": ""} and pa["msa"] == {"paired": ""}, (pn, pa)
        # 内联正文被当作路径打开的旧缺陷不得复现：内联值不再触发 FileNotFoundError
        try:
            identity.normalized_payload(job_v1, scn.engine("orthogonal"))
        except FileNotFoundError as e:
            raise AssertionError(f"内联 MSA 不应被当作路径: {e}")
        # 修改 MSA 正文改变指纹：路径形式改文件、内联形式改正文，两种封装口径一致
        with open(scn.target_msa(), "a", encoding="utf-8") as fh:
            fh.write(">extra\n" + target_msa_text.split("\n")[1][:-2] + "--\n")
        p3 = identity.normalized_payload(job_v2, af3_v2)
        assert p3["sequences"][1]["protein"]["msa"] != p1["sequences"][1]["protein"]["msa"]
        with open(scn.target_msa(), "w", encoding="utf-8") as fh:
            fh.write(target_msa_text)
        inline_changed = json.loads(json.dumps(job_v1))
        inline_changed["sequences"][1]["protein"]["unpairedMsa"] += ">extra\n" + binder_seq + "\n"
        p4 = identity.normalized_payload(inline_changed, scn.engine("orthogonal"))
        assert p4["sequences"][1]["protein"]["msa"] != p1["sequences"][1]["protein"]["msa"]
        # calibration：对照的自定义 seed 不被协议 seeds 预过滤丢掉；缺对照 → 临时表 → 不得触发补种子
        _fake_result(tmp, "pos_demo", 99001, 0.95)
        _fake_result(tmp, "neg_demo", 99002, 0.2)
        scn2 = Scenario.load(scene, overrides={"SELFTEST_TMP": tmp})
        scn2.data["calibration"]["controls"][0]["seed_list"] = [99001]
        scn2.data["calibration"]["controls"][1]["seed_list"] = [99002]
        for c in scn2.data["calibration"]["controls"]:
            c.pop("seed_list_protocols", None)
        _fake_results(tmp)  # 背景层需要 <tmp>/bg
        thr = calibration.derive(scn2, os.path.join(tmp, "out"), engine_key="primary", protocol="s05")
        assert thr["controls"]["pos_demo"]["seed_iptm"] == {99001: 0.95}, thr["controls"]["pos_demo"]
        assert thr["controls"]["neg_demo"]["seed_iptm"] == {99002: 0.2}
        assert thr["controls"]["pos_demo"]["seed_source"] == "seed_list" and thr["status"] == "provisional"
        assert "对照 seed 数不足" in " ".join(thr["provisional_causes"]), thr["provisional_causes"]
        scn2.data["gates"]["s05"] = {"discard": thr["thresholds"]["s05_discard"]["value"],
                                     "review": thr["thresholds"]["s05_review"]["value"], "source": "manual"}
        scn2.data["scheduling"] = {"protocols": {"s05": {"initial_seeds": 1, "promotion_gate": "s05_review",
                                                          "promotion_seeds": 3}}}
        cand = os.path.join(tmp, "cand.csv")
        open(cand, "w", encoding="utf-8").write("id,sequence\nx,M" + "A" * 109 + "\n")
        from . import scheduling
        _expect_error(scheduling.plan, scn2, cand, os.path.join(tmp, "plan_prov"), protocol="s05", thresholds=thr,
                      needle="provisional", what="缺对照的临时表触发补种子")
        # 场景正式门虽已声明，但显式传入的临时表仍被拒绝（显式表优先且必须 ready）
        _expect_error(scheduling.plan, scn2, cand, os.path.join(tmp, "plan_prov2"), protocol="s05", thresholds=thr,
                      needle="provisional", what="显式临时表")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ============================================================
# 8) 几何三态判定
# ============================================================
def _test_geometry_states() -> None:
    from . import results as R
    scn = Scenario(path="x", dir="x", data={
        "geometry": {"criteria": {"min_contacts": 3, "min_buried_sasa": 100.0, "max_binder_rmsd_vs_ref": 4.0},
                     "reference": {"applies_to": ["control"]}},
        "gates": {"s3": {"pair_gate": 0.5}}, "scaffold": {}})
    crit = scn.get("geometry", "criteria")
    ok_row = {"n_contacts_binder": 10, "buried_sasa": 200.0, "pair_binder_target": 0.9, "role": "candidate"}
    v = geometry._verdict(scn, ok_row, crit, role="candidate")
    assert v["geometry_status"] == "PASS" and v["geometry_pass"] == 1, v  # 参照类判据对 candidate 不适用
    missing = geometry._verdict(scn, {"n_contacts_binder": 10, "pair_binder_target": 0.9}, crit, role="candidate")
    assert missing["geometry_status"] == "INCOMPLETE" and missing["geometry_pass"] == 0, missing
    assert "min_buried_sasa" in missing["geometry_missing"], missing
    ref_missing = geometry._verdict(scn, ok_row, crit, role="control")
    assert ref_missing["geometry_status"] == "INCOMPLETE" and "max_binder_rmsd_vs_ref" in ref_missing["geometry_missing"], ref_missing
    fail = geometry._verdict(scn, {"n_contacts_binder": 1, "buried_sasa": 200.0, "pair_binder_target": 0.9}, crit, role="candidate")
    assert fail["geometry_status"] == "FAIL" and fail["geometry_pass"] == 0 and "min_contacts" in fail["geometry_fails"], fail
    nan = geometry._verdict(scn, {"n_contacts_binder": 10, "buried_sasa": float("nan"), "pair_binder_target": 0.9}, crit, role="candidate")
    assert nan["geometry_status"] == "INCOMPLETE", nan
    no_pair = geometry._verdict(scn, {"n_contacts_binder": 10, "buried_sasa": 200.0}, crit, role="candidate")
    assert no_pair["geometry_status"] == "INCOMPLETE" and "pair_gate" in no_pair["geometry_missing"], no_pair
    # 显式关闭的判据缺读数 → 不参与判定
    scn.data["geometry"]["criteria"] = {"min_contacts": None, "min_buried_sasa": None, "max_binder_rmsd_vs_ref": None}
    scn.data["gates"]["s3"]["pair_gate"] = None
    off = geometry._verdict(scn, {"n_contacts_binder": 10}, scn.get("geometry", "criteria"), role="control")
    assert off["geometry_status"] == "PASS", off
    # 候选级聚合：按「候选 × 输入指纹」归并首轮+补跑作业；3 PASS + 2 INCOMPLETE → INCOMPLETE；3 PASS + 2 FAIL → PASS（通过率口径）
    scn2 = Scenario(path="x", dir="x", data={
        "id": "g", "geometry": {"criteria": {}, "aggregation": {"stat": "median", "min_pass_frac": 0.5}, "reference": {}},
        "gates": {}, "scaffold": {}, "calibration": {"controls": []}})
    rows = [{"candidate": "c1", "base_fingerprint": "fpA", "job": f"c1--s05--primary--seed{s}--abcdef12",
             "seed": s, "sample": 0, "structure": f"s{s}.cif", "role": "candidate", "n_contacts_binder": 10,
             "geometry_fails": "", "geometry_missing": ""} for s in range(5)]
    def with_status(statuses: List[str]) -> List[Dict[str, Any]]:
        for r, st in zip(rows, statuses):
            r["geometry_status"], r["geometry_pass"] = st, int(st == "PASS")
        return _aggregate_rows(scn2, rows)
    srows = with_status(["PASS", "PASS", "INCOMPLETE", "PASS", "INCOMPLETE"])
    srow = srows[0]
    assert len(srows) == 1 and srow["geometry_status"] == "INCOMPLETE" and srow["geometry_pass"] == 0 \
        and srow["n_incomplete"] == 2 and srow["base_fingerprint"] == "fpA", srow
    srow = with_status(["PASS", "PASS", "FAIL", "PASS", "FAIL"])[0]
    assert srow["geometry_status"] == "PASS" and srow["geometry_pass"] == 1 and srow["geometry_pass_frac"] == 0.6, srow
    srow = with_status(["PASS", "FAIL", "FAIL", "FAIL", "FAIL"])[0]
    assert srow["geometry_status"] == "FAIL" and srow["geometry_pass"] == 0, srow
    srow = with_status(["FAIL"] * 5)[0]
    assert srow["geometry_status"] == "FAIL", srow
    assert srow["candidate"] == "c1" and srow["n_seeds"] == 5 and srow["n"] == 5, srow
    # 1 PASS + 1 解析失败 → 不是 PASS：错误样本进分母，无失败实证 → INCOMPLETE
    mixed = [dict(rows[0], candidate="c2", base_fingerprint="fpB", job="c2--j0", seed=0, structure="m0.cif",
                  geometry_status="PASS", geometry_pass=1),
             dict(rows[1], candidate="c2", base_fingerprint="fpB", job="c2--j1", seed=1, structure="m1.cif",
                  err="boom", geometry_status="INCOMPLETE", geometry_pass=0,
                  geometry_missing="structure_error(boom)")]
    srow = _aggregate_rows(scn2, mixed)[0]
    assert srow["geometry_status"] == "INCOMPLETE" and srow["geometry_pass"] == 0, srow
    assert srow["n"] == 1 and srow["n_err"] == 1 and srow["geometry_pass_frac"] == 0.5, srow
    assert "解析失败" in srow["missing"], srow
    # 1 PASS + 3 解析失败：通过率不足但没有任何判据失败实证 → INCOMPLETE（不是 FAIL）
    mixed3 = [dict(rows[0], candidate="c3", base_fingerprint="fpC", job="c3--j0", seed=0, structure="n0.cif",
                   geometry_status="PASS", geometry_pass=1)] + \
              [dict(rows[1], candidate="c3", base_fingerprint="fpC", job=f"c3--j{i}", seed=i, structure=f"n{i}.cif",
                    err="boom", geometry_status="INCOMPLETE", geometry_pass=0) for i in (1, 2, 3)]
    srow = _aggregate_rows(scn2, mixed3)[0]
    assert srow["geometry_status"] == "INCOMPLETE" and srow["geometry_pass_frac"] == 0.25, srow
    # 2 PASS + 1 已排期无结果（missing_result）→ PENDING（补跑未齐），不下结论；1 个 seed 全缺 → INCOMPLETE
    pend = [dict(rows[0], candidate="c5", base_fingerprint="fpP", job="c5--a", seed=0, structure="p0.cif",
                 geometry_status="PASS", geometry_pass=1),
            dict(rows[1], candidate="c5", base_fingerprint="fpP", job="c5--b", seed=1, structure="p1.cif",
                 geometry_status="PASS", geometry_pass=1),
            {"candidate": "c5", "base_fingerprint": "fpP", "job": "c5--c", "seed": 2, "structure": None,
             "role": "candidate", "err": "已排期但无结果文件", "geometry_status": "INCOMPLETE", "geometry_pass": 0,
             "geometry_fails": "", "geometry_missing": "no_result_file", "missing_result": 1}]
    srow = _aggregate_rows(scn2, pend)[0]
    assert srow["geometry_status"] == "PENDING" and srow["geometry_pass"] == 0, srow
    assert srow["n_missing_results"] == 1 and srow["n_expected_seeds"] == 3 and srow["missing_seeds"] == "2", srow
    one_missing = [dict(rows[0], candidate="c6", base_fingerprint="fpQ", job="c6--a", seed=0, structure="q0.cif",
                        geometry_status="PASS", geometry_pass=1),
                   {"candidate": "c6", "base_fingerprint": "fpQ", "job": "c6--b", "seed": 1, "structure": None,
                    "role": "candidate", "err": "已排期但无结果文件", "geometry_status": "INCOMPLETE",
                    "geometry_pass": 0, "geometry_fails": "", "geometry_missing": "no_result_file",
                    "missing_result": 1}]
    srow = _aggregate_rows(scn2, one_missing)[0]
    assert srow["geometry_status"] == "PENDING" and srow["n_missing_results"] == 1, srow
    all_missing = [{"candidate": "c7", "base_fingerprint": "fpR", "job": "c7--a", "seed": 0, "structure": None,
                    "role": "candidate", "err": "已排期但无结果文件", "geometry_status": "INCOMPLETE",
                    "geometry_pass": 0, "geometry_fails": "", "geometry_missing": "no_result_file",
                    "missing_result": 1}]
    srow = _aggregate_rows(scn2, all_missing)[0]
    assert srow["geometry_status"] == "INCOMPLETE" and srow["n_missing_results"] == 1, srow
    # collect_records：清单里已排期但连 summary 都没有的作业 → 合成记录（不消失）；空清单不退回作业名扫描
    tmp = tempfile.mkdtemp(prefix="pdd_geom_")
    try:
        scn3 = Scenario(path="x", dir="x", data=_synthetic_scenario_dict())
        out = os.path.join(tmp, "out")
        # jobA 有 summary 但无结构文件；jobB 已排期、什么都没有
        d = os.path.join(out, "primary_out", "g0", "jobA", "seed_1000", "predictions")
        os.makedirs(d)
        with open(os.path.join(d, "jobA_summary_confidence_sample_0.json"), "w") as fh:
            json.dump({"iptm": 0.9}, fh)
        manifest = os.path.join(tmp, "requests.jsonl")
        with open(manifest, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"job_name": "jobA", "id": "cA", "protocol": "s05", "engine_key": "primary",
                                 "seed": 1000, "base_fingerprint": "fpA"}) + "\n")
            fh.write(json.dumps({"job_name": "jobB", "id": "cB", "protocol": "s05", "engine_key": "primary",
                                 "seed": 1000, "base_fingerprint": "fpB"}) + "\n")
        recs = geometry.collect_records(scn3, out, requests=[manifest])
        assert len(recs) == 2, recs
        by_job = {r["job"]: r for r in recs}
        assert by_job["jobA"]["missing_result"] is False and by_job["jobA"]["structure"] is None
        assert by_job["jobB"]["missing_result"] is True and by_job["jobB"]["summary"] is None
        # 不给清单：有 summary 但缺结构的记录也保留（→ INCOMPLETE），不再静默跳过
        plain = geometry.collect_records(scn3, out)
        assert len(plain) == 1 and plain[0]["job"] == "jobA" and plain[0]["structure"] is None, plain
        # 目录级 glob 旁边混入了非结果文件（如运行脚本落在作业目录旁的汇总 CSV）：扫描不能因此静默为空
        open(os.path.join(out, "primary_out", "g0", "jobA_notes.csv"), "w").close()
        dirglob = geometry.collect_records(scn3, os.path.join(out, "primary_out", "g0", "job*"))
        assert len(dirglob) == 1 and dirglob[0]["job"] == "jobA", dirglob
        empty = os.path.join(tmp, "empty.jsonl")
        open(empty, "w").close()
        assert geometry.collect_records(scn3, out, requests=[empty]) == []  # 显式空清单 ≠ 省略 --requests
        # 结果放错目录：把 seed 1001 的输出放进 jobB（清单 seed 1000）→ 不认领，jobB 仍按缺结果合成记录
        wrong = os.path.join(out, "primary_out", "g0", "jobB", "seed_1001", "predictions")
        os.makedirs(wrong)
        with open(os.path.join(wrong, "jobB_summary_confidence_sample_0.json"), "w") as fh:
            json.dump({"iptm": 0.5}, fh)
        recs = geometry.collect_records(scn3, out, requests=[manifest])
        assert len(recs) == 2, recs
        assert next(r for r in recs if r["job"] == "jobB")["missing_result"] is True, recs  # 放错目录不认领
        # --protocol s05：同 seed 的 s1 清单记录不混入
        with open(manifest, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"job_name": "jobS1", "id": "cS1", "protocol": "s1", "engine_key": "primary",
                                 "seed": 1000, "base_fingerprint": "fpS1"}) + "\n")
        d1 = os.path.join(out, "primary_out", "g0", "jobS1", "seed_1000", "predictions")
        os.makedirs(d1)
        with open(os.path.join(d1, "jobS1_summary_confidence_sample_0.json"), "w") as fh:
            json.dump({"iptm": 0.7}, fh)
        recs_s05 = geometry.collect_records(scn3, out, requests=[manifest], protocol="s05")
        assert all(r["job"] != "jobS1" for r in recs_s05), recs_s05  # 旧版：同 seed 的 s1 记录会被读进来
        recs_all = geometry.collect_records(scn3, out, requests=[manifest])
        assert any(r["job"] == "jobS1" for r in recs_all), recs_all  # 不给 --protocol 则按清单全收
        # 恢复清单（去掉 jobS1）供后续断言
        with open(manifest, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"job_name": "jobA", "id": "cA", "protocol": "s05", "engine_key": "primary",
                                 "seed": 1000, "base_fingerprint": "fpA"}) + "\n")
            fh.write(json.dumps({"job_name": "jobB", "id": "cB", "protocol": "s05", "engine_key": "primary",
                                 "seed": 1000, "base_fingerprint": "fpB"}) + "\n")
        recs = geometry.collect_records(scn3, out, requests=[manifest])
        rows_g, srows_g = geometry.evaluate_batch(scn3, recs)
        assert len(rows_g) == 2 and all("err" in r for r in rows_g), rows_g
        sA = next(s for s in srows_g if s["candidate"] == "cA")
        sB = next(s for s in srows_g if s["candidate"] == "cB")
        assert sA["geometry_status"] == "INCOMPLETE" and sA["n_missing_results"] == 0, sA  # 有 summary 缺结构
        assert sB["geometry_status"] == "INCOMPLETE" and sB["n_missing_results"] == 1, sB  # 连 summary 都缺
        assert sA["n_missing_results"] == 0 and "缺本样本的结构文件" in sA["missing"], sA

        # ---- 多样本结构按完整样本编号匹配（OpenDDE 布局：sample 0/1 都有 summary，只有 sample 0 有 CIF）----
        od = {"name": "DemoOD", "dialect": "opendde", "top_level": "list", "msa_mode": "query_only",
              "results": {"layout": "opendde"}}
        ms_dir = os.path.join(out, "primary_out", "g0", "jobMS", "seed_1000", "predictions")
        os.makedirs(ms_dir)
        for smp in (0, 1):
            with open(os.path.join(ms_dir, f"jobMS_summary_confidence_sample_{smp}.json"), "w") as fh:
                json.dump({"iptm": 0.6}, fh)
        open(os.path.join(ms_dir, "jobMS_sample_0.cif"), "w").close()  # 只有 sample 0 的 CIF
        ms = R.scan_records(out, od, sample=None)
        by_smp = {r["sample"]: r for r in ms if r["job"] == "jobMS"}
        assert set(by_smp) == {0, 1}, by_smp
        assert by_smp[0]["structure"] and by_smp[0]["structure"].endswith("jobMS_sample_0.cif"), by_smp
        assert by_smp[1]["structure"] is None, by_smp  # 旧版：把 sample 0 的 CIF 分配给了 sample 1
        # 默认只取 sample 0 → 有结构；--all-samples → sample 1 缺结构，进入 INCOMPLETE（计入分母）
        only0 = [r for r in R.scan_records(out, od, sample=0) if r["job"] == "jobMS"]
        assert len(only0) == 1 and only0[0]["structure"], only0
        rec_ms = [{"candidate": "jobMS", "base_fingerprint": None, "protocol": None, "engine_key": "primary",
                   "job": r["job"], "seed": r["seed"], "sample": r["sample"], "structure": r["structure"],
                   "summary": r["summary"], "missing_result": False} for r in ms if r["job"] == "jobMS"]
        real_eval = geometry.evaluate_structure
        def fake_eval(scn_, path_, **kw):
            return {"structure": path_, "role": "candidate", "n_contacts_binder": 10, "geometry_pass": 1,
                    "geometry_status": "PASS", "geometry_fails": "", "geometry_missing": ""}
        try:
            geometry.evaluate_structure = fake_eval
            _, srows_ms = geometry.evaluate_batch(
                Scenario(path="x", dir="x", data={"id": "g", "geometry": {"criteria": {}, "reference": {},
                                                                          "aggregation": {"stat": "median",
                                                                                          "min_pass_frac": 0.5}},
                                                  "gates": {}, "scaffold": {}, "calibration": {"controls": []}}),
                rec_ms)
        finally:
            geometry.evaluate_structure = real_eval
        s_ms = srows_ms[0]
        assert s_ms["n"] == 1 and s_ms["n_err"] == 1 and s_ms["geometry_status"] == "INCOMPLETE", s_ms
        assert s_ms["geometry_pass_frac"] == 0.5 and "缺本样本的结构文件" in s_ms["missing"], s_ms
        # AF3 布局：目录本身是单样本（seed-<s>_sample-<n>/），CIF 文件名不带编号 → 直接取，不被误判为缺结构
        af3 = {"name": "DemoAF3", "dialect": "alphafold3", "top_level": "dict", "results": {"layout": "af3"}}
        af_dir = os.path.join(out, "af3_out", "jobAF", "seed-1000_sample-0")
        os.makedirs(af_dir)
        with open(os.path.join(af_dir, "jobAF_summary_confidences.json"), "w") as fh:
            json.dump({"iptm": 0.7}, fh)
        open(os.path.join(af_dir, "jobAF_model.cif"), "w").close()
        af = [r for r in R.scan_records(out, af3) if r["job"] == "jobAF"]
        assert len(af) == 1 and af[0]["structure"] and af[0]["structure"].endswith("jobAF_model.cif"), af
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # 同一候选两个输入版本（不同 base_fingerprint）→ 两条汇总，不合并
    two_fp = [dict(rows[0], candidate="c4", base_fingerprint="fp1", job="c4--a", seed=0, structure="a.cif",
                   geometry_status="PASS", geometry_pass=1),
              dict(rows[1], candidate="c4", base_fingerprint="fp2", job="c4--b", seed=0, structure="b.cif",
                   geometry_status="FAIL", geometry_pass=0, geometry_fails="min_contacts(1 vs >=3)")]
    srows = _aggregate_rows(scn2, two_fp)
    assert len(srows) == 2 and {s["base_fingerprint"] for s in srows} == {"fp1", "fp2"}, srows
    assert {s["base_fingerprint"]: s["geometry_status"] for s in srows} == {"fp1": "PASS", "fp2": "FAIL"}
    # 全部样本解析失败 → 候选 INCOMPLETE，而不是空 PASS
    err_rows = [{"candidate": "c9", "base_fingerprint": "fpE", "job": "c9--j", "seed": 1, "sample": 0,
                 "structure": "x.cif", "role": "candidate", "err": "boom", "geometry_status": "INCOMPLETE",
                 "geometry_pass": 0, "geometry_fails": "", "geometry_missing": "structure_error(boom)"}]
    srow = _aggregate_rows(scn2, err_rows)[0]
    assert srow["geometry_status"] == "INCOMPLETE" and srow["n"] == 0 and srow["n_err"] == 1, srow


def _aggregate_rows(scn: Scenario, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """只跑 evaluate_batch 的聚合段（用已判定的样本行替代结构解析）。"""
    real = geometry.evaluate_structure
    by_path = {r["structure"]: r for r in rows if r.get("structure")}
    def fake(scn_, path_, **kw):
        return dict(by_path[path_])
    try:
        geometry.evaluate_structure = fake
        recs = [{"candidate": r["candidate"], "base_fingerprint": r.get("base_fingerprint"),
                 "protocol": r.get("protocol"), "engine_key": r.get("engine_key"),
                 "job": r["job"], "seed": r["seed"], "sample": 0,
                 "structure": r["structure"], "summary": {},
                 "missing_result": bool(r.get("missing_result"))} for r in rows]
        _, srows = geometry.evaluate_batch(scn, recs)
    finally:
        geometry.evaluate_structure = real
    return srows


# ============================================================
# 9) 接口置信度 ipSAE：官方脚本进程内封装 + label 第二轴 + geometry 判据
# ============================================================
def _write_mmcif(path: str, chains: Dict[str, int], gap: float = 12.0) -> None:
    """极简 mmCIF：每残基 N/CA/C/CB/O，沿 x 轴每 4 Å 一个残基、链间沿 y 错开 gap（无穿插）。
    Biopython MMCIFParser 与官方 ipsae.py 都能读。"""
    cols = ["group_PDB", "id", "type_symbol", "label_atom_id", "label_alt_id", "label_comp_id", "label_seq_id",
            "auth_seq_id", "pdbx_PDB_ins_code", "label_asym_id", "Cartn_x", "Cartn_y", "Cartn_z", "occupancy",
            "B_iso_or_equiv", "auth_asym_id", "auth_comp_id", "pdbx_PDB_model_num"]
    off = {"N": (-1.2, 0.6, 0.0), "CA": (0.0, 0.0, 0.0), "C": (1.2, 0.6, 0.0), "O": (1.1, 1.8, 0.0),
           "CB": (-0.4, -1.2, -0.9)}
    L = ["data_demo", "loop_"] + ["_atom_site." + c for c in cols]
    n = 0
    for k, (cid, nres) in enumerate(chains.items()):
        for i in range(nres):
            for atom, (dx, dy, dz) in off.items():
                n += 1
                L.append(f"ATOM {n} C {atom} . ALA {i + 1} {i + 1} ? {cid} "
                         f"{4.0 * i + dx:.3f} {gap * k + dy:.3f} {dz:.3f} 1.00 0.00 {cid} ALA 1")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")


def _write_full_data(path: str, sizes: Dict[str, int], p_fwd: float, p_rev: float, af3_keys: bool = False) -> None:
    """合成 token 级 PAE 矩阵（链内 0.5；首链→次链 p_fwd，次链→首链 p_rev）+ 每 atom 一个 pLDDT。"""
    names = list(sizes)
    n = sum(sizes.values())
    pae = [[0.5] * n for _ in range(n)]
    a1, b1 = sizes[names[0]], sizes[names[0]] + sizes[names[1]]
    for i in range(a1):
        for j in range(a1, b1):
            pae[i][j] = p_fwd
    for i in range(a1, b1):
        for j in range(a1):
            pae[i][j] = p_rev
    plddt = [90.0] * (5 * n)
    d = {"pae": pae, "atom_plddts": plddt} if af3_keys else {"token_pair_pae": pae, "atom_plddt": plddt}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(d, fh)


def _ipsae_expected(p: float, n_partner: int = 30) -> float:
    """独立算一遍官方公式（常数 PAE 的闭式解）：每个界面残基的配对数 = n_partner，d0 由它定。"""
    d0 = max(1.0, 1.24 * (max(26.0, float(n_partner)) - 15) ** (1.0 / 3.0) - 1.8)
    return 1.0 / (1.0 + (p / d0) ** 2)


def _test_ipsae() -> None:
    import subprocess
    import sys
    from . import ipsae as IPSAE
    from . import results as R
    tmp = tempfile.mkdtemp(prefix="pdd_ipsae_")
    try:
        chains = {"A": 30, "B": 30}
        d = os.path.join(tmp, "unit", "jobU", "seed_1000", "predictions")
        cif = os.path.join(d, "jobU_sample_0.cif")
        _write_mmcif(cif, chains)
        fd = os.path.join(d, "jobU_full_data_sample_0.json")
        _write_full_data(fd, chains, p_fwd=2.0, p_rev=4.0)
        # a) 官方封装 vs 独立闭式解；asym = binder→target 方向，max = 双向取大
        vals = IPSAE.compute(fd, cif, "A", "B")
        exp_fwd, exp_rev = _ipsae_expected(2.0), _ipsae_expected(4.0)
        assert abs(vals["ipsae_asym"] - exp_fwd) < 1e-6 and abs(vals["ipsae_reverse"] - exp_rev) < 1e-6, (vals, exp_fwd)
        assert abs(vals["ipsae_max"] - exp_fwd) < 1e-6 and vals["ipsae_n0res"] == 30, vals
        assert abs(IPSAE.compute(fd, cif, "B", "A")["ipsae_asym"] - exp_rev) < 1e-6
        # b) 进程内封装 vs 官方 CLI 子进程（同一份 vendor 脚本）
        td = os.path.join(tmp, "cli")
        os.makedirs(td)
        c2 = os.path.join(td, "m.cif")
        shutil.copyfile(cif, c2)
        src = json.load(open(fd))
        with open(os.path.join(td, "pae.json"), "w") as fh:
            json.dump({"pae": src["token_pair_pae"], "atom_plddts": src["atom_plddt"]}, fh)
        r = subprocess.run([sys.executable, IPSAE.VENDOR, os.path.join(td, "pae.json"), c2, "10", "10"],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[-300:]
        cli = IPSAE._parse(os.path.join(td, "m_10_10.txt"))
        assert abs(cli[("A", "B", "asym")]["ipsae"] - vals["ipsae_asym"]) < 1e-9, cli
        assert abs(cli[("A", "B", "max")]["ipsae"] - vals["ipsae_max"]) < 1e-9, cli
        # c) AF3 键名与引擎键名同值
        fd3 = os.path.join(d, "af3_keys.json")
        _write_full_data(fd3, chains, p_fwd=2.0, p_rev=4.0, af3_keys=True)
        assert IPSAE.compute(fd3, cif, "A", "B") == vals
        # d) 缺 PAE / 链对不在主表 / 非法口径 → 明确报错，不编数
        bad = os.path.join(d, "bad.json")
        with open(bad, "w") as fh:
            json.dump({"atom_plddt": [90.0]}, fh)
        _expect_error(IPSAE.compute, bad, cif, "A", "B", needle="缺 pae", what="full_data 缺 PAE")
        _expect_error(IPSAE.compute, fd, cif, "A", "Z", needle="没有", what="链对不在主表")
        _expect_error(IPSAE.select, vals, "bogus", needle="variant", what="非法口径")
        # e) full_data 定位：缺省由 summary 名推得；引擎 full_data_glob 覆盖；没有 → None（不拿 summary 副本顶替）
        eng = {"results": {"layout": "mol1"}}
        assert R.full_data_path(os.path.join(d, "jobU_summary_confidence_sample_0.json"), eng, 0) == fd
        lab = os.path.join(tmp, "af3", "jobF", "seed-1_sample-0")
        os.makedirs(lab)
        with open(os.path.join(lab, "x_confidences.json"), "w") as fh:
            json.dump({"pae": []}, fh)
        summ3 = os.path.join(lab, "x_summary_confidences.json")
        open(summ3, "w").close()
        assert R.full_data_path(summ3, {"results": {"layout": "af3"}}, 0) is None
        assert R.full_data_path(summ3, {"results": {"layout": "af3", "full_data_glob": "*_confidences.json"}}, 0) \
            == os.path.join(lab, "x_confidences.json")
        assert R.full_data_path(os.path.join(d, "none_summary_confidence_sample_0.json"), eng, 0) is None  # 不拿别的样本顶替
        af = os.path.join(tmp, "af3code", "jobC", "seed-1_sample-0")
        os.makedirs(af)
        open(os.path.join(af, "f_summary_confidences.json"), "w").close()
        open(os.path.join(af, "f_full_data_0.json"), "w").close()
        e3 = {"results": {"layout": "af3"}}
        s_af = os.path.join(af, "f_summary_confidences.json")
        assert R.full_data_path(s_af, e3, None) == os.path.join(af, "f_full_data_0.json")  # 无编号目录：唯一命中才兜底
        open(os.path.join(af, "g_full_data_1.json"), "w").close()
        assert R.full_data_path(s_af, e3, None) is None  # 多个候选 → 不猜

        # f) label 第二轴：任一越线即降级；缺 PAE → INCOMPLETE；部分 seed 缺读数 → 用其余 seed 判并注明
        data = _synthetic_scenario_dict()
        data["geometry"] = {"enabled": True, "contact_cutoff": 5.0, "ipsae": {"variant": "max"}}
        data["gates"] = {"s05": {"discard": 0.5, "review": 0.8, "ipsae_discard": 0.2, "ipsae_review": 0.25,
                                 "source": "manual"}, "s1": {"source": "s00"}}
        data["id"] = "ipsae-demo"
        scn = Scenario.load(_write_scene(tmp, data, name="ipsae-demo"), overrides={"SELFTEST_TMP": tmp})
        out = os.path.join(tmp, "out")

        def mk(job: str, p_fwd: float, seeds=(1000,), p_rev: float = 4.0, with_pae: bool = True) -> None:
            for s in seeds:
                dd = os.path.join(out, "primary_out", "shard_g0", job, f"seed_{s}", "predictions")
                os.makedirs(dd, exist_ok=True)
                with open(os.path.join(dd, f"{job}_summary_confidence_sample_0.json"), "w") as fh:
                    json.dump({"iptm": 0.9}, fh)
                _write_mmcif(os.path.join(dd, f"{job}_sample_0.cif"), chains)
                if with_pae:
                    _write_full_data(os.path.join(dd, f"{job}_full_data_sample_0.json"), chains, p_fwd, p_rev)

        mk("cOK", 0.3)                      # ipSAE ≈ 0.946：两轴都过
        mk("cLOW", 4.0)                     # ipSAE ≈ 0.090：ipTM 过、ipSAE 在弃置线以下
        mk("cMID", 2.37)                    # ipSAE 落在弃置线与复核线之间
        mk("cNOPAE", 0.3, with_pae=False)   # 引擎没输出 PAE
        mk("cPART", 0.3, seeds=(1000, 1001, 1002, 1003, 1004))
        os.remove(os.path.join(out, "primary_out", "shard_g0", "cPART", "seed_1004", "predictions",
                               "cPART_full_data_sample_0.json"))
        mk("cDIR", 4.0, p_rev=0.3)          # A→B 方向差（0.09）、B→A 方向好（0.946）
        thr = {"scenario": scn.data["id"], "engine_key": "primary",
               "protocol": {"name": "s05", "seeds": [1000, 1001, 1002, 1003, 1004]},
               "status": "ready", "accepted": True,
               "thresholds": {"s05_discard": {"value": 0.5}, "s05_review": {"value": 0.8}}}
        pat = os.path.join(out, "**", "*summary_confidence_sample_0.json")
        csv_path = os.path.join(tmp, "labels.csv")
        rows = {r["candidate"]: r for r in labeling.label(scn, thr, [pat], csv_path=csv_path)}
        assert rows["cOK"]["s05_iptm"] == "PASS" and rows["cOK"]["ipsae"] == "PASS" and rows["cOK"]["s05"] == "PASS"
        assert abs(rows["cOK"]["median_ipsae"] - _ipsae_expected(0.3)) < 1e-6, rows["cOK"]
        assert rows["cLOW"]["s05_iptm"] == "PASS" and rows["cLOW"]["ipsae"] == "DROP" and rows["cLOW"]["s05"] == "DROP"
        assert "ipSAE" in rows["cLOW"]["reason"] and "弃置线" in rows["cLOW"]["reason"], rows["cLOW"]
        assert rows["cMID"]["s05"] == "REVIEW" and "复核线" in rows["cMID"]["reason"], rows["cMID"]
        assert rows["cNOPAE"]["s05"] == "INCOMPLETE" and "没有任何可计算" in rows["cNOPAE"]["reason"], rows["cNOPAE"]
        assert rows["cNOPAE"]["s1_in_pool"] is None and rows["cNOPAE"]["ipsae_missing_seeds"] == "1000", rows["cNOPAE"]
        part = rows["cPART"]
        assert part["n_seeds"] == 5 and part["n_ipsae_seeds"] == 4 and part["ipsae_missing_seeds"] == "1004", part
        assert part["s05"] == "PASS" and "缺 seed [1004]" in part["reason"], part
        s = labeling.summarize_labels(list(rows.values()))
        assert set(s["ipsae_downgraded"]) == {"cLOW", "cMID"} and "cPART" in s["ipsae_missing_jobs"], s
        with open(csv_path, encoding="utf-8") as fh:
            header = fh.readline().split(",")
        for col in ("median_ipsae", "s05_iptm", "ipsae", "n_ipsae_seeds", "ipsae_missing_seeds"):
            assert col in header, header
        # 阈值表携带 ipSAE 线 → 一律拒绝（v0.9.16：裸线曾把 OD 二元的线泄漏给 Mol-1 三元；
        # ipSAE 线只属于场景 gates.s05.ipsae，按 引擎 × 体系 × 口径 绑定）
        thr_tbl = dict(thr, thresholds={**thr["thresholds"], "s05_ipsae_review": {"value": 0.95}})
        _expect_error(labeling.label, scn, thr_tbl, [pat], needle="阈值表不再携带", what="表带 ipSAE 线")
        # 场景 gates 的线改高 → 生效（线的唯一来源是场景）
        data_hi = json.loads(json.dumps(data))
        data_hi["gates"]["s05"]["ipsae_review"] = 0.95
        data_hi["id"] = "ipsae-demo-hi"
        scn_hi = Scenario.load(_write_scene(tmp, data_hi, name="ipsae-demo-hi"), overrides={"SELFTEST_TMP": tmp})
        r_hi = {r["candidate"]: r for r in labeling.label(scn_hi, dict(thr, scenario=scn_hi.data["id"]), [pat])}
        assert r_hi["cOK"]["ipsae"] == "REVIEW" and r_hi["cOK"]["s05"] == "REVIEW", r_hi["cOK"]
        # 线与口径绑定：同一套线在 asym 场景下不生效（数值不可比）；validate 对口径不一致直接拒绝
        data_as = json.loads(json.dumps(data))
        data_as["geometry"]["ipsae"]["variant"] = "asym"
        data_as["id"] = "ipsae-demo-asym"
        _expect_error(Scenario.load, _write_scene(tmp, data_as, name="ipsae-demo-asym"),
                      overrides={"SELFTEST_TMP": tmp},
                      needle="简写线按 max 口径", what="简写线(max) + 场景 variant=asym")
        data_n = json.loads(json.dumps(data))
        data_n["gates"]["s05"] = {"discard": 0.5, "review": 0.8, "source": "manual",
                                  "ipsae": {"primary": {"binary": {"discard": 0.2, "review": 0.25, "variant": "asym"}}}}
        data_n["geometry"]["ipsae"]["variant"] = "asym"
        data_n["id"] = "ipsae-demo-nested"
        scn_n = Scenario.load(_write_scene(tmp, data_n, name="ipsae-demo-nested"), overrides={"SELFTEST_TMP": tmp})
        assert labeling.ipsae_lines(scn_n, {}, engine_key="primary", assembly="binary") == (0.2, 0.25)
        data_mm = json.loads(json.dumps(data_n))
        data_mm["geometry"]["ipsae"]["variant"] = "max"  # 线是 asym、场景改回 max → validate 拒绝
        _expect_error(Scenario.load, _write_scene(tmp, data_mm, name="ipsae-demo-mm"),
                      overrides={"SELFTEST_TMP": tmp}, needle="口径不一致", what="嵌套线口径与场景不一致")
        # 按「引擎 × 体系」分别标定：线不跨引擎、不跨体系（二元的线不套三元）；只给某个体系设线时，
        # 其他体系的行不启用该轴，但同一引擎仍计算并报告读数
        d2 = _synthetic_scenario_dict()
        d2["id"] = "ipsae-nested"
        d2["assemblies"]["ternary"] = {"chains": [{"id": "A", "role": "binder", "source": "design"},
                                                  {"id": "B", "role": "target", "source": "target"}]}
        d2["geometry"] = {"enabled": True, "contact_cutoff": 5.0, "ipsae": {"variant": "max"}}
        d2["gates"] = {"s05": {"discard": 0.5, "review": 0.8, "source": "manual",
                               "ipsae": {"primary": {"ternary": {"discard": 0.5, "review": 0.6}}}},
                       "s1": {"source": "s00"}}
        scn4 = Scenario.load(_write_scene(tmp, d2, name="ipsae-nested"), overrides={"SELFTEST_TMP": tmp})
        thr4 = dict(thr, scenario="ipsae-nested")
        assert labeling.ipsae_lines(scn4, {}, engine_key="primary", assembly="ternary") == (0.5, 0.6)
        assert labeling.ipsae_lines(scn4, {}, engine_key="primary", assembly="binary") == (None, None)
        assert labeling.ipsae_lines(scn4, {}, engine_key="secondary", assembly="ternary") == (None, None)
        r4 = {r["candidate"]: r for r in labeling.label(scn4, thr4, [pat])}  # 按作业名 → 体系取协议默认 binary
        assert r4["cLOW"]["s05"] == "PASS" and r4["cLOW"]["ipsae"] is None, r4["cLOW"]  # binary 没有线 → 轴不启用
        assert r4["cLOW"]["median_ipsae"] is not None, r4["cLOW"]
        tern = os.path.join(tmp, "ternary.jsonl")
        with open(tern, "w", encoding="utf-8") as fh:
            for job in ("cOK", "cLOW", "cMID"):
                fh.write(json.dumps({"job_name": job, "id": job, "protocol": "s05", "engine_key": "primary",
                                     "assembly": "ternary", "seed": 1000, "base_fingerprint": "fpT"}) + "\n")
        r5 = {r["candidate"]: r for r in labeling.label(scn4, thr4, [pat], requests=[tern])}
        assert r5["cLOW"]["s05"] == "DROP" and r5["cLOW"]["ipsae"] == "DROP", r5["cLOW"]
        assert r5["cMID"]["ipsae"] == "DROP" and r5["cMID"]["s05_iptm"] == "PASS", r5["cMID"]
        assert r5["cOK"]["s05"] == "PASS" and r5["cOK"]["ipsae"] == "PASS", r5["cOK"]
        # 调度只看 ipTM 轴：运行期配置里把近门写成 ipSAE 线 → 明确拒绝（不会拿 ipSAE 线去比 ipTM 中位数）
        scn_bad = Scenario(path="x", dir="x", data={
            "protocols": {"seed_root": 1000, "s05": {"seeds": 5}},
            "scheduling": {"protocols": {"s05": {"near_gate": "s05_ipsae_discard"}}}})
        from . import scheduling as SCH
        _expect_error(SCH.config, scn_bad, "s05", needle="ipTM 轴", what="调度近门引用 ipSAE 线")
        from .calibration import scenario_thresholds
        assert set(scenario_thresholds(scn, "s05", ["primary"])["thresholds"]) == {
            "s05_discard", "s05_review"}  # 简写 ipSAE 线不进调度表
        # 轴未启用、只报告：不改变标签；缺 PAE 的样本留空且不算「缺读数」告警
        data["gates"]["s05"] = {"discard": 0.5, "review": 0.8, "source": "manual"}
        data["geometry"]["ipsae"] = {"variant": "max", "report": True}
        data["id"] = "ipsae-report"
        scn2 = Scenario.load(_write_scene(tmp, data, name="ipsae-report"), overrides={"SELFTEST_TMP": tmp})
        rows2 = {r["candidate"]: r for r in labeling.label(scn2, dict(thr, scenario=scn2.data["id"]), [pat])}
        assert rows2["cOK"]["s05"] == "PASS" == rows2["cOK"]["s05_iptm"] and rows2["cOK"]["ipsae"] is None
        assert abs(rows2["cOK"]["median_ipsae"] - _ipsae_expected(0.3)) < 1e-6
        assert rows2["cNOPAE"]["s05"] == "PASS" and rows2["cNOPAE"]["ipsae_missing_seeds"] == "1000", rows2["cNOPAE"]
        assert "cNOPAE" not in labeling.summarize_labels(list(rows2.values()))["ipsae_missing_jobs"]
        # 轴未启用、也不报告：不读 PAE（无开销）
        data["geometry"]["ipsae"] = {}
        data["id"] = "ipsae-off"
        scn3 = Scenario.load(_write_scene(tmp, data, name="ipsae-off"), overrides={"SELFTEST_TMP": tmp})
        off = {r["candidate"]: r for r in labeling.label(scn3, dict(thr, scenario=scn3.data["id"]), [pat])}
        assert off["cOK"]["median_ipsae"] is None and off["cNOPAE"]["ipsae_missing_seeds"] == "-", off["cOK"]
        # 口径非法 → 立即报错
        scn.data["geometry"]["ipsae"]["variant"] = "bogus"
        _expect_error(labeling.label, scn, thr, [pat], needle="variant", what="非法 ipSAE 口径")
        scn.data["geometry"]["ipsae"]["variant"] = "max"  # 恢复，供后续用例使用

        # f2) S1 第三列 s1_ipsae（v0.9.29 形态 A）：复用 S0.5 引擎 × 体系线判三态；未设线 / PENDING /
        #     INCOMPLETE 留空；DROP 构成晋级否决——双轴（ipTM）过门也拦（解体型 ipTM 可以很高）
        mk("cIPDROP", 3.0, seeds=(1000, 1001, 1002))   # ipSAE(max) ≈ 0.149 < 弃置线 0.2；ipTM 0.9
        thr_s1 = dict(thr, thresholds={**thr["thresholds"],
                                       "s1_pool_floor": {"value": 0.1},
                                       "s1_axis2_highconf": {"value": 0.1}},
                      protocol={"name": "s05", "seeds": [1000, 1001, 1002]})
        rows_s1 = {r["candidate"]: r for r in labeling.label(scn, thr_s1, [pat])}
        v = rows_s1["cIPDROP"]
        assert v["s1_ipsae"] == "DROP" and v["s1_in_pool"] is True and v["s1_axis2_highconf"] is True, v
        assert v["s05"] == "DROP" and "弃置线" in v["reason"], v      # S0.5 标签同样被 ipSAE 轴压住
        assert rows_s1["cOK"]["s1_ipsae"] == "PASS" and rows_s1["cOK"]["s1_in_pool"] is True, rows_s1["cOK"]
        assert rows["cOK"]["s1_ipsae"] is None and rows["cOK"]["s1_in_pool"] is None, rows["cOK"]  # 阈值表无 S1 门 → 列留空
        assert rows["cNOPAE"]["s1_ipsae"] is None and rows["cNOPAE"]["s1_in_pool"] is None, rows["cNOPAE"]
        assert off["cOK"]["s1_ipsae"] is None, off["cOK"]            # 无 ipSAE 线的引擎 × 体系：列留空
        csv_s1 = os.path.join(tmp, "labels_s1.csv")
        labeling.label(scn, thr_s1, [pat], csv_path=csv_s1)
        assert "s1_ipsae" in open(csv_s1, encoding="utf-8").readline(), open(csv_s1, encoding="utf-8").readline()
        s1sum = labeling.summarize_labels(list(rows_s1.values()))
        assert set(s1sum["s1_ipsae_veto"]) == {"cIPDROP", "cLOW"}, s1sum  # 两者的 median_ipsae 都在弃置线下
        assert s1sum["s1_ipsae_veto_policy"] == "drop" and s1sum["s1_ipsae_review"] == ["cMID"], s1sum
        # 「新增淘汰」口径（v0.9.31）：只收前两列原本都过门的——前两列本就失败的 DROP 不算 ipSAE 的增量
        assert set(s1sum["s1_ipsae_newly_vetoed"]) == {"cIPDROP", "cLOW"}, s1sum
        mk("cBOTHFAIL", 3.0, seeds=(1000, 1001, 1002))                   # ipSAE 弃置级 + ipTM 也低
        for s in (1000, 1001, 1002):
            p = os.path.join(out, "primary_out", "shard_g0", "cBOTHFAIL", f"seed_{s}", "predictions",
                             "cBOTHFAIL_summary_confidence_sample_0.json")
            json.dump({"iptm": 0.05}, open(p, "w"))
        rows_s1 = {r["candidate"]: r for r in labeling.label(scn, thr_s1, [pat])}
        bf = rows_s1["cBOTHFAIL"]
        assert bf["s1_in_pool"] is False and bf["s1_axis2_highconf"] is False and bf["s1_ipsae"] == "DROP", bf
        s1sum = labeling.summarize_labels(list(rows_s1.values()))
        assert "cBOTHFAIL" in s1sum["s1_ipsae_veto"] and "cBOTHFAIL" not in s1sum["s1_ipsae_newly_vetoed"], s1sum

        # f3) 否决策略 gates.s1.ipsae_veto（v0.9.30）：review = 复核级也否决；off = 不否决但留复核记录；
        #     策略随行输出；validate 拒绝「非 off 但没有任何 ipSAE 线」的空转配置
        assert rows_s1["cMID"]["s1_ipsae"] == "REVIEW", rows_s1["cMID"]      # 0.2 ≤ ipSAE < 0.45
        for policy, veto, review in (("review", {"cIPDROP", "cLOW", "cMID", "cBOTHFAIL"}, []),
                                     ("off", set(), ["cBOTHFAIL", "cIPDROP", "cLOW", "cMID"]),
                                     ("drop", {"cIPDROP", "cLOW", "cBOTHFAIL"}, ["cMID"])):
            scn.data["gates"]["s1"]["ipsae_veto"] = policy
            rr = {r["candidate"]: r for r in labeling.label(scn, thr_s1, [pat])}
            assert rr["cIPDROP"]["s1_ipsae_veto_policy"] == policy, rr["cIPDROP"]
            ss = labeling.summarize_labels(list(rr.values()))
            assert set(ss["s1_ipsae_veto"]) == veto and ss["s1_ipsae_review"] == review, (policy, ss)
            assert ss["s1_ipsae_veto_policy"] == policy, ss    # 策略对全部行一致（含 INCOMPLETE 行）
        scn.data["gates"]["s1"]["ipsae_veto"] = "bogus"
        try:
            Scenario.load(_write_scene(tmp, scn.data, name="ipsae-demo"), overrides={"SELFTEST_TMP": tmp})
            raise AssertionError("非法 ipsae_veto 应被 schema 拒绝")
        except ScenarioError as e:
            assert "ipsae_veto" in str(e), e
        scn.data["gates"]["s1"]["ipsae_veto"] = "review"
        scn.data["gates"]["s05"].pop("ipsae_discard")     # f 块场景用简写线；全部线撤掉
        scn.data["gates"]["s05"].pop("ipsae_review")
        try:
            Scenario.load(_write_scene(tmp, scn.data, name="ipsae-demo"), overrides={"SELFTEST_TMP": tmp})
            raise AssertionError("无任何 ipSAE 线却设非 off 策略应被 validate 拒绝")
        except ScenarioError as e:
            assert "空转" in str(e), e
        # 语义校验（Scenario.load 已过 schema）：空转检查落在 validate 的语义层——用 validate 入口复核一次
        scn.data["gates"]["s05"].update({"ipsae_discard": 0.2, "ipsae_review": 0.25})
        scn.data["gates"]["s1"].pop("ipsae_veto")
        scn = Scenario.load(_write_scene(tmp, scn.data, name="ipsae-demo"), overrides={"SELFTEST_TMP": tmp})

        # f3b) CSV 可还原当次决定（v0.9.32 P2）：策略列 + 逐行否决列写进导出表，读回能复现 CLI 的
        #      否决数 / 新增淘汰数；未评估（s1_ipsae 空）的行否决列留空，不与「明确未否决」混淆
        import csv as _csv
        for policy in ("drop", "review", "off"):
            scn.data["gates"]["s1"]["ipsae_veto"] = policy
            csv_p = os.path.join(tmp, f"labels_{policy}.csv")
            rows_p = labeling.label(scn, thr_s1, [pat], csv_path=csv_p)
            ss = labeling.summarize_labels(rows_p)
            with open(csv_p, encoding="utf-8") as fh:
                back = list(_csv.DictReader(fh))
            assert {r["s1_ipsae_veto_policy"] for r in back} == {policy}, back[0]
            veto_back = {r["candidate"] for r in back if r["s1_ipsae_vetoed"] == "True"}
            newly_back = {r["candidate"] for r in back if r["s1_ipsae_vetoed"] == "True"
                          and r["s1_in_pool"] == "True" and r["s1_axis2_highconf"] == "True"}
            assert veto_back == set(ss["s1_ipsae_veto"]), (policy, veto_back, ss)
            assert newly_back == set(ss["s1_ipsae_newly_vetoed"]), (policy, newly_back, ss)
            assert all(r["s1_ipsae_vetoed"] == "" for r in back if r["s1_ipsae"] == ""), back
            assert {r["manifest_verified"] for r in back} == {"False"}   # 本组不传清单 → 兼容口径
        # 多版本候选带版本标识（candidate@指纹前 8 位）：同名不同输入版本不混成一个名字
        mv = [{"candidate": "cMV", "base_fingerprint": "fp_aaaaaaaa1111", "s1_ipsae": "DROP",
               "s1_in_pool": True, "s1_axis2_highconf": True, "s1_ipsae_veto_policy": "drop", "s05": "DROP",
               "n_seeds": 5, "reason": ""},
              {"candidate": "cMV", "base_fingerprint": "fp_bbbbbbbb2222", "s1_ipsae": "PASS",
               "s1_in_pool": True, "s1_axis2_highconf": True, "s1_ipsae_veto_policy": "drop", "s05": "PASS",
               "n_seeds": 5, "reason": ""}]
        mv_sum = labeling.summarize_labels(mv)
        assert mv_sum["s1_ipsae_veto"] == ["cMV@fp_aaaaa"], mv_sum    # 指纹前 8 位
        assert mv_sum["multi_version_candidates"] == {"cMV": ["fp_aaaaaaaa1111", "fp_bbbbbbbb2222"]}, mv_sum
        # f3c) YAML 裸写 off 会被解析成布尔 false（v0.9.32 P2）：按 off 处理；true 明确报错
        bare = json.loads(json.dumps(scn.data))
        bare["gates"]["s1"]["ipsae_veto"] = False
        scn_bare = Scenario.load(_write_scene(tmp, bare, name="ipsae-demo"), overrides={"SELFTEST_TMP": tmp})
        assert scn_bare.get("gates", "s1", "ipsae_veto") == "off", scn_bare.data["gates"]["s1"]
        bare["gates"]["s1"]["ipsae_veto"] = True
        _expect_error(Scenario.load, _write_scene(tmp, bare, name="ipsae-demo"),
                      needle="布尔 true", what="ipsae_veto 写成布尔 true", overrides={"SELFTEST_TMP": tmp})
        scn.data["gates"]["s1"].pop("ipsae_veto")

        # f4) 未确认旧登记 + S1 门（v0.9.31 P1）：4 条新结果齐、1 条旧复用记录对应文件缺失（未确认）→
        #     三列全空、不进 veto / review 汇总（修复前：前两列空、第三列照写 PASS / DROP）
        for s in (1000, 1001, 1002, 1003):
            mk("cUNC", 0.3, seeds=(s,))
        ev_unc = os.path.join(tmp, "ev_unc.jsonl")
        new_rows = [{"job_name": "cUNC", "id": "cUNC", "protocol": "s05", "engine_key": "primary",
                     "assembly": "binary", "seed": s, "reused": False} for s in (1000, 1001, 1002, 1003)]
        legacy_row = {"job_name": "cUNC_old", "id": "cUNC", "protocol": "s05", "engine_key": "primary",
                      "assembly": "binary", "reused": True, "result_path": os.path.join(tmp, "ghost_unc.json")}
        with open(ev_unc, "w", encoding="utf-8") as fh:
            for r in new_rows + [legacy_row]:
                fh.write(json.dumps(r) + "\n")
        thr_unc = dict(thr_s1, protocol={"name": "s05", "seeds": [1000, 1001, 1002, 1003]})
        unc = labeling.label(scn, thr_unc, [pat], requests=[ev_unc])[0]
        assert unc["n_readings"] == 4 and unc["s05"] == "PASS" and unc["ipsae"] == "PASS", unc   # 分诊列保留
        assert unc["s1_in_pool"] is None and unc["s1_axis2_highconf"] is None and unc["s1_ipsae"] is None, unc
        unc_sum = labeling.summarize_labels([unc])
        assert unc_sum["s1_ipsae_veto"] == [] and unc_sum["s1_ipsae_review"] == [], unc_sum
        # 对照：去掉旧记录 → 三列恢复（证明留空来自未确认旧记录，而非别的原因）
        with open(ev_unc, "w", encoding="utf-8") as fh:
            for r in new_rows:
                fh.write(json.dumps(r) + "\n")
        unc2 = labeling.label(scn, thr_unc, [pat], requests=[ev_unc])[0]
        assert unc2["s1_in_pool"] is True and unc2["s1_ipsae"] == "PASS", unc2

        # g) geometry：min_ipsae 判门（缺 PAE → INCOMPLETE，不静默放行）；variant 决定口径；只报告不判门
        def geo_scene(criteria: Dict[str, Any], ipsae_cfg: Dict[str, Any], name: str) -> Scenario:
            dd = _synthetic_scenario_dict()
            dd["geometry"] = {"enabled": True, "contact_cutoff": 5.0, "criteria": criteria, "ipsae": ipsae_cfg}
            dd["id"] = name
            return Scenario.load(_write_scene(tmp, dd, name=name), overrides={"SELFTEST_TMP": tmp})

        recs = geometry.collect_records(geo_scene({"min_ipsae": 0.2}, {"variant": "max"}, "ipsae-geo1"), out,
                                        engine_key="primary")
        assert all(r["full_data"] for r in recs if r["job"] not in ("cNOPAE", "cPART")) and \
            next(r for r in recs if r["job"] == "cNOPAE")["full_data"] is None and \
            next(r for r in recs if r["job"] == "cPART" and r["seed"] == 1004)["full_data"] is None, recs
        by = {s["candidate"]: s for s in geometry.evaluate_batch(
            geo_scene({"min_ipsae": 0.2}, {"variant": "max"}, "ipsae-geo2"), recs)[1]}
        # 候选级汇总读数保留 3 位小数 → 与闭式解按 1e-3 比较
        assert by["cOK"]["geometry_status"] == "PASS" and abs(by["cOK"]["ipsae"] - _ipsae_expected(0.3)) < 1e-3, by["cOK"]
        assert by["cLOW"]["geometry_status"] == "FAIL" and "min_ipsae(" in by["cLOW"]["fails"], by["cLOW"]
        assert by["cNOPAE"]["geometry_status"] == "INCOMPLETE" and "min_ipsae(no_full_data" in by["cNOPAE"]["missing"], by["cNOPAE"]
        assert by["cDIR"]["geometry_status"] == "PASS" and abs(by["cDIR"]["ipsae"] - _ipsae_expected(0.3)) < 1e-3, by["cDIR"]
        asym = {s["candidate"]: s for s in geometry.evaluate_batch(
            geo_scene({"min_ipsae": 0.2}, {"variant": "asym"}, "ipsae-geo3"), recs)[1]}
        assert asym["cDIR"]["geometry_status"] == "FAIL" and abs(asym["cDIR"]["ipsae"] - _ipsae_expected(4.0)) < 1e-3, asym["cDIR"]
        rep = {s["candidate"]: s for s in geometry.evaluate_batch(
            geo_scene({"min_ipsae": None}, {"variant": "max", "report": True}, "ipsae-geo4"), recs)[1]}
        assert rep["cLOW"]["geometry_status"] == "PASS" and abs(rep["cLOW"]["ipsae"] - _ipsae_expected(4.0)) < 1e-3, rep["cLOW"]
        assert rep["cNOPAE"]["geometry_status"] == "PASS" and rep["cNOPAE"].get("ipsae") is None \
            and "no_full_data" in rep["cNOPAE"]["ipsae_missing"], rep["cNOPAE"]
        assert "ipsae" in geometry.SUMMARY_FIELDS and "ipsae_max" in geometry.SAMPLE_FIELDS

        # h) PAE 政策：引擎声明 pae_required_min_seeds 且协议 seed 数达到阈值 → 请求清单标注 pae_required，
        #    cache --requests 登记时核验（缺 PAE 拒绝）；未达阈值不启用；inputs_glob 模式只计数不拒绝
        from . import engine_inputs as EI
        from . import identity
        from . import scheduling as SCH
        data_p = _synthetic_scenario_dict()
        data_p["id"] = "pae-policy"
        data_p["engines"]["primary"]["pae_required_min_seeds"] = 5
        data_p["engines"]["primary"]["pae_run_flag"] = "--need_atom_confidence true"
        data_p["gates"] = {"s05": {"discard": 0.5, "review": 0.8, "source": "s00"}, "s1": {"source": "s00"}}
        data_p["scheduling"] = {"protocols": {"s05": {"initial_seeds": 5}}}
        scn_p = Scenario.load(_write_scene(tmp, data_p, name="pae-policy"), overrides={"SELFTEST_TMP": tmp})
        cand_p = os.path.join(tmp, "cand_pae.csv")
        with open(cand_p, "w", encoding="utf-8") as fh:
            fh.write("id,sequence\npx,M" + "A" * 109 + "\n")
        plan_p = SCH.plan(scn_p, cand_p, os.path.join(tmp, "plan_p"), protocol="s05")
        assert plan_p["pae_required_jobs"] == 5 and plan_p["pae_run_flag"] == "--need_atom_confidence true", plan_p
        with open(plan_p["requests"], encoding="utf-8") as fh:
            req_rows = [json.loads(line) for line in fh if line.strip()]
        assert len(req_rows) == 5 and all(r["pae_required"] and r["pae_run_flag"] for r in req_rows), req_rows

        def pae_result(row: Dict[str, Any], with_pae: bool, root: str) -> str:
            dd = os.path.join(tmp, root, "primary_out", "g0", row["job_name"], f"seed_{row['seed']}", "predictions")
            os.makedirs(dd, exist_ok=True)
            with open(os.path.join(dd, f"{row['job_name']}_summary_confidence_sample_0.json"), "w") as fh:
                json.dump({"iptm": 0.9}, fh)
            _write_mmcif(os.path.join(dd, f"{row['job_name']}_sample_0.cif"), chains)
            if with_pae:
                _write_full_data(os.path.join(dd, f"{row['job_name']}_full_data_sample_0.json"), chains, 0.3, 4.0)
            return os.path.join(dd, f"{row['job_name']}_summary_confidence_sample_0.json")

        p0 = pae_result(req_rows[0], with_pae=False, root="pae_out")
        reg_glob = os.path.join(tmp, "pae_out", "**", "*summary_confidence_sample_0.json")
        _expect_error(identity.register, scn_p, os.path.join(tmp, "cache_no"), engine_key="primary",
                      protocol="s05", results_glob=reg_glob, requests=[plan_p["requests"]],
                      needle="PAE 政策", what="缺 PAE 登记")
        _write_full_data(os.path.join(os.path.dirname(p0), f"{req_rows[0]['job_name']}_full_data_sample_0.json"),
                         chains, 0.3, 4.0)
        reg = identity.register(scn_p, os.path.join(tmp, "cache_ok"), engine_key="primary", protocol="s05",
                                results_glob=reg_glob, requests=[plan_p["requests"]])
        assert reg["registered"] == 1 and "通过" in reg["pae_check"], reg
        # inputs_glob 模式：缺 PAE 只计数、不拒绝（历史结果无法事后补算）
        p1 = pae_result(req_rows[1], with_pae=False, root="pae_out2")
        reg2 = identity.register(scn_p, os.path.join(tmp, "cache_legacy"), engine_key="primary", protocol="s05",
                                 results_glob=p1, inputs_glob=req_rows[1]["input"])
        assert reg2["registered"] == 1 and reg2.get("pae_missing_n") == 1 and "无法参与 ipSAE" in reg2["pae_check"], reg2
        # 未达阈值（3 seeds 协议）：无政策，缺 PAE 也登记，且请求清单不标注
        data_p["engines"]["primary"]["pae_required_min_seeds"] = None
        data_p["protocols"]["s05"]["seeds"] = 3
        data_p["scheduling"]["protocols"]["s05"]["initial_seeds"] = 3
        data_p["id"] = "pae-policy3"
        scn_p3 = Scenario.load(_write_scene(tmp, data_p, name="pae-policy3"), overrides={"SELFTEST_TMP": tmp})
        plan_p3 = SCH.plan(scn_p3, cand_p, os.path.join(tmp, "plan_p3"), protocol="s05")
        assert plan_p3["pae_required_jobs"] == 0 and plan_p3["pae_run_flag"] is None, plan_p3
        with open(plan_p3["requests"], encoding="utf-8") as fh:
            rows3 = [json.loads(line) for line in fh if line.strip()]
        assert all("pae_required" not in r for r in rows3), rows3
        pae_result(rows3[0], with_pae=False, root="pae_out3")
        reg3 = identity.register(scn_p3, os.path.join(tmp, "cache_p3"), engine_key="primary", protocol="s05",
                                 results_glob=os.path.join(tmp, "pae_out3", "**", "*summary_confidence_sample_0.json"),
                                 requests=[plan_p3["requests"]])
        assert reg3["registered"] == 1 and "pae_check" not in reg3, reg3

        # h2) PAE 有效性核验（v0.9.17 P2）：`{}` / 损坏 JSON / 非方阵在登记时即拒绝（不再到打标才发现）；
        #     token_pair_pae 键名同样被接受。v0.9.18：矩阵**内部**的字符串 / NaN 同样登记即拒（不再只看行首元素）
        p2 = pae_result(req_rows[2], with_pae=False, root="pae_out")
        fd2 = os.path.join(os.path.dirname(p2), f"{req_rows[2]['job_name']}_full_data_sample_0.json")
        good_fd = json.load(open(os.path.join(os.path.dirname(p0),
                                              f"{req_rows[0]['job_name']}_full_data_sample_0.json")))
        bad_inner = json.loads(json.dumps(good_fd))
        bad_inner["token_pair_pae"][1][2] = "0.3"          # 方阵内部的字符串
        bad_nan = json.loads(json.dumps(good_fd))
        bad_nan["token_pair_pae"][1][2] = float("nan")     # 方阵内部的 NaN
        for junk in ("{}", "{truncated", json.dumps({"pae": [[0.1, 0.2], [0.3]]}),
                     json.dumps(bad_inner), json.dumps(bad_nan)):
            with open(fd2, "w", encoding="utf-8") as fh:
                fh.write(junk)
            _expect_error(identity.register, scn_p, os.path.join(tmp, "cache_h2"), engine_key="primary",
                          protocol="s05", results_glob=reg_glob, requests=[plan_p["requests"]],
                          needle="有效方阵", what=f"无效 PAE 登记（{junk[:10]}）")
        with open(fd2, "w", encoding="utf-8") as fh:
            json.dump({"token_pair_pae": good_fd["token_pair_pae"]}, fh)
        reg_h2 = identity.register(scn_p, os.path.join(tmp, "cache_h2"), engine_key="primary", protocol="s05",
                                   results_glob=reg_glob, requests=[plan_p["requests"]])
        assert reg_h2["registered"] == 2 and "通过" in reg_h2["pae_check"], reg_h2

        # i) PAE 覆盖下限（P2）：5 个 seed 只有 1 个带 PAE → INCOMPLETE + S1 信号为空（不是带着少数 seed 的 PASS）
        mk("cCOV", 0.3, seeds=(1000, 1001, 1002, 1003, 1004))
        for s in (1001, 1002, 1003, 1004):
            os.remove(os.path.join(out, "primary_out", "shard_g0", "cCOV", f"seed_{s}", "predictions",
                                   "cCOV_full_data_sample_0.json"))
        cov_rows = {r["candidate"]: r for r in labeling.label(scn, thr, [pat])}
        cr = cov_rows["cCOV"]
        assert cr["n_seeds"] == 5 and cr["n_ipsae_seeds"] == 1, cr
        assert cr["s05"] == "INCOMPLETE" and cr["s05_iptm"] is None, cr
        assert cr["s1_in_pool"] is None and cr["s1_axis2_highconf"] is None, cr
        assert "覆盖不足" in cr["reason"] and "1/5" in cr["reason"], cr
        # 对照：4/5 覆盖（cPART）≥ 默认下限 0.6 → 仍 PASS（既有行为不变）
        assert cov_rows["cPART"]["s05"] == "PASS", cov_rows["cPART"]

        # j) min 口径与口径列：cDIR 两方向 0.090 / 0.946 → max=0.946、asym=0.090、min=0.090，中位全部并排输出
        rows_f = {r["candidate"]: r for r in labeling.label(scn, thr, [pat])}
        drc = rows_f["cDIR"]
        assert abs(drc["median_ipsae_max"] - _ipsae_expected(0.3)) < 1e-6, drc
        assert abs(drc["median_ipsae_asym"] - _ipsae_expected(4.0)) < 1e-6, drc
        assert abs(drc["median_ipsae_min"] - _ipsae_expected(4.0)) < 1e-6, drc
        assert drc["ipsae_variant"] == "max" and abs(drc["median_ipsae"] - _ipsae_expected(0.3)) < 1e-6, drc
        assert "ipsae_min" in geometry.SAMPLE_FIELDS and "ipsae_min" in geometry.SUMMARY_FIELDS
        with open(csv_path, encoding="utf-8") as fh:
            hdr = fh.readline().split(",")
        for col in ("ipsae_variant", "median_ipsae_max", "median_ipsae_asym", "median_ipsae_min"):
            assert col in hdr, hdr

        # k) ipSAE 原料随缓存登记与复用校验（P1-b）：登记行带 pae/structure 路径+sha；复用时核验内容与解析一致
        cand_k = os.path.join(tmp, "cand_k.csv")
        with open(cand_k, "w", encoding="utf-8") as fh:
            fh.write("id,sequence\nrj,M" + "A" * 106 + "GGG\n")
        plan_k = SCH.plan(scn, cand_k, os.path.join(tmp, "plan_k"), protocol="s05")
        req_k = [json.loads(line) for line in open(plan_k["requests"], encoding="utf-8") if line.strip()]
        assert plan_k["pae_required_jobs"] == 0  # 本引擎没声明 PAE 政策，但 ipSAE 门启用 → 原料仍强制登记
        for req in req_k:
            dd = os.path.join(tmp, "k_out", "primary_out", "g0", req["job_name"], f"seed_{req['seed']}", "predictions")
            os.makedirs(dd, exist_ok=True)
            with open(os.path.join(dd, f"{req['job_name']}_summary_confidence_sample_0.json"), "w") as fh:
                json.dump({"iptm": 0.9}, fh)
            _write_mmcif(os.path.join(dd, f"{req['job_name']}_sample_0.cif"), chains)
            _write_full_data(os.path.join(dd, f"{req['job_name']}_full_data_sample_0.json"), chains, 0.3, 4.0)
        reg_k = identity.register(scn, os.path.join(tmp, "cache_k"), engine_key="primary", protocol="s05",
                                  results_glob=os.path.join(tmp, "k_out", "**", "*summary_confidence_sample_0.json"),
                                  requests=[plan_k["requests"]])
        assert reg_k["registered"] == 5, reg_k
        crow = next(json.loads(line) for line in open(reg_k["cache"], encoding="utf-8") if line.strip())
        assert crow.get("pae_path") and crow.get("pae_sha256") and crow.get("structure_path"), crow
        # evaluation 清单（reused 行带原料字段，schedule 同样透传）
        ev_k = os.path.join(tmp, "ev_k.jsonl")
        crow_all = [json.loads(line) for line in open(reg_k["cache"], encoding="utf-8") if line.strip()]
        by_key = {(c["job_name"], c["seed"]): c for c in crow_all}
        with open(ev_k, "w", encoding="utf-8") as fh:
            for req in req_k:
                c = by_key[(req["job_name"], req["seed"])]
                fh.write(json.dumps({**req, "reused": True, "result_path": c["result_path"],
                                     "result_sha256": c["result_sha256"],
                                     "pae_path": c["pae_path"], "pae_sha256": c["pae_sha256"],
                                     "structure_path": c["structure_path"], "structure_sha256": c["structure_sha256"]},
                                    ensure_ascii=False, sort_keys=True) + "\n")
        glob_k = os.path.join(tmp, "k_out", "**", "*summary_confidence_sample_0.json")
        rows_k = {r["candidate"]: r for r in labeling.label(scn, thr, [glob_k], requests=[ev_k])}
        assert rows_k["rj"]["n_ipsae_seeds"] == 5 and rows_k["rj"]["s05"] == "PASS", rows_k["rj"]
        # 篡改 PAE 内容（summary 与清单都不动）→ 拒绝打标
        pae0 = crow_all[0]["pae_path"]
        keep = json.load(open(pae0))
        tampered = json.loads(json.dumps(keep))
        tampered["token_pair_pae"][0][1] = 31.0
        json.dump(tampered, open(pae0, "w"))
        _expect_error(labeling.reused_assets, [ev_k], needle="内容已改变", what="篡改 PAE")
        json.dump(keep, open(pae0, "w"))
        # 改名 / 删除已登记的 PAE → 都按「登记的原料文件缺失」拒绝
        #（否则删掉或挪走 PAE 即可把 DROP 洗成 ipTM-only 的 PASS；恢复文件或重新登记后才能打标）
        os.rename(pae0, pae0 + ".bak")
        _expect_error(labeling.label, scn, thr, [glob_k], requests=[ev_k],
                      needle="登记的 PAE 文件缺失", what="PAE 被改名")
        os.rename(pae0 + ".bak", pae0)
        os.remove(pae0)
        _expect_error(labeling.label, scn, thr, [glob_k], requests=[ev_k],
                      needle="登记的 PAE 文件缺失", what="PAE 被删除")

        # l) 旧格式缓存（v0.9.17 P1）：只登记 summary、未登记 ipSAE 原料的复用作业——磁盘上的 PAE 未经
        #    登记核验，不参与 ipSAE 打标（ipTM 照常复用）；重新登记（原料进清单）后恢复参与
        data_l = _synthetic_scenario_dict()
        data_l["geometry"] = {"enabled": True, "contact_cutoff": 5.0,
                              "ipsae": {"variant": "max", "min_seed_coverage": 0.6}}
        data_l["gates"] = {"s05": {"discard": 0.5, "review": 0.8, "source": "manual",
                                   "ipsae": {"primary": {"binary": {"discard": 0.2, "review": 0.25,
                                                                    "variant": "max"}}}},
                           "s1": {"source": "s00"}}
        data_l["id"] = "ipsae-reuse"
        scn_l = Scenario.load(_write_scene(tmp, data_l, name="ipsae-reuse"), overrides={"SELFTEST_TMP": tmp})
        inp_l = os.path.join(tmp, "rk_inputs.json")
        with open(inp_l, "w", encoding="utf-8") as fh:
            json.dump({"name": "rk", "modelSeeds": [1000, 1001, 1002, 1003, 1004]}, fh)
        for s in range(1000, 1005):
            dd = os.path.join(tmp, "l_out", "primary_out", "g0", "rk", f"seed_{s}", "predictions")
            os.makedirs(dd, exist_ok=True)
            with open(os.path.join(dd, "rk_summary_confidence_sample_0.json"), "w") as fh:
                json.dump({"iptm": 0.9}, fh)
            _write_mmcif(os.path.join(dd, "rk_sample_0.cif"), chains)
            _write_full_data(os.path.join(dd, "rk_full_data_sample_0.json"), chains, 4.0, 4.0)  # max ≈ 0.090
        reg_l = identity.register(scn_l, os.path.join(tmp, "cache_l"), engine_key="primary", protocol="s05",
                                  results_glob=os.path.join(tmp, "l_out", "**", "*summary_confidence_sample_0.json"),
                                  inputs_glob=inp_l)
        assert reg_l["registered"] == 5, reg_l
        cache_l_rows = [json.loads(line) for line in open(reg_l["cache"], encoding="utf-8") if line.strip()]
        assert all(r.get("pae_path") for r in cache_l_rows), cache_l_rows
        bfp_l = {r["base_fingerprint"] for r in cache_l_rows}
        assert len(bfp_l) == 1, bfp_l

        def reuse_manifest(path: str, *, with_assets: bool) -> None:
            with open(path, "w", encoding="utf-8") as fh:
                for r in cache_l_rows:
                    row = {"job_name": r["job_name"], "id": "rk", "protocol": "s05", "engine_key": "primary",
                           "assembly": "binary", "seed": r["seed"], "base_fingerprint": r["base_fingerprint"],
                           "fingerprint": r["fingerprint"], "reused": True,
                           "result_path": r["result_path"], "result_sha256": r["result_sha256"]}
                    if with_assets:
                        row.update({"pae_path": r["pae_path"], "pae_sha256": r["pae_sha256"],
                                    "structure_path": r["structure_path"], "structure_sha256": r["structure_sha256"]})
                    fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

        ev_old = os.path.join(tmp, "ev_l_old.jsonl")  # 旧格式：只有 summary 哈希（v0.9.15 及更早的缓存行）
        reuse_manifest(ev_old, with_assets=False)
        ev_new = os.path.join(tmp, "ev_l_new.jsonl")  # 重新登记后的清单：PAE + 结构一并核验
        reuse_manifest(ev_new, with_assets=True)
        thr_l = dict(thr, scenario="ipsae-reuse")
        glob_l = os.path.join(tmp, "l_out", "**", "*summary_confidence_sample_0.json")
        r_old = {r["candidate"]: r for r in labeling.label(scn_l, thr_l, [glob_l], requests=[ev_old])}
        o_row = r_old["rk"]
        # 磁盘 PAE 会让 ipSAE-max ≈ 0.090（DROP），但旧缓存没登记原料 → 不许用它打标：INCOMPLETE 而非 PASS/DROP
        assert o_row["median_iptm"] == 0.9 and o_row["s05_iptm"] is None and o_row["s05"] == "INCOMPLETE", o_row
        assert o_row["s1_in_pool"] is None and o_row["s1_axis2_highconf"] is None, o_row
        assert "no_registered_assets" in o_row["reason"] and "重新 cache 登记" in o_row["reason"], o_row
        assert o_row["ipsae_missing_seeds"] == "1000,1001,1002,1003,1004", o_row
        r_new = {r["candidate"]: r for r in labeling.label(scn_l, thr_l, [glob_l], requests=[ev_new])}
        n_row = r_new["rk"]
        # 重新登记（原料进清单并核验）后参与：ipSAE-max ≈ 0.090 → ipTM PASS、ipSAE DROP、总标签 DROP
        assert n_row["n_ipsae_seeds"] == 5 and n_row["s05_iptm"] == "PASS" \
            and n_row["ipsae"] == "DROP" and n_row["s05"] == "DROP", n_row
        assert abs(n_row["median_ipsae"] - _ipsae_expected(4.0)) < 1e-6, n_row
        # geometry 侧同步排除：旧缓存记录的 full_data 被剥离（不参与 min_ipsae / report）
        recs_old = geometry.collect_records(scn_l, os.path.join(tmp, "l_out"), engine_key="primary",
                                            requests=[ev_old])
        assert all(r["full_data"] is None for r in recs_old if not r["missing_result"]), recs_old
        recs_new = geometry.collect_records(scn_l, os.path.join(tmp, "l_out"), engine_key="primary",
                                            requests=[ev_new])
        assert all(r["full_data"] for r in recs_new if not r["missing_result"]), recs_new

        # m) 相对路径不误报（v0.9.17 P2）：登记的是绝对路径，相对 --results 解析出相对 full_data/结构——
        #    比较前统一规范化，同一文件不再被误报「与登记不一致」
        asset_m = labeling.reused_assets([ev_new])
        c0 = cache_l_rows[0]
        labeling.check_reused_assets({"summary_path": os.path.relpath(c0["result_path"]),
                                      "full_data": os.path.relpath(c0["pae_path"]),
                                      "structure": os.path.relpath(c0["structure_path"])}, asset_m)
        cwd0 = os.getcwd()
        os.chdir(tmp)
        try:
            r_rel = {r["candidate"]: r for r in labeling.label(
                scn_l, thr_l, ["l_out/**/*summary_confidence_sample_0.json"], requests=[ev_new])}
        finally:
            os.chdir(cwd0)
        assert r_rel["rk"]["s05"] == "DROP" and r_rel["rk"]["n_ipsae_seeds"] == 5, r_rel["rk"]

        # n) min_seed_coverage: null（v0.9.17 P2）→ 按默认 0.6 解释，不再 float(None) 崩溃
        data_nl = json.loads(json.dumps(data_l))
        data_nl["geometry"]["ipsae"]["min_seed_coverage"] = None
        data_nl["id"] = "ipsae-covnull"
        scn_nl = Scenario.load(_write_scene(tmp, data_nl, name="ipsae-covnull"), overrides={"SELFTEST_TMP": tmp})
        mk("cNUL60", 0.3, seeds=(1000, 1001, 1002, 1003, 1004))  # 3/5 可判 = 0.6 → 仍 PASS
        for s in (1003, 1004):
            os.remove(os.path.join(out, "primary_out", "shard_g0", "cNUL60", f"seed_{s}", "predictions",
                                   "cNUL60_full_data_sample_0.json"))
        mk("cNUL40", 0.3, seeds=(1000, 1001, 1002, 1003, 1004))  # 2/5 < 0.6 → INCOMPLETE 覆盖不足
        for s in (1002, 1003, 1004):
            os.remove(os.path.join(out, "primary_out", "shard_g0", "cNUL40", f"seed_{s}", "predictions",
                                   "cNUL40_full_data_sample_0.json"))
        r_nl = {r["candidate"]: r for r in labeling.label(scn_nl, dict(thr, scenario="ipsae-covnull"), [pat])}
        assert r_nl["cNUL60"]["s05"] == "PASS" and r_nl["cNUL60"]["n_ipsae_seeds"] == 3, r_nl["cNUL60"]
        assert r_nl["cNUL40"]["s05"] == "INCOMPLETE" and "覆盖不足" in r_nl["cNUL40"]["reason"] \
            and "2/5" in r_nl["cNUL40"]["reason"], r_nl["cNUL40"]

        # o) 同名同 seed 的历史复跑保留全部批次（v0.9.18 P1）：两批登记都进清单 → 读数合并（同 seed 取中位），
        #    标签不随清单传入顺序翻转；单独任一批的标签各不相同，合并后取中位
        import csv
        data_o = _synthetic_scenario_dict()
        data_o["gates"] = {"s05": {"discard": 0.5, "review": 0.8, "source": "manual"}, "s1": {"source": "s00"}}
        data_o["id"] = "ipsae-rerun"
        scn_o = Scenario.load(_write_scene(tmp, data_o, name="ipsae-rerun"), overrides={"SELFTEST_TMP": tmp})
        inp_o = os.path.join(tmp, "rk2_inputs.json")
        with open(inp_o, "w", encoding="utf-8") as fh:
            json.dump({"name": "rk2", "modelSeeds": [1000, 1001, 1002, 1003, 1004]}, fh)
        for root_o, iptm_o in (("rerun_a", 0.9), ("rerun_b", 0.2)):
            for s in range(1000, 1005):
                dd = os.path.join(tmp, root_o, "primary_out", "g0", "rk2", f"seed_{s}", "predictions")
                os.makedirs(dd, exist_ok=True)
                with open(os.path.join(dd, "rk2_summary_confidence_sample_0.json"), "w") as fh:
                    json.dump({"iptm": iptm_o}, fh)
        reg_a = identity.register(scn_o, os.path.join(tmp, "cache_a"), engine_key="primary", protocol="s05",
                                  results_glob=os.path.join(tmp, "rerun_a", "**", "*summary_confidence_sample_0.json"),
                                  inputs_glob=inp_o)
        reg_b = identity.register(scn_o, os.path.join(tmp, "cache_b"), engine_key="primary", protocol="s05",
                                  results_glob=os.path.join(tmp, "rerun_b", "**", "*summary_confidence_sample_0.json"),
                                  inputs_glob=inp_o)
        rows_a = [json.loads(line) for line in open(reg_a["cache"], encoding="utf-8") if line.strip()]
        rows_b = [json.loads(line) for line in open(reg_b["cache"], encoding="utf-8") if line.strip()]
        assert rows_a[0]["fingerprint"] == rows_b[0]["fingerprint"], (rows_a[0], rows_b[0])  # 同输入复跑：指纹相同

        def rerun_ev(path: str, first: list, second: list) -> None:
            with open(path, "w", encoding="utf-8") as fh:
                for batch in (first, second):
                    for r in batch:
                        fh.write(json.dumps({"job_name": r["job_name"], "id": "rk2", "protocol": "s05",
                                             "engine_key": "primary", "assembly": "binary", "seed": r["seed"],
                                             "fingerprint": r["fingerprint"], "base_fingerprint": r["base_fingerprint"],
                                             "reused": True, "result_path": r["result_path"],
                                             "result_sha256": r["result_sha256"]},
                                            ensure_ascii=False, sort_keys=True) + "\n")

        ev_ab = os.path.join(tmp, "ev_o_ab.jsonl")
        ev_ba = os.path.join(tmp, "ev_o_ba.jsonl")
        rerun_ev(ev_ab, rows_a, rows_b)  # A 批在前
        rerun_ev(ev_ba, rows_b, rows_a)  # 交换顺序
        thr_o = dict(thr, scenario="ipsae-rerun")
        glob_o = [os.path.join(tmp, "rerun_a", "**", "*summary_confidence_sample_0.json"),
                  os.path.join(tmp, "rerun_b", "**", "*summary_confidence_sample_0.json")]
        r_ab = {r["candidate"]: r for r in labeling.label(scn_o, thr_o, glob_o, requests=[ev_ab])}
        r_ba = {r["candidate"]: r for r in labeling.label(scn_o, thr_o, glob_o, requests=[ev_ba])}
        for rr in (r_ab["rk2"], r_ba["rk2"]):
            assert rr["n_readings"] == 10 and rr["n_seeds"] == 5, rr          # 两批 10 份读数全部参与
            assert rr["s05_iptm"] == "REVIEW" and rr["s05"] == "REVIEW", rr   # 每 seed 中位 (0.9+0.2)/2=0.55 → REVIEW
            assert rr["median_iptm"] == 0.55, rr
        assert r_ab["rk2"]["median_iptm"] == r_ba["rk2"]["median_iptm"], (r_ab["rk2"], r_ba["rk2"])  # 顺序无关
        ev_a = os.path.join(tmp, "ev_o_a.jsonl")
        rerun_ev(ev_a, rows_a, [])
        ev_b = os.path.join(tmp, "ev_o_b.jsonl")
        rerun_ev(ev_b, [], rows_b)
        r_a = {r["candidate"]: r for r in labeling.label(scn_o, thr_o, glob_o[:1], requests=[ev_a])}
        r_b = {r["candidate"]: r for r in labeling.label(scn_o, thr_o, glob_o[1:], requests=[ev_b])}
        assert r_a["rk2"]["s05"] == "PASS" and r_b["rk2"]["s05"] == "DROP", (r_a["rk2"], r_b["rk2"])
        # geometry 同步：两批的记录都在（每份文件一条），同一 (作业, seed) 两条
        recs_o = geometry.collect_records(scn_o, os.path.join(tmp, "rerun_a"), engine_key="primary",
                                          requests=[ev_ab])
        assert len(recs_o) == 10 and sum(1 for r in recs_o if r["seed"] == 1000) == 2, recs_o

        # p) 跨协议清单合并按登记行认领（v0.9.18 P1）：s05 打标混入同名同 seed 的 s1 旧清单 →
        #    s1 批次各归 s1 组（协议 × 作业 × seed × 已登记路径），s05 读数不被稀释、标签不漂移
        # 先给 s05 批次补 PAE/结构原料（rerun_a 场景无 ipSAE 线，文件本就没有——补齐让 ipSAE 轴可算）
        for r in rows_a:
            dd = os.path.dirname(r["result_path"])
            _write_mmcif(os.path.join(dd, "rk2_sample_0.cif"), chains)
            _write_full_data(os.path.join(dd, "rk2_full_data_sample_0.json"), chains, 0.3, 4.0)
        ev_s05 = os.path.join(tmp, "ev_p_s05.jsonl")
        with open(ev_s05, "w", encoding="utf-8") as fh:
            for r in rows_a:
                dd = os.path.dirname(r["result_path"])
                pae_p = os.path.join(dd, "rk2_full_data_sample_0.json")
                st_p = os.path.join(dd, "rk2_sample_0.cif")
                # 声明了配套文件路径就必须带有效哈希（v0.9.36 P2-§4.1）：真实 plan 产出的行都带
                fh.write(json.dumps({"job_name": r["job_name"], "id": "rk2", "protocol": "s05",
                                     "engine_key": "primary", "assembly": "binary", "seed": r["seed"],
                                     "fingerprint": r["fingerprint"], "base_fingerprint": r["base_fingerprint"],
                                     "reused": True, "result_path": r["result_path"],
                                     "result_sha256": r["result_sha256"],
                                     "pae_path": pae_p, "pae_sha256": identity.file_sha256(pae_p),
                                     "structure_path": st_p, "structure_sha256": identity.file_sha256(st_p)},
                                    ensure_ascii=False, sort_keys=True) + "\n")
        data_p2 = json.loads(json.dumps(data_o))
        data_p2["geometry"] = {"enabled": True, "contact_cutoff": 5.0,
                               "ipsae": {"variant": "max", "min_seed_coverage": 0.6}}
        data_p2["gates"] = {"s05": {"discard": 0.5, "review": 0.8, "source": "manual",
                                    "ipsae": {"primary": {"binary": {"discard": 0.2, "review": 0.25,
                                                                     "variant": "max"}}}},
                            "s1": {"source": "s00"}}
        data_p2["id"] = "ipsae-mixed"
        scn_p2 = Scenario.load(_write_scene(tmp, data_p2, name="ipsae-mixed"), overrides={"SELFTEST_TMP": tmp})
        # s1 批次（同作业名同 seed、另一目录、iptm 0.2、protocol=s1）
        for s in range(1000, 1005):
            dd = os.path.join(tmp, "rerun_s1", "primary_out", "g0", "rk2", f"seed_{s}", "predictions")
            os.makedirs(dd, exist_ok=True)
            with open(os.path.join(dd, "rk2_summary_confidence_sample_0.json"), "w") as fh:
                json.dump({"iptm": 0.2}, fh)
            _write_mmcif(os.path.join(dd, "rk2_sample_0.cif"), chains)
            _write_full_data(os.path.join(dd, "rk2_full_data_sample_0.json"), chains, 0.3, 4.0)
        reg_s1 = identity.register(scn_p2, os.path.join(tmp, "cache_s1"), engine_key="primary", protocol="s1",
                                   results_glob=os.path.join(tmp, "rerun_s1", "**", "*summary_confidence_sample_0.json"),
                                   inputs_glob=inp_o)
        rows_s1 = [json.loads(line) for line in open(reg_s1["cache"], encoding="utf-8") if line.strip()]
        ev_s1 = os.path.join(tmp, "ev_p_s1.jsonl")
        with open(ev_s1, "w", encoding="utf-8") as fh:
            for r in rows_s1:
                dd = os.path.dirname(r["result_path"])
                pae_p = os.path.join(dd, "rk2_full_data_sample_0.json")
                st_p = os.path.join(dd, "rk2_sample_0.cif")
                fh.write(json.dumps({"job_name": r["job_name"], "id": "rk2", "protocol": "s1",
                                     "engine_key": "primary", "assembly": "binary", "seed": r["seed"],
                                     "fingerprint": r["fingerprint"], "base_fingerprint": r["base_fingerprint"],
                                     "reused": True, "result_path": r["result_path"],
                                     "result_sha256": r["result_sha256"],
                                     "pae_path": pae_p, "pae_sha256": identity.file_sha256(pae_p),
                                     "structure_path": st_p, "structure_sha256": identity.file_sha256(st_p)},
                                    ensure_ascii=False, sort_keys=True) + "\n")
        thr_p2 = dict(thr, scenario="ipsae-mixed", engine_key="primary")
        # s05 打标（protocol 缺省取表头）：合并的 s1 旧清单不稀释 s05 读数——s1 文件按登记行归属 s1，
        # 行级核对后不放行（作业名回退 / 全集 registered 都拦不住的路径，行级 result_path 核对拦得住）
        r_mix = labeling.label(scn_p2, thr_p2, glob_o[:1], requests=[ev_s05, ev_s1])
        by_proto = {(r["candidate"], r["protocol"]): r for r in r_mix}
        assert set(by_proto) == {("rk2", "s05")}, by_proto.keys()
        s05_row = by_proto[("rk2", "s05")]
        assert s05_row["n_readings"] == 5 and s05_row["median_iptm"] == 0.9 \
            and s05_row["s05"] == "PASS", s05_row          # s05 批次 5 份、0.9 → 不被 s1 的 0.2 稀释
        # v0.9.20 P2：s1 的复用文件不进 s05 的读取输入、不做核验 → 无任何忽略 / 跳过注记
        assert s05_row["n_unregistered"] == 0 and s05_row["reason"] == "", s05_row
        # s1 打标（显式 protocol）读自己的批次：5 份、0.2 → DROP（各归各组，互不串）
        thr_s1 = dict(thr_p2, scenario="ipsae-mixed", engine_key="primary",
                      protocol={"name": "s1", "seeds": [1000, 1001, 1002, 1003, 1004]})
        r_s1 = labeling.label(scn_p2, thr_s1, [], requests=[ev_s05, ev_s1], protocol="s1")
        by_s1 = {(r["candidate"], r["protocol"]): r for r in r_s1}
        assert set(by_s1) == {("rk2", "s1")}, by_s1.keys()
        s1_row = by_s1[("rk2", "s1")]
        assert s1_row["n_readings"] == 5 and s1_row["median_iptm"] == 0.2 \
            and s1_row["s05"] == "DROP", s1_row
        # geometry：protocol 缺省（None）跨协议收集各归各行；指定 s05 只收 s05 批
        recs_p = geometry.collect_records(scn_p2, os.path.join(tmp, "rerun_a"), engine_key="primary",
                                          requests=[ev_s05, ev_s1])
        assert len(recs_p) == 10, recs_p                    # s05 5 条 + s1 5 条（复用文件自动纳入读取）
        assert all(r["full_data"] for r in recs_p if not r["missing_result"]), recs_p
        assert {r["protocol"] for r in recs_p} == {"s05", "s1"}, recs_p
        recs_only = geometry.collect_records(scn_p2, os.path.join(tmp, "rerun_a"), engine_key="primary",
                                             requests=[ev_s05, ev_s1], protocol="s05")
        assert len(recs_only) == 5 and {r["protocol"] for r in recs_only} == {"s05"}, recs_only

        # o2) 新旧缓存混用（v0.9.19 P1）：带原料批次 + 旧格式（只登记 summary）批次同 seed 复跑——
        #     ipSAE 跳过是**逐文件**的：有效批次照常计算（5 个 seed 全可判），跳过只作注记；
        #     标签不随清单传入顺序翻转（修复前：旧批次在前 → ipsae_skip 按 seed 中毒 → 0 可判 → INCOMPLETE）
        data_o2 = _synthetic_scenario_dict()
        data_o2["geometry"] = {"enabled": True, "contact_cutoff": 5.0,
                               "ipsae": {"variant": "max", "min_seed_coverage": 0.6}}
        data_o2["gates"] = {"s05": {"discard": 0.5, "review": 0.8, "source": "manual",
                                    "ipsae": {"primary": {"binary": {"discard": 0.2, "review": 0.25,
                                                                     "variant": "max"}}}},
                            "s1": {"source": "s00"}}
        data_o2["id"] = "ipsae-mixedgen"
        scn_o2 = Scenario.load(_write_scene(tmp, data_o2, name="ipsae-mixedgen"), overrides={"SELFTEST_TMP": tmp})
        for root_o2, iptm_o2, with_pae_o2 in (("mix_v", 0.9, True), ("mix_l", 0.2, False)):
            for s in range(1000, 1005):
                dd = os.path.join(tmp, root_o2, "primary_out", "g0", "rkm", f"seed_{s}", "predictions")
                os.makedirs(dd, exist_ok=True)
                with open(os.path.join(dd, "rkm_summary_confidence_sample_0.json"), "w") as fh:
                    json.dump({"iptm": iptm_o2}, fh)
                _write_mmcif(os.path.join(dd, "rkm_sample_0.cif"), chains)
                if with_pae_o2:
                    _write_full_data(os.path.join(dd, "rkm_full_data_sample_0.json"), chains, 4.0, 4.0)
        ev_o2 = os.path.join(tmp, "ev_o2.jsonl")
        ev_o2_rev = os.path.join(tmp, "ev_o2_rev.jsonl")

        def mixed_rows(reverse: bool) -> list:
            out_rows = []
            batches = [("mix_l", False), ("mix_v", True)]
            if reverse:
                batches = batches[::-1]
            for root_o2, with_pae_o2 in batches:
                for s in range(1000, 1005):
                    sp_o2 = os.path.abspath(os.path.join(
                        tmp, root_o2, "primary_out", "g0", "rkm", f"seed_{s}", "predictions",
                        "rkm_summary_confidence_sample_0.json"))
                    row = {"job_name": "rkm", "id": "rkm", "protocol": "s05", "engine_key": "primary",
                           "assembly": "binary", "seed": s, "fingerprint": f"fpmix-{s}",
                           "base_fingerprint": "bfpmix", "reused": True,
                           "result_path": sp_o2, "result_sha256": None}
                    if with_pae_o2:
                        dd = os.path.dirname(sp_o2)
                        pae_p = os.path.join(dd, "rkm_full_data_sample_0.json")
                        st_p = os.path.join(dd, "rkm_sample_0.cif")
                        # 声明了配套文件路径就必须带有效哈希（v0.9.36 P2-§4.1）
                        row.update({"pae_path": pae_p, "pae_sha256": identity.file_sha256(pae_p),
                                    "structure_path": st_p, "structure_sha256": identity.file_sha256(st_p)})
                    out_rows.append(row)
            return out_rows

        for path_o2, rev in ((ev_o2, False), (ev_o2_rev, True)):
            with open(path_o2, "w", encoding="utf-8") as fh:
                for row in mixed_rows(rev):
                    fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        thr_o2 = dict(thr, scenario="ipsae-mixedgen")
        glob_o2 = [os.path.join(tmp, "mix_v", "**", "*summary_confidence_sample_0.json"),
                   os.path.join(tmp, "mix_l", "**", "*summary_confidence_sample_0.json")]
        r_vl = {r["candidate"]: r for r in labeling.label(scn_o2, thr_o2, glob_o2, requests=[ev_o2])}
        r_lv = {r["candidate"]: r for r in labeling.label(scn_o2, thr_o2, glob_o2, requests=[ev_o2_rev])}
        for rr in (r_vl["rkm"], r_lv["rkm"]):
            # ipSAE 只来自带原料的 mix_v 批（0.090 → DROP）；ipTM 两批合并（每 seed 中位 0.55 → REVIEW）
            assert rr["n_ipsae_seeds"] == 5 and rr["ipsae"] == "DROP" and rr["s05"] == "DROP", rr
            assert rr["n_readings"] == 10 and rr["median_iptm"] == 0.55, rr
            assert "旧登记（登记时无 PAE/结构）的复跑结果未参与" in rr["reason"], rr["reason"]
        assert r_vl["rkm"]["median_ipsae"] == r_lv["rkm"]["median_ipsae"], (r_vl["rkm"], r_lv["rkm"])

        # p2) 其他协议的历史结果不得顶替本轮新作业（v0.9.19 P1）：s05 新作业未返回 + 同名同 seed 的
        #     s1 历史清单 → s1 文件按登记行归属 s1，s05 该 seed 保持「已排期未返回」PENDING（修复前 → DROP）
        for s in range(1000, 1005):
            dd = os.path.join(tmp, "subst_s1", "primary_out", "g0", "rk5", f"seed_{s}", "predictions")
            os.makedirs(dd, exist_ok=True)
            with open(os.path.join(dd, "rk5_summary_confidence_sample_0.json"), "w") as fh:
                json.dump({"iptm": 0.2}, fh)
        ev_new5 = os.path.join(tmp, "ev_p2_new.jsonl")
        with open(ev_new5, "w", encoding="utf-8") as fh:
            for s in range(1000, 1005):
                fh.write(json.dumps({"job_name": "rk5", "id": "rk5", "protocol": "s05", "engine_key": "primary",
                                     "assembly": "binary", "seed": s, "fingerprint": f"fp5-{s}",
                                     "base_fingerprint": "fp5b", "reused": False}, sort_keys=True) + "\n")
        ev_old5 = os.path.join(tmp, "ev_p2_old.jsonl")
        with open(ev_old5, "w", encoding="utf-8") as fh:
            for s in range(1000, 1005):
                fh.write(json.dumps({"job_name": "rk5", "id": "rk5", "protocol": "s1", "engine_key": "primary",
                                     "assembly": "binary", "seed": s, "fingerprint": f"fp5old-{s}",
                                     "base_fingerprint": "fp5oldb", "reused": True,
                                     "result_path": os.path.abspath(os.path.join(
                                         tmp, "subst_s1", "primary_out", "g0", "rk5", f"seed_{s}", "predictions",
                                         "rk5_summary_confidence_sample_0.json")), "result_sha256": None},
                                    sort_keys=True) + "\n")
        data_p5 = json.loads(json.dumps(data_o))
        data_p5["id"] = "ipsae-subst"
        scn_p5 = Scenario.load(_write_scene(tmp, data_p5, name="ipsae-subst"), overrides={"SELFTEST_TMP": tmp})
        r_p5 = labeling.label(scn_p5, dict(thr, scenario="ipsae-subst"), [], requests=[ev_new5, ev_old5],
                              protocol="s05")
        assert len(r_p5) == 1, r_p5
        p5 = r_p5[0]
        # 5 个 seed 全未返回 → INCOMPLETE（已排期但无结果文件；部分返回才走 PENDING）；
        # 修复前：s1 文件被 s05 清单行认领 → 5 份 0.2 读数 → DROP
        assert p5["protocol"] == "s05" and p5["n_readings"] == 0 and p5["s05"] == "INCOMPLETE", p5
        assert "已排期但无结果文件" in p5["reason"] and "已排期未返回" in p5["reason"], p5
        # v0.9.20 P2：s1 复用文件不进 s05 读取（无 foreign 注记）；q) 用例的宽 glob 覆盖仍验证 foreign 兜底
        assert p5["reason"] == "已排期但无结果文件；缺 seed [1000, 1001, 1002, 1003, 1004]（已排期未返回）", p5["reason"]

        # q) 双引擎共用输出目录（v0.9.19 P1）：单引擎评估不得串读——orthogonal 的已登记结果按登记行
        #    归属 orthogonal，本次 primary 评估跳过（修复前：路径索引不校验引擎 → orthogonal 文件
        #    被标成 primary 混入读数；geometry 也多读 5 份）
        data_q = _synthetic_scenario_dict()
        data_q["engines"]["orthogonal"] = {"name": "DemoEngine2", "dialect": "mol", "top_level": "list",
                                           "msa_mode": "query_only", "results": {"layout": "mol1"}}
        data_q["gates"] = {"s05": {"discard": 0.5, "review": 0.8, "source": "manual"}, "s1": {"source": "s00"}}
        data_q["id"] = "ipsae-dual"
        scn_q = Scenario.load(_write_scene(tmp, data_q, name="ipsae-dual"), overrides={"SELFTEST_TMP": tmp})
        inp_q = os.path.join(tmp, "rk6_inputs.json")
        with open(inp_q, "w", encoding="utf-8") as fh:
            json.dump({"name": "rk6", "modelSeeds": [1000, 1001, 1002, 1003, 1004]}, fh)
        for root_q, iptm_q in (("dual_p", 0.9), ("dual_o", 0.2)):
            for s in range(1000, 1005):
                dd = os.path.join(tmp, root_q, "g0", "rk6", f"seed_{s}", "predictions")
                os.makedirs(dd, exist_ok=True)
                with open(os.path.join(dd, "rk6_summary_confidence_sample_0.json"), "w") as fh:
                    json.dump({"iptm": iptm_q}, fh)
        reg_qp = identity.register(scn_q, os.path.join(tmp, "cache_qp"), engine_key="primary", protocol="s05",
                                   results_glob=os.path.join(tmp, "dual_p", "**", "*summary_confidence_sample_0.json"),
                                   inputs_glob=inp_q)
        reg_qo = identity.register(scn_q, os.path.join(tmp, "cache_qo"), engine_key="orthogonal", protocol="s05",
                                   results_glob=os.path.join(tmp, "dual_o", "**", "*summary_confidence_sample_0.json"),
                                   inputs_glob=inp_q)
        rows_qp = [json.loads(line) for line in open(reg_qp["cache"], encoding="utf-8") if line.strip()]
        rows_qo = [json.loads(line) for line in open(reg_qo["cache"], encoding="utf-8") if line.strip()]
        ev_q = os.path.join(tmp, "ev_q.jsonl")
        with open(ev_q, "w", encoding="utf-8") as fh:
            for rows, ekey in ((rows_qp, "primary"), (rows_qo, "orthogonal")):
                for r in rows:
                    fh.write(json.dumps({"job_name": r["job_name"], "id": "rk6", "protocol": "s05",
                                         "engine_key": ekey, "assembly": "binary", "seed": r["seed"],
                                         "fingerprint": r["fingerprint"],
                                         "base_fingerprint": r["base_fingerprint"], "reused": True,
                                         "result_path": r["result_path"], "result_sha256": r["result_sha256"]},
                                        ensure_ascii=False, sort_keys=True) + "\n")
        glob_q = [os.path.join(tmp, "dual_p", "**", "*summary_confidence_sample_0.json"),
                  os.path.join(tmp, "dual_o", "**", "*summary_confidence_sample_0.json")]
        r_q = labeling.label(scn_q, dict(thr, scenario="ipsae-dual"), glob_q, requests=[ev_q],
                             engine_key="primary")
        assert len(r_q) == 1, [dict(r) for r in r_q]          # orthogonal 文件不再生成串读记录
        qr = r_q[0]
        assert qr["engine_key"] == "primary" and qr["n_readings"] == 5 and qr["median_iptm"] == 0.9 \
            and qr["s05"] == "PASS", qr
        assert "其他引擎 / 协议的已登记结果被跳过" in qr["reason"], qr["reason"]
        recs_q = geometry.collect_records(scn_q, tmp, engine_key="primary", requests=[ev_q])
        assert len(recs_q) == 5 and {r["engine_key"] for r in recs_q} == {"primary"}, recs_q

        # s) 跨协议缺失不被盖（v0.9.20 P1）：同一历史作业 s05 与 s1 各计划 5 个 seed、s1 缺 1 个——
        #    合并清单 + 省略 protocol 时 s1 仍 4/5 PENDING（修复前：covered 只按 (job,seed) 记，
        #    s05 的结果盖掉 s1 的缺失标记 → 4/4 PASS）
        for s in range(1000, 1004):  # s1 的 seed 1004 完全没有结果文件
            dd = os.path.join(tmp, "miss_s1", "primary_out", "g0", "rk7", f"seed_{s}", "predictions")
            os.makedirs(dd, exist_ok=True)
            with open(os.path.join(dd, "rk7_summary_confidence_sample_0.json"), "w") as fh:
                json.dump({"iptm": 0.2}, fh)
            _write_mmcif(os.path.join(dd, "rk7_sample_0.cif"), chains)
        for s in range(1000, 1005):  # s05 批次 5 seed 全部有结果（作业名同为 rk7）
            dd = os.path.join(tmp, "miss_s05", "primary_out", "g0", "rk7", f"seed_{s}", "predictions")
            os.makedirs(dd, exist_ok=True)
            with open(os.path.join(dd, "rk7_summary_confidence_sample_0.json"), "w") as fh:
                json.dump({"iptm": 0.9}, fh)
        ev_s05s = os.path.join(tmp, "ev_s_s05.jsonl")
        with open(ev_s05s, "w", encoding="utf-8") as fh:
            for s in range(1000, 1005):
                fh.write(json.dumps({"job_name": "rk7", "id": "rk7", "protocol": "s05", "engine_key": "primary",
                                     "assembly": "binary", "seed": s, "fingerprint": f"fp7-{s}",
                                     "base_fingerprint": "fp7b", "reused": True,
                                     "result_path": os.path.abspath(os.path.join(
                                         tmp, "miss_s05", "primary_out", "g0", "rk7", f"seed_{s}", "predictions",
                                         "rk7_summary_confidence_sample_0.json")), "result_sha256": None},
                                    sort_keys=True) + "\n")
        ev_s1s = os.path.join(tmp, "ev_s_s1.jsonl")
        with open(ev_s1s, "w", encoding="utf-8") as fh:
            for s in range(1000, 1005):
                row = {"job_name": "rk7", "id": "rk7", "protocol": "s1", "engine_key": "primary",
                       "assembly": "binary", "seed": s, "fingerprint": f"fp7s1-{s}",
                       "base_fingerprint": "fp7s1b", "reused": True}
                if s < 1004:  # seed 1004 已登记但文件缺失 → 合成缺结果记录
                    row.update({"result_path": os.path.abspath(os.path.join(
                        tmp, "miss_s1", "primary_out", "g0", "rk7", f"seed_{s}", "predictions",
                        "rk7_summary_confidence_sample_0.json")), "result_sha256": None})
                fh.write(json.dumps(row, sort_keys=True) + "\n")
        recs_s = geometry.collect_records(scn_q, tmp, engine_key="primary",
                                          requests=[ev_s05s, ev_s1s])
        n_s05 = sum(1 for r in recs_s if r["protocol"] == "s05")
        n_s1 = sum(1 for r in recs_s if r["protocol"] == "s1")
        n_s1_missing = sum(1 for r in recs_s if r["protocol"] == "s1" and r["missing_result"])
        assert n_s05 == 5 and n_s1 == 5 and n_s1_missing == 1, \
            [(r["protocol"], r["seed"], r["missing_result"]) for r in recs_s]
        # 放宽几何判据（合成结构无接触），复刻用户场景：4 个可判样本 PASS + 缺 1 seed → PENDING
        data_s = json.loads(json.dumps(data_q))
        data_s["geometry"]["criteria"] = {"min_contacts": 0, "epitope_jaccard_min": 0.0}
        data_s["id"] = "ipsae-missguard"
        scn_s = Scenario.load(_write_scene(tmp, data_s, name="ipsae-missguard"), overrides={"SELFTEST_TMP": tmp})
        geo_s, batch_s = geometry.evaluate_batch(scn_s, recs_s)
        s1_rows = [r for r in batch_s if r.get("protocol") == "s1"]
        assert s1_rows and s1_rows[0]["n_expected_seeds"] == 5 and s1_rows[0]["n_seeds"] == 4, s1_rows
        assert s1_rows[0]["missing_seeds"] == "1004" and s1_rows[0]["geometry_status"] == "PENDING", s1_rows

        # t) 其他协议的文件损坏不中断本次评估（v0.9.20 P2）：指定 s05 后，s1 的 summary 与 PAE 被篡改
        #    → s05 照常打标（修复前：全清单哈希核验 → 报错退出）；s1 自己的评估仍被拦截
        keep_t = {}
        for r in rows_s1:
            keep_t[r["result_path"]] = open(r["result_path"]).read()
            json.dump({"iptm": 0.99}, open(r["result_path"], "w"))
            dd = os.path.dirname(r["result_path"])
            if os.path.isfile(os.path.join(dd, "rk2_full_data_sample_0.json")):
                json.dump({"token_pair_pae": [[0.5]]}, open(os.path.join(dd, "rk2_full_data_sample_0.json"), "w"))
        r_t = labeling.label(scn_p2, thr_p2, glob_o[:1], requests=[ev_s05, ev_s1], protocol="s05")
        t_row = next(r for r in r_t if r["protocol"] == "s05")
        assert t_row["n_readings"] == 5 and t_row["s05"] == "PASS", t_row  # s1 损坏不影响 s05
        _expect_error(labeling.label, scn_p2, thr_s1, [], requests=[ev_s05, ev_s1], protocol="s1",
                      needle="内容已改变", what="本协议 summary 被篡改仍拒绝")
        for p, txt in keep_t.items():
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(txt)  # 还原，避免影响后续断言（本用例为 [9] 最后一段）
        for r in rows_s1:
            dd = os.path.dirname(r["result_path"])
            fd_t = os.path.join(dd, "rk2_full_data_sample_0.json")
            if os.path.isfile(fd_t):
                _write_full_data(fd_t, chains, 0.3, 4.0)

        # u) seed 子集（v0.9.22；v0.9.23 P2 区分未选择/缺失）：thr 表只给 2 个 seed → 核验 / 纳入 /
        #    读数都限定子集；子集外的文件（同协议）被篡改不核验、不中断；**2/2 不再报 2/5 PENDING**——
        #    expected 按子集记账，标签 PASS 但 S1 晋级列留空（完整批次的晋级要求保留）
        by_seed_u = {r["seed"]: r for r in rows_a}
        victim_u = by_seed_u[1003]["result_path"]
        keep_u = open(victim_u, encoding="utf-8").read()
        json.dump({"iptm": 0.1}, open(victim_u, "w"))
        thr_u = dict(thr, scenario="ipsae-mixed",
                     protocol={"name": "s05", "seeds": [1000, 1001]})
        n_sub = len(labeling.reused_result_inputs([ev_s05, ev_s1], engine_key="primary",
                                                  protocol="s05", seeds=[1000, 1001]))
        assert n_sub == 2, n_sub                                    # 统计只计子集（修复前 5）
        r_u = labeling.label(scn_p2, thr_u, glob_o[:1], requests=[ev_s05, ev_s1], protocol="s05")
        u_row = next(r for r in r_u if r["protocol"] == "s05")
        assert u_row["n_readings"] == 2 and u_row["n_ipsae_seeds"] == 2, u_row   # 读数只来自子集
        assert u_row["n_expected_seeds"] == 2 and u_row["n_seeds"] == 2, u_row   # 不再 2/5
        assert u_row["s05"] == "PASS" and u_row["s1_in_pool"] is None \
            and u_row["s1_axis2_highconf"] is None, u_row           # 子集不给 S1 晋级信号
        assert "仅评估 seed 子集" in u_row["reason"] and "未选择、非缺失" in u_row["reason"], u_row["reason"]
        # v0.9.31 P1 回归：阈值表**带 S1 门**时，子集的第三列同样留空——修复前终判分支只看「有没有 S1 门」
        # 又把 ip_state 写回 s1_ipsae（前两列空、第三列 PASS），只筛 s1_ipsae 的下游会把子集当晋级信号
        thr_u_s1 = dict(thr_u, thresholds={**thr_u["thresholds"],
                                           "s1_pool_floor": {"value": 0.1}, "s1_axis2_highconf": {"value": 0.1}})
        u_s1 = next(r for r in labeling.label(scn_p2, thr_u_s1, glob_o[:1], requests=[ev_s05, ev_s1], protocol="s05")
                    if r["protocol"] == "s05")
        assert u_s1["s1_in_pool"] is None and u_s1["s1_axis2_highconf"] is None and u_s1["s1_ipsae"] is None, u_s1
        assert u_s1["s05"] == "PASS" and u_s1["ipsae"] == "PASS", u_s1     # 普通 ipsae / s05 保留供分诊
        u_sum = labeling.summarize_labels([u_s1])
        assert u_sum["s1_ipsae_veto"] == [] and u_sum["s1_ipsae_review"] == [], u_sum
        # 子集评估不被子集外的损坏打断（此行在修复前会抛「内容已改变」）
        recs_u = geometry.collect_records(scn_p2, os.path.join(tmp, "rerun_a"), engine_key="primary",
                                          requests=[ev_s05, ev_s1], allowed_seeds=[1000, 1001],
                                          protocol="s05")
        assert len(recs_u) == 2 and {r["seed"] for r in recs_u} == {1000, 1001}, recs_u
        with open(victim_u, "w", encoding="utf-8") as fh:
            fh.write(keep_u)  # 还原

        # v) 缺 seed 字段的旧式清单（v0.9.23 P1）：子集模式下无法确认 seed 归属 → 文件跳过 + 提示
        #    重新登记（修复前：路径索引仍认领，未经核验的 summary 参与 DROP→PASS）；完整评估（无子集）
        #    照常核验，被篡改的旧记录仍被拒绝
        ev_legacy = os.path.join(tmp, "ev_v_legacy.jsonl")
        fp_legacy = rows_a[0]["fingerprint"]  # 旧式清单：同名行共享计划级指纹（缺 seed 字段）
        with open(ev_legacy, "w", encoding="utf-8") as fh:
            for r in rows_a:  # 不写 seed 字段（其余字段与标准清单一致，含 result_sha256）
                fh.write(json.dumps({"job_name": r["job_name"], "id": "rk2", "protocol": "s05",
                                     "engine_key": "primary", "assembly": "binary",
                                     "fingerprint": fp_legacy, "base_fingerprint": r["base_fingerprint"],
                                     "reused": True, "result_path": r["result_path"],
                                     "result_sha256": r["result_sha256"]},
                                    ensure_ascii=False, sort_keys=True) + "\n")
        by_seed_v = {r["seed"]: r for r in rows_a}
        victim_v = by_seed_v[1002]["result_path"]
        keep_v = open(victim_v, encoding="utf-8").read()
        json.dump({"iptm": 0.99}, open(victim_v, "w"))
        thr_sub2 = dict(thr, scenario="ipsae-mixed",
                        protocol={"name": "s05", "seeds": [1000, 1001]})
        r_v = labeling.label(scn_p2, thr_sub2, glob_o[:1], requests=[ev_legacy], protocol="s05")
        v_row = next(r for r in r_v if r["protocol"] == "s05")
        assert v_row["n_readings"] == 0 and v_row["s05"] == "INCOMPLETE", v_row   # 未经核验不认领
        assert "旧式登记" in v_row["reason"] and "重新" in v_row["reason"], v_row["reason"]
        # 无子集口径（thr 不带 seeds，历史行为）下 legacy 清单照常核验：篡改仍被拒绝
        thr_legacy = dict(thr, scenario="ipsae-mixed", protocol={"name": "s05"})
        _expect_error(labeling.label, scn_p2, thr_legacy, glob_o[:1], requests=[ev_legacy], protocol="s05",
                      needle="内容已改变", what="无 seed 子集口径时旧清单篡改仍拒绝")
        with open(victim_v, "w", encoding="utf-8") as fh:
            fh.write(keep_v)  # 还原

        # w) 新旧清单混用（v0.9.24）：同一路径在新旧清单都登记 → 索引优先保留带 seed 的行（顺序无关）；
        #    完整 thr + 混合清单（部分计划结果只有旧登记）→ 候选不判「批次齐全」，S1 晋级列留空；
        #    全旧清单 + geometry --seeds → 子集外文件不核验（篡改不中断）
        # w) 新旧清单混用（v0.9.24）：同一路径在新旧清单都登记 → 索引优先保留带 seed 的行（顺序无关）；
        #    完整 thr + 混合清单（部分计划结果只有旧登记）→ 候选不判「批次齐全」，S1 晋级列留空；
        #    全旧清单 + geometry --seeds → 子集外文件不核验（篡改不中断）。用 scn_o（无 ipSAE 门，
        #    与 rows_a 的登记场景一致）；cache 行按指纹排序，seed 一律按字典取（下标不对应 seed）
        by_seed_w = {r["seed"]: r for r in rows_a}
        ev_new_w = os.path.join(tmp, "ev_w_new.jsonl")   # 标准清单：2 行带 seed（rk2 的 1000/1001 文件）
        with open(ev_new_w, "w", encoding="utf-8") as fh:
            for s in (1000, 1001):
                r = by_seed_w[s]
                fh.write(json.dumps({"job_name": "rk2", "id": "rk2", "protocol": "s05",
                                     "engine_key": "primary", "assembly": "binary", "seed": s,
                                     "fingerprint": r["fingerprint"], "base_fingerprint": r["base_fingerprint"],
                                     "reused": True, "result_path": r["result_path"],
                                     "result_sha256": r["result_sha256"]},
                                    ensure_ascii=False, sort_keys=True) + "\n")
        ev_legacy_nofp = os.path.join(tmp, "ev_w_legacy.jsonl")  # 旧式清单：5 行无 seed、无指纹（典型形态）
        with open(ev_legacy_nofp, "w", encoding="utf-8") as fh:
            for r in rows_a:
                fh.write(json.dumps({"job_name": "rk2", "id": "rk2", "protocol": "s05",
                                     "engine_key": "primary", "assembly": "binary",
                                     "fingerprint": None, "base_fingerprint": r["base_fingerprint"],
                                     "reused": True, "result_path": r["result_path"],
                                     "result_sha256": r["result_sha256"]},
                                    ensure_ascii=False, sort_keys=True) + "\n")
        thr_w2 = dict(thr, scenario="ipsae-rerun",
                      protocol={"name": "s05", "seeds": [1000, 1001]})
        # P1-a：交换 --requests 顺序，label 都是 2 读数 PASS（修复前：旧清单在后 → 索引被旧行覆盖
        # → 子集口径 unseeded 跳过 → 0 读数 INCOMPLETE；新清单在后 → 2 读数 PASS）
        for reqs_w in ([ev_new_w, ev_legacy_nofp], [ev_legacy_nofp, ev_new_w]):
            r_w = labeling.label(scn_o, thr_w2, glob_o[:1], requests=list(reqs_w), protocol="s05")
            w_row = next(r for r in r_w if r["protocol"] == "s05")
            assert w_row["n_readings"] == 2 and w_row["s05"] == "PASS", (reqs_w, w_row)
            recs_w = geometry.collect_records(scn_o, os.path.join(tmp, "rerun_a"), engine_key="primary",
                                              requests=list(reqs_w), allowed_seeds=[1000, 1001],
                                              protocol="s05")
            assert len(recs_w) == 2, (reqs_w, recs_w)   # geometry 读数同样顺序无关
        # P1-b：完整 thr（5 seeds）+ 混合清单（3 行带 seed + 2 行旧式）→ 3 条读数照常、s05 照常判，
        #    但 S1 晋级列留空（修复前：3/3 齐全 → 两列 True）
        ev_mixed_b = os.path.join(tmp, "ev_w_mixed.jsonl")
        with open(ev_mixed_b, "w", encoding="utf-8") as fh:
            for s in (1000, 1001, 1002):  # 3 行带 seed
                r = by_seed_w[s]
                fh.write(json.dumps({"job_name": "rk2", "id": "rk2", "protocol": "s05",
                                     "engine_key": "primary", "assembly": "binary", "seed": s,
                                     "fingerprint": r["fingerprint"], "base_fingerprint": r["base_fingerprint"],
                                     "reused": True, "result_path": r["result_path"],
                                     "result_sha256": r["result_sha256"]},
                                    ensure_ascii=False, sort_keys=True) + "\n")
            for s in (1003, 1004):  # 2 行旧式（无 seed 字段、无指纹）
                r = by_seed_w[s]
                fh.write(json.dumps({"job_name": "rk2", "id": "rk2", "protocol": "s05",
                                     "engine_key": "primary", "assembly": "binary",
                                     "fingerprint": None, "base_fingerprint": r["base_fingerprint"],
                                     "reused": True, "result_path": r["result_path"],
                                     "result_sha256": r["result_sha256"]},
                                    ensure_ascii=False, sort_keys=True) + "\n")
        r_wb = labeling.label(scn_o, thr_o, glob_o[:1], requests=[ev_mixed_b], protocol="s05")
        wb = next(r for r in r_wb if r["protocol"] == "s05")
        assert wb["n_readings"] == 3 and wb["s05"] == "PASS" and wb["s05_iptm"] == "PASS", wb
        assert wb["s1_in_pool"] is None and wb["s1_axis2_highconf"] is None, wb   # 修复前：两列 True
        assert "2 条旧式登记" in wb["reason"] and "S1 晋级列留空" in wb["reason"], wb["reason"]
        # P2：全旧清单 + geometry --seeds 2 → 篡改子集外（seed_1004）文件不中断（修复前：全量核验退出）
        victim_w = by_seed_w[1004]["result_path"]
        keep_w = open(victim_w, encoding="utf-8").read()
        json.dump({"iptm": 0.99}, open(victim_w, "w"))
        recs_gw = geometry.collect_records(scn_o, os.path.join(tmp, "rerun_a"), engine_key="primary",
                                           requests=[ev_legacy_nofp], allowed_seeds=[1000, 1001],
                                           protocol="s05")
        assert all(r["engine_key"] == "primary" for r in recs_gw), recs_gw   # 不抛错即过（旧行全部跳过）
        with open(victim_w, "w", encoding="utf-8") as fh:
            fh.write(keep_w)  # 还原
        # P2-a 补充：同路径重复登记不再让 geometry 误报缺失——新版 2 seed 清单 + 旧式全 5 文件清单
        # （同路径）→ 仍 2 条记录、全部 missing_result=False（修复前：旧清单合成缺失记录 → 2/2 PENDING 缺 3 份）
        r_wg = geometry.collect_records(scn_o, os.path.join(tmp, "rerun_a"), engine_key="primary",
                                        requests=[ev_new_w, ev_legacy_nofp], allowed_seeds=[1000, 1001],
                                        protocol="s05")
        assert len(r_wg) == 2 and not any(r["missing_result"] for r in r_wg), r_wg

        # v0.9.25 P1 补充：旧记录对应的文件**不在 --results 范围内**（此处用不存在的 ghost 路径，
        # 缺失与范围外同义——扫描层遇不到）→ unconfirmed_legacy 从清单统计照样计入 → S1 晋级列留空
        # （修复前：扫描层遇不到旧文件 → 候选被判 3/3 齐全 → S1 两列 True）
        ev_mixed_c = os.path.join(tmp, "ev_w_mixed_c.jsonl")
        with open(ev_mixed_c, "w", encoding="utf-8") as fh:
            for s in (1000, 1001, 1002):
                r = by_seed_w[s]
                fh.write(json.dumps({"job_name": "rk2", "id": "rk2", "protocol": "s05",
                                     "engine_key": "primary", "assembly": "binary", "seed": s,
                                     "fingerprint": r["fingerprint"], "base_fingerprint": r["base_fingerprint"],
                                     "reused": True, "result_path": r["result_path"],
                                     "result_sha256": r["result_sha256"]},
                                    ensure_ascii=False, sort_keys=True) + "\n")
            for s in (1003, 1004):
                fh.write(json.dumps({"job_name": "rk2", "id": "rk2", "protocol": "s05",
                                     "engine_key": "primary", "assembly": "binary",
                                     "fingerprint": None, "base_fingerprint": by_seed_w[s]["base_fingerprint"],
                                     "reused": True,
                                     "result_path": os.path.join(tmp, "ghost", f"rk2_{s}.json"),
                                     "result_sha256": None},
                                    ensure_ascii=False, sort_keys=True) + "\n")
        r_wc = labeling.label(scn_o, thr_o, glob_o[:1], requests=[ev_mixed_c], protocol="s05")
        wc = next(r for r in r_wc if r["protocol"] == "s05")
        assert wc["n_readings"] == 3 and wc["s05"] == "PASS" and wc["s05_iptm"] == "PASS", wc
        assert wc["s1_in_pool"] is None and wc["s1_axis2_highconf"] is None, wc   # 修复前：两列 True
        assert "2 条旧式登记" in wc["reason"] and "S1 晋级列留空" in wc["reason"], wc["reason"]

        # v0.9.25 P2-b：同一路径两个不同的非空 summary 哈希 = 登记冲突，**与清单顺序无关**地报错
        # （修复前：旧清单在前报错、新清单在前静默通过——按谁先谁留的哈希核验）
        ev_stale = os.path.join(tmp, "ev_w_stale.jsonl")  # 同路径同指纹、但 sha 是「修改前」的
        with open(ev_stale, "w", encoding="utf-8") as fh:
            for s in (1000, 1001):
                r = by_seed_w[s]
                fh.write(json.dumps({"job_name": "rk2", "id": "rk2", "protocol": "s05",
                                     "engine_key": "primary", "assembly": "binary", "seed": s,
                                     "fingerprint": r["fingerprint"], "base_fingerprint": r["base_fingerprint"],
                                     "reused": True, "result_path": r["result_path"],
                                     "result_sha256": "0" * 64},
                                    ensure_ascii=False, sort_keys=True) + "\n")
        for reqs_x in ([ev_new_w, ev_stale], [ev_stale, ev_new_w]):
            _expect_error(labeling.label, scn_o, thr_w2, glob_o[:1], requests=list(reqs_x), protocol="s05",
                          needle="登记冲突", what=f"同路径异哈希（首清单 {os.path.basename(reqs_x[0])}）")

        # r) 旧缓存（只登记 summary）全部复用 → schedule 0 提交但明确提示哪些 seed 需补跑 / 重新登记（v0.9.18 P2）
        cand_r = os.path.join(tmp, "cand_r.csv")
        with open(cand_r, "w", encoding="utf-8") as fh:
            fh.write("id,sequence\nrk,M" + "A" * 106 + "GGG\n")
        plan_r0 = SCH.plan(scn_l, cand_r, os.path.join(tmp, "plan_r0"), protocol="s05")  # 空缓存：首轮提交拿指纹
        req_r0 = [json.loads(line) for line in open(plan_r0["requests"], encoding="utf-8") if line.strip()]
        bfp_r = req_r0[0]["base_fingerprint"]
        by_seed_a = {r["seed"]: r for r in rows_a}
        fp_by_seed = {r["seed"]: r["fingerprint"] for r in req_r0}   # 真实的逐 seed 指纹（64 位十六进制；v0.9.39）
        legacy_cache = os.path.join(tmp, "legacy_cache.jsonl")
        with open(legacy_cache, "w", encoding="utf-8") as fh:
            for s in range(1000, 1005):
                ra = by_seed_a[s]
                fh.write(json.dumps({**req_r0[0], "seed": s, "fingerprint": fp_by_seed[s],
                                     "job_name": ra["job_name"],   # 登记的作业名必须与结果文件的作业一致（v0.9.36 布局核对）
                                     "format_version": identity.FORMAT_VERSION, "iptm": 0.9,
                                     "result_path": ra["result_path"], "result_sha256": ra["result_sha256"]},
                                    ensure_ascii=False, sort_keys=True) + "\n")
        plan_r = SCH.plan(scn_l, cand_r, os.path.join(tmp, "plan_r"), protocol="s05",
                          cache_paths=[legacy_cache])
        assert plan_r["submissions"] == 0, plan_r                                  # 5 seed 全命中缓存 → 0 提交
        assert plan_r.get("ipsae_rerun_seeds", {}).get("rk/primary") == [1000, 1001, 1002, 1003, 1004], plan_r
        assert "重新 cache 登记" in plan_r.get("ipsae_rerun_hint", ""), plan_r.get("ipsae_rerun_hint")
        dec_r = list(csv.DictReader(open(plan_r["decisions"], encoding="utf-8")))
        assert dec_r[0]["ipsae_rerun_seeds"] == "[1000, 1001, 1002, 1003, 1004]", dec_r[0]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ============================================================
# 10) CLI 端到端：合并跨协议清单时统计与核验同口径（v0.9.21 P2 收尾）
# ============================================================
def _test_cli_cross_protocol() -> None:
    """真 subprocess 驱动 pdd.py label / geometry：覆盖退出码、stdout 统计与输出文件。

    v0.9.20 只修了核心函数；CLI 的「已复用文件数」统计又各自核验了一遍全清单（label 在写完 CSV 后
    报错退出、geometry 在写报告前退出；文件完好时也把 5 份报成 10 份）。本用例锁住 CLI 行为。
    """
    import csv
    import subprocess
    import sys
    tmp = tempfile.mkdtemp(prefix="pdd_cli_")
    try:
        data = _synthetic_scenario_dict()
        data["gates"] = {"s05": {"discard": 0.5, "review": 0.8, "source": "manual"}, "s1": {"source": "s00"}}
        data["id"] = "cli-demo"
        scene = _write_scene(tmp, data, name="cli-demo")
        # s05 / s1 两批结果：同作业名同 seed、不同目录
        for root, iptm in (("cli_s05", 0.9), ("cli_s1", 0.2)):
            for s in range(1000, 1005):
                dd = os.path.join(tmp, root, "primary_out", "g0", "rkC", f"seed_{s}", "predictions")
                os.makedirs(dd, exist_ok=True)
                with open(os.path.join(dd, "rkC_summary_confidence_sample_0.json"), "w") as fh:
                    json.dump({"iptm": iptm}, fh)
        ev = os.path.join(tmp, "ev.jsonl")
        from . import identity as _ident
        with open(ev, "w", encoding="utf-8") as fh:
            for proto, root in (("s05", "cli_s05"), ("s1", "cli_s1")):
                for s in range(1000, 1005):
                    sp = os.path.abspath(os.path.join(tmp, root, "primary_out", "g0", "rkC",
                                                      f"seed_{s}", "predictions",
                                                      "rkC_summary_confidence_sample_0.json"))
                    fh.write(json.dumps({"job_name": "rkC", "id": "rkC", "protocol": proto,
                                         "engine_key": "primary", "assembly": "binary", "seed": s,
                                         "fingerprint": f"fpC-{proto}-{s}", "base_fingerprint": f"fpCb-{proto}",
                                         "reused": True, "result_path": sp,
                                         "result_sha256": _ident.file_sha256(sp)},
                                        sort_keys=True) + "\n")
        thr_path = os.path.join(tmp, "thr.json")
        with open(thr_path, "w", encoding="utf-8") as fh:
            json.dump({"scenario": "cli-demo", "engine_key": "primary",
                       "protocol": {"name": "s05", "seeds": [1000, 1001, 1002, 1003, 1004]},
                       "status": "ready", "accepted": True,
                       "thresholds": {"s05_discard": {"value": 0.5}, "s05_review": {"value": 0.8}}}, fh)
        pdd_py = os.path.abspath(os.path.join(CORE_DIR, "..", "pdd.py"))

        def run_cli(*args: str) -> subprocess.CompletedProcess:
            return subprocess.run([sys.executable, pdd_py, *args, "--scenario", scene,
                                   "--set", f"SELFTEST_TMP={tmp}"],
                                  capture_output=True, text=True, timeout=120)

        # 篡改 s1 的一份 summary（s05 文件完好）
        victim = os.path.join(tmp, "cli_s1", "primary_out", "g0", "rkC", "seed_1002", "predictions",
                              "rkC_summary_confidence_sample_0.json")
        keep = open(victim, encoding="utf-8").read()
        with open(victim, "w", encoding="utf-8") as fh:
            json.dump({"iptm": 0.99}, fh)
        # s05 label：退出码 0、CSV 落盘、stdout 只统计本协议的 5 份复用（修复前：10 份 / 报错退出）
        csv_out = os.path.join(tmp, "labels.csv")
        r = run_cli("label", "--thresholds", thr_path, "--results",
                    os.path.join(tmp, "cli_s05", "**", "*summary_confidence_sample_0.json"),
                    "--requests", ev, "--protocol", "s05", "--engine", "primary", "--csv", csv_out)
        assert r.returncode == 0, (r.returncode, r.stdout[-400:], r.stderr[-400:])
        assert "已自动纳入 5 份" in r.stdout, r.stdout[-400:]
        assert os.path.isfile(csv_out), csv_out
        with open(csv_out, encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        assert len(rows) == 1 and rows[0]["n_readings"] == "5" and rows[0]["s05"] == "PASS", rows
        # geometry：统计同样只计本协议；评估照常完成并写出报告
        geo_out = os.path.join(tmp, "geo_s05")
        r_geo = run_cli("geometry", "--root", os.path.join(tmp, "cli_s05"), "--requests", ev,
                        "--protocol", "s05", "--engine", "primary", "--out", geo_out)
        assert r_geo.returncode == 0, (r_geo.returncode, r_geo.stdout[-400:], r_geo.stderr[-400:])
        assert "已自动纳入 5 份" in r_geo.stdout, r_geo.stdout[-400:]
        assert os.path.isfile(os.path.join(geo_out, "geometry_report.md")), geo_out
        # s1 评估（geometry 入口）：本协议的改动仍被拦截（退出码非 0，报内容已改变）
        r2 = run_cli("geometry", "--root", os.path.join(tmp, "cli_s1"), "--requests", ev,
                     "--protocol", "s1", "--engine", "primary", "--out", os.path.join(tmp, "geo_s1"))
        assert r2.returncode != 0 and "内容已改变" in (r2.stderr + r2.stdout), \
            (r2.returncode, r2.stderr[-300:], r2.stdout[-300:])
        # seed 子集（v0.9.22）：--seeds / thr 表只给 2 个 seed → 统计「已自动纳入 2 份」、退出码 0；
        # 子集外的文件被篡改（同协议 seed_1003）不核验、不中断子集评估
        victim_u = os.path.join(tmp, "cli_s05", "primary_out", "g0", "rkC", "seed_1003", "predictions",
                                "rkC_summary_confidence_sample_0.json")
        keep_u = open(victim_u, encoding="utf-8").read()
        with open(victim_u, "w", encoding="utf-8") as fh:
            json.dump({"iptm": 0.1}, fh)
        thr_sub = os.path.join(tmp, "thr_sub.json")
        with open(thr_sub, "w", encoding="utf-8") as fh:
            json.dump({"scenario": "cli-demo", "engine_key": "primary",
                       "protocol": {"name": "s05", "seeds": [1000, 1001]},
                       "status": "ready", "accepted": True,
                       "thresholds": {"s05_discard": {"value": 0.5}, "s05_review": {"value": 0.8}}}, fh)
        csv_sub = os.path.join(tmp, "labels_sub.csv")
        r3 = run_cli("label", "--thresholds", thr_sub, "--results",
                     os.path.join(tmp, "cli_s05", "**", "*summary_confidence_sample_0.json"),
                     "--requests", ev, "--protocol", "s05", "--engine", "primary", "--csv", csv_sub)
        assert r3.returncode == 0 and "已自动纳入 2 份" in r3.stdout, \
            (r3.returncode, r3.stdout[-400:], r3.stderr[-400:])
        with open(csv_sub, encoding="utf-8") as fh:
            sub_rows = list(csv.DictReader(fh))
        assert sub_rows and sub_rows[0]["n_expected_seeds"] == "2" and sub_rows[0]["n_seeds"] == "2" \
            and sub_rows[0]["s05"] == "PASS" and sub_rows[0]["s1_in_pool"] == "", \
            sub_rows  # 2/2 不再报 2/5 PENDING；子集不给 S1 晋级信号
        r4 = run_cli("geometry", "--root", os.path.join(tmp, "cli_s05"), "--requests", ev,
                     "--protocol", "s05", "--engine", "primary", "--seeds", "1000,1001",
                     "--out", os.path.join(tmp, "geo_sub"))
        assert r4.returncode == 0 and "已自动纳入 2 份" in r4.stdout, \
            (r4.returncode, r4.stdout[-400:], r4.stderr[-400:])
        with open(victim_u, "w", encoding="utf-8") as fh:
            fh.write(keep_u)  # 还原
        with open(victim, "w", encoding="utf-8") as fh:
            fh.write(keep)  # 还原（用例结束时清理整个 tmp，这里保持对称）
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ============================================================
# 6e) 顺序无关：缓存顺序 / 清单顺序 / 被替代作业 / 异常登记诊断（v0.9.35）
# ============================================================
def _test_order_independence() -> None:
    from . import identity, scheduling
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
    from . import identity, scheduling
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
    from . import identity, scheduling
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
    from . import identity, scheduling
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
    from . import identity, scheduling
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


def _test_s1_concordance() -> None:
    """[11] S1 双引擎同向判定（v0.9.35）：战役复盘——label 单引擎逐行无跨引擎 join，
    strict_hi 曾只检主引擎 → OD 象限 C 候选漏进后续阶段。覆盖：同向 hi / OD C partial / OD 阴性 fail /
    非收敛 other / 缺 OD NOT_EVALUATED / both_strict 优先 / 守卫对历史产物必拦。"""
    import csv as _csv
    import tempfile
    from . import concordance

    tmp = tempfile.mkdtemp(prefix="pdd_conc_")

    class _S:  # 最小 scenario 桩：只需 get()（模拟 Scenario.get(*keys) 的逐层取值）
        def __init__(self, req: bool = True, floor: float = 0.363):
            self.req, self.floor = req, floor
        def get(self, *keys, default=None):
            tree = {"gates": {"s1": {"od_pool_floor": {"value": self.floor},
                                     "require_od_quadrant_a": self.req}},
                    "geometry": {"pose": {"posdom_lb_min": None}}}
            node = tree
            for k in keys:
                if isinstance(node, dict) and k in node:
                    node = node[k]
                else:
                    return default
            return node

    def _w(path, rows):
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = _csv.DictWriter(fh, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
        return path

    lab = [dict(candidate="hi", median_iptm=0.80, s1_in_pool=True, s1_axis2_highconf=True, s1_ipsae="PASS", status="OK"),
           dict(candidate="odc", median_iptm=0.83, s1_in_pool=True, s1_axis2_highconf=True, s1_ipsae="PASS", status="OK"),
           dict(candidate="odneg", median_iptm=0.78, s1_in_pool=True, s1_axis2_highconf=True, s1_ipsae="PASS", status="OK"),
           dict(candidate="disp", median_iptm=0.75, s1_in_pool=True, s1_axis2_highconf=True, s1_ipsae="PASS", status="OK"),
           dict(candidate="mid", median_iptm=0.60, s1_in_pool=True, s1_axis2_highconf=False, s1_ipsae="REVIEW", status="OK")]
    da = [dict(job="hi", mol1_posdom_lb=0.96, od_posdom_lb=0.96, mol1_quadrant_af3="A", od_quadrant_af3="A",
               both_strict=1, od_median_iptm=0.78, mol1_ipsae_asym_med=0.70, od_ipsae_asym_med=0.66, od_frac_hi_af3=1.0),
          dict(job="odc", mol1_posdom_lb=0.95, od_posdom_lb=0.92, mol1_quadrant_af3="A", od_quadrant_af3="C",
               both_strict=1, od_median_iptm=0.647, mol1_ipsae_asym_med=0.696, od_ipsae_asym_med=0.422, od_frac_hi_af3=0.455),
          dict(job="odneg", mol1_posdom_lb=0.93, od_posdom_lb=0.81, mol1_quadrant_af3="A", od_quadrant_af3="C",
               both_strict=1, od_median_iptm=0.3315, mol1_ipsae_asym_med=0.662, od_ipsae_asym_med=0.013, od_frac_hi_af3=0.0),
          dict(job="disp", mol1_posdom_lb=0.4, od_posdom_lb=0.3, mol1_quadrant_af3="B", od_quadrant_af3="B",
               both_strict=0, od_median_iptm=0.70, mol1_ipsae_asym_med=0.5, od_ipsae_asym_med=0.5, od_frac_hi_af3=0.9),
          dict(job="mid", mol1_posdom_lb=0.9, od_posdom_lb=0.9, mol1_quadrant_af3="C", od_quadrant_af3="A",
               both_strict=1, od_median_iptm=0.60, mol1_ipsae_asym_med=0.4, od_ipsae_asym_med=0.55, od_frac_hi_af3=0.9)]
    lab_p, da_p = _w(os.path.join(tmp, "p.csv"), lab), _w(os.path.join(tmp, "da.csv"), da)
    rows, summ = concordance.judge(_S(), lab_p, None, da_p)
    by = {r["candidate"]: r for r in rows}
    assert by["hi"]["tier"] == "strict_hi" and by["hi"]["engines_concordant"] is True, by["hi"]
    assert by["odc"]["tier"] == "strict_od_partial" and by["odc"]["od_pool"] is True and by["odc"]["od_quadrant_a"] is False, by["odc"]
    assert by["odneg"]["tier"] == "strict_od_fail" and by["odneg"]["od_pool"] is False, by["odneg"]
    assert by["disp"]["tier"] == "other" and by["disp"]["pose_converged"] is False, by["disp"]
    assert by["mid"]["tier"] == "strict_mid", by["mid"]  # 同向但主引擎未达 hi → mid
    assert summ["tiers"] == {"strict_hi": 1, "strict_od_partial": 1, "strict_od_fail": 1, "other": 1, "strict_mid": 1}, summ
    concordance.assert_guard(rows, summ)  # 合规产物守卫放行
    # require=false：OD 象限 C 但过池线 → 回到 hi（odc 0.647 ≥ floor）；守卫仍放行（不查象限）
    rows2, summ2 = concordance.judge(_S(req=False), lab_p, None, da_p)
    by2 = {r["candidate"]: r for r in rows2}
    assert by2["odc"]["tier"] == "strict_hi", by2["odc"]
    concordance.assert_guard(rows2, summ2)
    # 近似模式（无 dualaxis）：无 OD 中位 → NOT_EVALUATED；补 orthogonal label 表后由 s1_in_pool/axis2 近似象限
    rows3, summ3 = concordance.judge(_S(), lab_p, None, None)
    assert all(r["tier"] == "NOT_EVALUATED" for r in rows3) and summ3["approx_quadrant"] is True, summ3
    olab = [dict(candidate="hi", median_iptm=0.78, s1_in_pool=True, s1_axis2_highconf=True, s1_ipsae="PASS", status="OK"),
            dict(candidate="odc", median_iptm=0.647, s1_in_pool=True, s1_axis2_highconf=False, s1_ipsae="REVIEW", status="OK"),
            dict(candidate="odneg", median_iptm=0.3315, s1_in_pool=False, s1_axis2_highconf=False, s1_ipsae="DROP", status="OK")]
    lab_o = _w(os.path.join(tmp, "o.csv"), olab)
    rows4, _ = concordance.judge(_S(), lab_p, lab_o, None)
    by4 = {r["candidate"]: r for r in rows4}
    assert by4["hi"]["tier"] == "strict_hi" and by4["hi"]["approx_quadrant"] == 1, by4["hi"]
    assert by4["odc"]["tier"] == "strict_od_partial", by4["odc"]  # OD axis2 False → 近似 C
    assert by4["odneg"]["tier"] == "strict_od_fail", by4["odneg"]
    # 守卫必拦：喂入历史产物（strict_hi 但 OD 象限 C）→ ValueError 点名
    hist = [dict(candidate="odc", tier="strict_hi", engines_concordant=False, od_pool=True, od_quadrant_a=False)]
    s5 = concordance._summarize(hist, {"od_pool_floor": 0.363, "require_od_quadrant_a": True}, False, False)
    _expect_error(concordance.assert_guard, hist, s5, needle="odc", what="守卫拦截历史 strict_hi 产物")
    # CSV 落盘含全部列
    out = os.path.join(tmp, "conc.csv")
    concordance.write_csv(out, rows)
    with open(out, encoding="utf-8") as fh:
        got = _csv.DictReader(fh).fieldnames
    assert got == concordance.FIELDS and "engines_concordant" in got, got


# ============================================================
# 12) 序列 liabilities 预扫（v0.10.2）：硬剔除 / 注记 / WT 相对 vs 全序列 / PASS 子集回写 / 配置校验
# ============================================================
def _test_liabilities_scan() -> None:
    from . import liabilities as L
    import csv
    import subprocess
    import sys
    tmp = tempfile.mkdtemp(prefix="pdd_liab_")
    try:
        base = ("AGDEFGHIKLMNPQRSTVWY" * 6)[:110]
        assert "C" not in base and not L.glyco_sites(base), base

        def mk(**edits: str) -> str:
            s = list(base)
            for pos, sub in edits.items():
                pos = int(pos)
                s[pos - 1:pos - 1 + len(sub)] = list(sub)
            return "".join(s)

        def scene_with(name: str, liab: Dict[str, Any], qc: Dict[str, Any]) -> Scenario:
            d = _synthetic_scenario_dict()
            d["id"] = name                                   # 场景 id 须等于目录名
            d["scaffold"]["qc"] = qc
            if liab is not None:
                d["liabilities"] = liab
            scn = Scenario.load(_write_scene(tmp, d, name=name), overrides={"SELFTEST_TMP": tmp})
            assert not getattr(scn, "_errors", []), getattr(scn, "_errors", [])
            return scn

        def write_cands(path: str, rows: List[Tuple[str, str, str]]) -> str:
            with open(path, "w", encoding="utf-8", newline="") as fh:
                fh.write("id,sequence,tier\n")
                for cid, seq, tier in rows:
                    fh.write(f"{cid},{seq},{tier}\n")
            return path

        # ---- ① reference=none：全序列计数；Cys 按 scaffold.qc.expected_cys_count=2 ----
        qc2 = {"expected_cys_count": 2, "free_cys_allowed": False}
        scn = scene_with("liab-none", {"reference": "none"}, qc2)
        ok1 = mk(**{"41": "C", "102": "C", "20": "NG", "30": "DG"})
        gly = mk(**{"41": "C", "102": "C", "60": "NSS"})
        cys1 = mk(**{"41": "C"})
        cys3 = mk(**{"41": "C", "102": "C", "60": "C"})
        assert L.glyco_sites(ok1) == [] and L.glyco_sites(gly) == [(60, "NSS")], (L.glyco_sites(ok1), L.glyco_sites(gly))
        cand = write_cands(os.path.join(tmp, "cands.csv"), [("ok1", ok1, "A"), ("gly", gly, "B"), ("cys1", cys1, "B"),
                                                              ("cys3", cys3, "A")])
        out = os.path.join(tmp, "out_none")
        summ = L.run(scn, cand, out)
        assert (summ["n"], summ["n_pass"], summ["n_remove"]) == (4, 1, 3), summ
        assert summ["removed"] == {"gly": "glyco@60NSS", "cys1": "cys1<expected2", "cys3": "cys3>expected2(free)"}, summ["removed"]
        assert summ["rules_not_evaluated"] == [] and summ["pi_computed"], summ
        with open(os.path.join(out, "liabilities.csv"), encoding="utf-8") as fh:
            rows = {r["id"]: r for r in csv.DictReader(fh)}
        assert rows["ok1"]["verdict"] == "PASS" and rows["ok1"]["ng"] == "20" and rows["ok1"]["dg"] == "30" \
            and rows["ok1"]["n_cys"] == "2" and rows["ok1"]["cys_expected"] == "2", rows["ok1"]
        assert "NG@[20]" in rows["ok1"]["notes"] and "DG@[30]" in rows["ok1"]["notes"], rows["ok1"]["notes"]
        assert rows["gly"]["glyco"] == "60NSS" and rows["gly"]["verdict"] == "REMOVE", rows["gly"]
        with open(os.path.join(out, "pass_candidates.csv"), encoding="utf-8") as fh:
            kept = list(csv.DictReader(fh))
        assert [r["id"] for r in kept] == ["ok1"] and kept[0]["tier"] == "A" and kept[0]["sequence"] == ok1, kept
        assert os.path.isfile(os.path.join(out, "summary.txt")) and os.path.isfile(os.path.join(out, "liabilities.json"))
        _expect_error(L.run, scn, cand, out, what="输出目录已存在")          # 不覆盖旧结果

        # ---- ② free_cys_allowed=true：多出的 Cys 只注记 ----
        scn_free = scene_with("liab-free", {"reference": "none"}, {"expected_cys_count": 2, "free_cys_allowed": True})
        rows2, summ2 = L.scan(scn_free, L.read_candidates_rows(cand))
        by = {r["id"]: r for r in rows2}
        assert by["cys3"]["verdict"] == "PASS" and "extra_cys3" in by["cys3"]["notes"], by["cys3"]
        assert by["cys1"]["verdict"] == "REMOVE", by["cys1"]

        # ---- ③ reference=wt：只算相对 WT 新增（等长点突变变体）----
        W = mk(**{"41": "C", "102": "C", "50": "NSS"})
        v_new = mk(**{"41": "C", "102": "C", "50": "NSS", "70": "NAT"})
        assert L.glyco_sites(v_new) == [(50, "NSS"), (70, "NAT")], L.glyco_sites(v_new)
        scn_wt = scene_with("liab-wt", {"reference": "wt", "wt_sequence": W}, qc2)
        cand_wt = write_cands(os.path.join(tmp, "cands_wt.csv"), [("v_wt", W, "A"), ("v_new", v_new, "B"), ("v_ok", ok1, "A")])
        rows3, summ3 = L.scan(scn_wt, L.read_candidates_rows(cand_wt))
        by3 = {r["id"]: r for r in rows3}
        assert by3["v_wt"]["verdict"] == "PASS" and "glyco_in_wt@50NSS" in by3["v_wt"]["notes"], by3["v_wt"]
        assert by3["v_new"]["verdict"] == "REMOVE" and by3["v_new"]["glyco"] == "70NAT", by3["v_new"]
        assert by3["v_ok"]["verdict"] == "PASS" and by3["v_ok"]["ng"] == "20", by3["v_ok"]
        assert summ3["wt_length"] == len(W) and summ3["n_pass"] == 2, summ3
        # 同一候选表用 --reference none 覆盖 → WT 自带的基序也算
        out_none = os.path.join(tmp, "out_override")
        summ4 = L.run(scn_wt, cand_wt, out_none, reference="none")
        assert summ4["removed"] == {"v_wt": "glyco@50NSS", "v_new": "glyco@50NSS,70NAT"}, summ4["removed"]
        # 不等长 → 拒绝（不猜比对）
        cand_len = write_cands(os.path.join(tmp, "cands_len.csv"), [("v_len", ok1 + "A", "A")])
        _expect_error(L.run, scn_wt, cand_len, os.path.join(tmp, "out_len"), needle="长度", what="reference=wt 不等长")
        _expect_error(L.run, scn_wt, cand_wt, os.path.join(tmp, "out_bad"), reference="both", what="非法 reference")
        # CLI 的 --wt 覆盖
        # CLI 的 --wt 覆盖只改本次配置副本，不改场景对象（同一场景可连续以不同口径复核）
        assert scn_wt.get("liabilities", "reference") == "wt"
        summ5 = L.run(scn_wt, cand_wt, os.path.join(tmp, "out_cli_wt"), wt_sequence=ok1)
        # 覆盖生效：以 ok1 为 WT 时 v_wt 自带的 NSS 成了「新增」→ REMOVE（按场景配置的 WT=W 它本是 PASS）
        assert "v_wt" in summ5["removed"] and "glyco@50NSS" in summ5["removed"]["v_wt"], summ5["removed"]
        assert scn_wt.get("liabilities", "wt_sequence") == W and scn_wt.get("liabilities", "reference") == "wt"

        # ---- ④ 配置自洽：reference=wt 缺 WT / 两者都给 / none 却给 WT / pi_range 反序 / wt_fasta 不存在 → 校验拒绝 ----
        for i, (liab, needle) in enumerate((({"reference": "wt"}, "wt_sequence 或"),
                                            ({"reference": "wt", "wt_sequence": W, "wt_fasta": "x.fasta"}, "不能都给"),
                                            ({"reference": "none", "wt_sequence": W}, "reference=none"),
                                            ({"reference": "none", "pi_range": [9, 6]}, "pi_range"),
                                            ({"reference": "wt", "wt_fasta": "wt.fa"}, "wt_fasta 不存在"))):
            d = _synthetic_scenario_dict()
            d["id"] = f"liab-bad{i}"
            d["liabilities"] = liab
            _expect_error(Scenario.load, _write_scene(tmp, d, name=f"liab-bad{i}"), overrides={"SELFTEST_TMP": tmp},
                          needle=needle, what=f"liabilities 配置 {liab}")
        d = _synthetic_scenario_dict()
        d["id"] = "liab-fa"
        d["liabilities"] = {"reference": "wt", "wt_fasta": "wt.fa"}
        fa_scene = _write_scene(tmp, d, name="liab-fa")
        with open(os.path.join(fa_scene, "wt.fa"), "w", encoding="utf-8") as fh:
            fh.write(f">wt\n{W}\n")
        scn_fa = Scenario.load(fa_scene, overrides={"SELFTEST_TMP": tmp})
        assert not getattr(scn_fa, "_errors", []) and L.load_wt(scn_fa, L.config(scn_fa)) == W, getattr(scn_fa, "_errors", [])

        # ---- ⑤ CLI 接线 ----
        pdd_py = os.path.abspath(os.path.join(CORE_DIR, "..", "pdd.py"))
        out_cli = os.path.join(tmp, "out_cli")
        r = subprocess.run([sys.executable, pdd_py, "liabilities", "--scenario", scn.path, "--set", f"SELFTEST_TMP={tmp}",
                            "--candidates", cand, "--out", out_cli], capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, (r.stdout[-400:], r.stderr[-400:])
        assert "pass=1 remove=3" in r.stdout and os.path.isfile(os.path.join(out_cli, "liabilities.csv")), r.stdout[-300:]
        r = subprocess.run([sys.executable, pdd_py, "liabilities", "--scenario", scn.path, "--set", f"SELFTEST_TMP={tmp}",
                            "--candidates", cand, "--out", out_cli], capture_output=True, text=True, timeout=120)
        assert r.returncode != 0 and "已存在" in (r.stderr + r.stdout), (r.returncode, r.stderr[-200:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ============================================================
# 13) 湿实验基因合成打包（v0.10.2）：密码子优化 / 反译 QC / 双链位点检测 / 单 + 双密码子避让 / 核心子集 / 不覆盖旧包
# ============================================================
def _test_wetlab_package() -> None:
    from . import wetlab as W
    import csv
    import subprocess
    import sys
    from .seqio import read_candidates_rows
    tmp = tempfile.mkdtemp(prefix="pdd_wet_")
    try:
        d = _synthetic_scenario_dict()
        scn = Scenario.load(_write_scene(tmp, d), overrides={"SELFTEST_TMP": tmp})
        prot = "EVQLLESGGGLVQPGGSLRLSCAASGFTFSNYAMSWVRQAPGKGLEWVSAISGSGGSTYYADSVKGRFTISRDNSKNTLYLQMNSLRAEDTAVYYCAAGTTSGSWYFNLWYRQGTQVTVSS"
        cand = os.path.join(tmp, "cands.csv")
        with open(cand, "w", encoding="utf-8", newline="") as fh:
            fh.write("id,sequence,tier\n")
            fh.write(f"coreGT,GT,A\n{('cand1')},{prot},B\n")

        # 纯标准库反译 vs Biopython 对拍（官方实现优先比对，v0.10.2）
        dna = W.codon_optimize(prot)
        assert len(dna) == 3 * len(prot) and W.translate(dna) == prot
        try:
            from Bio.Seq import Seq  # type: ignore
            assert str(Seq(dna).translate()) == prot and str(Seq(W.codon_optimize("GT")).translate()) == "GT"
        except ImportError:
            pass

        # 双链 + 简并位点检测（修复前 dna.find(site) 只查正向、简并位点永不命中）
        sites = W.resolve_sites(["BsaI", "AvaI", "KpnI", "EcoRI"])
        assert sites == {"BsaI": "GGTCTC", "AvaI": "CYCGRG", "KpnI": "GGTACC", "EcoRI": "GAATTC"}, sites
        assert [h[:2] for h in W.site_hits("GGTCTC", sites)] == [("BsaI", 1)]
        assert [h[:2] for h in W.site_hits("GAGACC", sites)] == [("BsaI", 1)]          # 反向互补取向
        assert [h[:2] for h in W.site_hits("CTCGAG", sites)] == [("AvaI", 1)]          # CYCGRG 简并（回文只记一次）
        assert W.site_hits("GAATTC", sites) == [("EcoRI", 1, "=")]                    # 回文位点两链同位 → "="
        assert W.site_hits("GGTCTC", sites)[0][2] == "+" and W.site_hits("GAGACC", sites)[0][2] == "-"
        assert W.revcomp("CYCGRG") == "CYCGRG" and W.revcomp("GGTCTC") == "GAGACC"
        _expect_error(W.resolve_sites, ["NotAnEnzyme"], needle="未知限制酶", what="未知酶名")

        # 最频密码子下 GT → GGTACC（KpnI）→ 单密码子替换消掉
        sites30 = W.resolve_sites(None)
        assert W.codon_optimize("GT") == "GGTACC" and W.site_hits("GGTACC", sites30) == [("KpnI", 1, "=")]
        sf, changes, residual = W.sitefree("GT", "GGTACC", sites30)
        assert residual == [] and len(changes) == 1 and W.translate(sf) == "GT", (sf, changes, residual)
        assert W.site_hits(sf, sites30) == [], W.site_hits(sf, sites30)

        # 双密码子联合：让每个单替换都造出新位点（自定义集合）→ 只有联合替换能解
        pair_sites = {"S1": "GCCGCC", "S2": "GCTGCC", "S3": "GCAGCC", "S4": "GCGGCC",
                      "S5": "GCCGCT", "S6": "GCCGCA", "S7": "GCCGCG"}
        assert W.codon_optimize("AA") == "GCCGCC"
        sf2, ch2, res2 = W.sitefree("AA", "GCCGCC", pair_sites)
        assert res2 == [] and len(ch2) == 2 and W.translate(sf2) == "AA" and sf2 == "GCTGCT", (sf2, ch2, res2)

        # 打包：核心列、位点避让、QC、不覆盖旧包
        rows = read_candidates_rows(cand)
        out = os.path.join(tmp, "pkg")
        info = W.build_package(rows, out, scenario_id=scn.data["id"], sitefree_on=True, core_column="tier", core_value="A")
        assert (info["n"], info["n_core"], info["n_back_translation_ok"], info["n_internal_stops"], info["n_sitefree_residual"]) \
            == (2, 1, 2, 0, 0), info
        with open(os.path.join(out, "MANIFEST.csv"), encoding="utf-8") as fh:
            man = {r["id"]: r for r in csv.DictReader(fh)}
        assert man["coreGT"]["sitefree_dna"] == "GGCACC" and man["coreGT"]["sitefree_residual"] == "-" \
            and man["coreGT"]["sitefree_n_changes"] == "1" and man["coreGT"]["core"] == "1" and man["coreGT"]["tier"] == "A", man["coreGT"]
        assert W.translate(man["cand1"]["sitefree_dna"]) == prot and man["cand1"]["core"] == "0", man["cand1"]["id"]
        for f in ("ALL_protein.fasta", "ALL_dna_ecoli.fasta", "ALL_dna_ecoli_sitefree.fasta", "CORE_protein.fasta",
                  "CORE_dna_ecoli.fasta", "MANIFEST.md", "wetlab_pkg.json"):
            assert os.path.isfile(os.path.join(out, f)), f
        with open(os.path.join(out, "CORE_dna_ecoli.fasta"), encoding="utf-8") as fh:
            core_txt = fh.read()
        assert core_txt.count(">") == 1 and core_txt.startswith(">coreGT"), core_txt[:80]
        with open(os.path.join(out, "ALL_dna_ecoli.fasta"), encoding="utf-8") as fh:
            assert fh.read().count(">") == 2
        _expect_error(W.build_package, rows, out, what="输出目录已存在")                  # 不覆盖已下单的包

        # 自定义首选密码子表：复现历史包（如按另一张表下单的基因）；未列残基沿用默认
        tbl = os.path.join(tmp, "codons.csv")
        with open(tbl, "w", encoding="utf-8") as fh:
            fh.write("amino_acid,codon\nA,GCT\nQ,CAA\nF,TTC\n")
        table = W.load_codon_table(tbl)
        assert W.codon_optimize("AQF", table) == "GCTCAATTC" and W.codon_optimize("AQF") == "GCCCAGTTT"
        assert W.codon_optimize("GT", table) == "GGTACC"                       # 未列残基 = 默认最频
        sf3, ch3, res3 = W.sitefree("GT", "GGTACC", sites30, table=table)
        assert res3 == [] and W.translate(sf3, table) == "GT"
        with open(tbl, "w", encoding="utf-8") as fh:
            fh.write("amino_acid,codon\nA,XXX\n")
        _expect_error(W.load_codon_table, tbl, needle="无效", what="非法密码子表")

        # CLI 接线：--sites 给了即开启避让；--codon-table 复现历史表；--out 已存在 → 非零退出
        pdd_py = os.path.abspath(os.path.join(CORE_DIR, "..", "pdd.py"))
        out_cli = os.path.join(tmp, "pkg_cli")
        r = subprocess.run([sys.executable, pdd_py, "wetlab-pkg", "--scenario", scn.path, "--set", f"SELFTEST_TMP={tmp}",
                            "--candidates", cand, "--out", out_cli, "--sites", "KpnI,EcoRI",
                            "--core-column", "tier", "--core-value", "A"], capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, (r.stdout[-300:], r.stderr[-300:])
        with open(os.path.join(out_cli, "MANIFEST.csv"), encoding="utf-8") as fh:
            man_cli = {x["id"]: x for x in csv.DictReader(fh)}
        assert man_cli["coreGT"]["sitefree_dna"] == "GGCACC" and man_cli["cand1"]["sitefree_residual"] == "-", man_cli
        r = subprocess.run([sys.executable, pdd_py, "wetlab-pkg", "--scenario", scn.path, "--set", f"SELFTEST_TMP={tmp}",
                            "--candidates", cand, "--out", out_cli], capture_output=True, text=True, timeout=120)
        assert r.returncode != 0 and "已存在" in (r.stderr + r.stdout), (r.returncode, r.stderr[-200:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ============================================================
# 14) --set 整值占位符还原布尔 / null 标量（v0.10.2）：布尔开关终于能用 --set 覆盖
# ============================================================
def _test_set_scalar_coercion() -> None:
    from . import paths as P
    tmp = tempfile.mkdtemp(prefix="pdd_set_")
    try:
        d = _synthetic_scenario_dict()
        d["scaffold"]["qc"] = {"free_cys_allowed": "<ALLOW_FLAG>", "expected_cys_count": 2}
        d["docs"]["handoff"] = "<SELFTEST_TMP>/handoff-demo.md"
        scene = _write_scene(tmp, d)                                                  # 目录名 = id
        for raw, want in (("false", False), ("False", False), ("true", True), ("TRUE", True)):
            scn = Scenario.load(scene, overrides={"SELFTEST_TMP": tmp, "ALLOW_FLAG": raw})
            assert scn.get("scaffold", "qc", "free_cys_allowed") is want, (raw, scn.get("scaffold", "qc", "free_cys_allowed"))
            assert scn.get("docs", "handoff") == os.path.join(tmp, "handoff-demo.md")   # 嵌入路径仍是字符串
        for raw in ("0", "abc"):                                               # 非布尔字面量仍是字符串 → schema 明确报类型错
            _expect_error(Scenario.load, scene, overrides={"SELFTEST_TMP": tmp, "ALLOW_FLAG": raw},
                          needle="free_cys_allowed", what=f"--set ALLOW_FLAG={raw}")
        assert P.resolve_obj({"a": "<NUM>"}, {"NUM": "none"})["a"] is None
        assert P.resolve_obj({"a": "<NUM>"}, {"NUM": "~"})["a"] is None
        assert P.resolve_obj({"a": "<NUM>", "b": "x<NUM>"}, {"NUM": "0.42"}) == {"a": "0.42", "b": "x0.42"}   # 数字不转换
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
        "对照 seed 绑定未声明协议": lambda d: d["calibration"]["controls"][0].update({"seed_list_protocols": ["nope"]}),
        "AF3 非法 MSA 封装": lambda d: d["engines"]["primary"].update({"dialect": "alphafold3", "msa_delivery": "sideways"}),
        # 协议固定 s×1：sample 是伪重复，samples > 1 必须在 schema 层被拒（历史 5×5 批次就是这样漏过去的）
        "协议 samples 大于 1": lambda d: d["protocols"]["s05"].update({"samples": 5}),
        # ipSAE 第二轴线：调度只看 ipTM 轴；按「引擎 × 体系」标定的线必须引用已声明的引擎 / 体系，弃置线 < 复核线
        "调度近门引用 ipSAE 线": lambda d: (d["gates"]["s05"].update({"ipsae_discard": 0.3, "ipsae_review": 0.5}),
                                          d.update({"scheduling": {"protocols": {"s05": {"near_gate": "s05_ipsae_discard"}}}})),
        "ipSAE 线引用不存在的体系": lambda d: d["gates"]["s05"].update({"ipsae": {"primary": {"nope": {"discard": 0.3}}}}),
        "ipSAE 线引用不存在的引擎": lambda d: d["gates"]["s05"].update({"ipsae": {"ghost": {"binary": {"discard": 0.3}}}}),
        "ipSAE 弃置线不小于复核线": lambda d: d["gates"]["s05"].update(
            {"ipsae": {"primary": {"binary": {"discard": 0.6, "review": 0.5}}}}),
        "ipSAE 简写弃置线不小于复核线": lambda d: d["gates"]["s05"].update({"ipsae_discard": 0.6, "ipsae_review": 0.5}),
        # v0.9.31 P2：多引擎 / 多体系场景用简写线 → 全部组合读到同一条线（修复前通过校验）
        "ipSAE 简写线用于多引擎场景": lambda d: (
            d["engines"].update({"orthogonal": {**d["engines"]["primary"], "name": "DemoEngine2", "dialect": "opendde"}}),
            d["gates"]["s05"].update({"ipsae_discard": 0.2, "ipsae_review": 0.3})),
        "ipSAE 简写线用于多体系场景": lambda d: (
            d["assemblies"].update({"ternary": {"chains": d["assemblies"]["binary"]["chains"] + [
                {"id": "C", "role": "effector", "source": "target"}]}}),
            d["gates"]["s05"].update({"ipsae_discard": 0.2, "ipsae_review": 0.3})),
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
    say(f"[2] 非法配置拒绝: {rejected}/{len(bad_cases)} 被正确拒绝（含协议 samples>1：固定 s×1；"
        f"含 ipSAE 线的引擎 / 体系 / 线序与「调度只看 ipTM 轴」）")
    # 三个真实案例的协议必须全部是 s×1；且每个 scenario.yaml 必须可解析
    #（[2b] 曾只做正则、从不解析——模板的行内映射缩进错误漏到了 CI 才暴露）
    import yaml as _yaml
    for sid in ("mc4r-vnar", "glp1r-vhh", "tnfr1-vhh", "_template"):
        spath = os.path.join(os.path.dirname(CORE_DIR), "..", "scenarios", sid, "scenario.yaml")
        ytxt = open(spath, encoding="utf-8").read()
        try:
            _yaml.safe_load(ytxt)
        except Exception as e:  # noqa: BLE001
            raise AssertionError(f"{sid} scenario.yaml 无法解析（先修 YAML，再谈语义）: {e}")
        bad_samples = re.findall(r"samples:\s*([2-9]\d*)", ytxt)
        assert not bad_samples, f"{sid} 存在 samples≠1 的协议: {bad_samples}"
    say("[2b] 场景协议全部 s×1（mc4r-vnar / glp1r-vhh / tnfr1-vhh / _template）且 YAML 全部可解析: 通过")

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
        if thr["status"] != "ready" or thr["accepted"] is not False:
            fails.append(f"完整面板应为 ready 且机器派生默认未接受: {thr['status']} / {thr['accepted']}")
        if not t["s1_axis2_highconf"]["same_type_control"]:
            fails.append("同型判定应为 True（合成阳性与设计同骨架同模式）")
        if t["s1_axis2_highconf"]["value"] != max(t["s1_axis2_highconf"]["inputs"]["bg_band_mid"],
                                                 t["s1_axis2_highconf"]["inputs"]["positive_plus_offset"]):
            fails.append("同型时轴二门应取 max(背景项, 阳性项)")
        # 未写回 → 打标拒绝；写回场景正式门（= 接受动作）→ 打标通过
        bg_glob = os.path.join(tmp, "bg", "*", "seed_*", "predictions", "*summary_confidence_sample_0.json")
        _expect_error(labeling.label, scn, thr, [bg_glob], needle="未被接受", what="未写回的派生表打标")
        changed = calibration.apply_gates(scn, thr)
        assert changed and thr["status"] == "ready"
        thr["accepted"] = True
        rows = labeling.label(scn, thr, [bg_glob], engine_key="primary")
        if not rows:
            fails.append("label 未产出任何行")
        say(f"[4] 端到端（合成场景）: 对照 {len(man['jobs'])} 个、背景 n={thr['background']['n']}、"
            f"弃置 {t['s05_discard']['value']} / 复核 {t['s05_review']['value']} / "
            f"轴二 {t['s1_axis2_highconf']['value']}、打标 {len(rows)} 条、状态 {thr['status']}")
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

    # 6-8) 回归用例
    for label_, fn in (("[6] 去重 / 缓存复用 / 补种子 / 缓存归属 / 阈值元数据 / 候选×输入版本打标 / "
                       "预期 seed 集合（PENDING）/ 重复 seed 同口径 / 空清单", _test_scheduling),
                       ("[6b] 双引擎共用计划：按引擎筛选清单分别登记缓存", _test_dual_engine_cache),
                       ("[6c] 评估清单：历史复用 + 新提交作业完整纳入 label/geometry，不漏算复用的 seed",
                        _test_evaluation_manifest),
                       ("[6d] 同名多 seed 历史作业可评估 / 历史复用只认已登记文件 / CIF 完整编号匹配",
                        _test_multi_seed_history),
                       ("[6e] 顺序无关：缓存顺序 / 清单顺序 / 被替代作业 / 异常登记诊断",
                        _test_order_independence),
                       ("[6f] 候选 ID 冲突 / 组合改写 fatal 优先 / 配套文件哈希要求 / 登记身份与布局核对",
                        _test_identity_and_cache_priority),
                       ("[6g] 按记录核对替代关系（0/2/5 历史重名 + 独立复跑）/ 缺哈希合并诊断 / 身份未核实保守隔离",
                        _test_supersession_and_identity_trust),
                       ("[6h] 身份未经核验为默认状态（类型异常早退不归属）/ 同路径坏副本不排除已核验登记 / 多清单合并按记录消费",
                        _test_identity_default_unverified),
                       ("[6i] 物理文件身份（软链接 / 硬链接别名只算一份）/ 双指纹归属两道核对 / 坏路径字段不进排除集合 / 复用输出目录拒绝残留 / 无效摘要格式不算证据",
                        _test_physical_identity_and_fingerprint_checks),
                       ("[7] AF3 MSA 内联与路径 / 落盘校验 / 内容指纹 / 对照按协议取 seeds", _test_af3_msa),
                       ("[8] 几何四态判定（缺读数/解析失败 → INCOMPLETE；补跑未齐 → PENDING；按输入指纹分组）",
                        _test_geometry_states),
                       ("[9] 接口置信度 ipSAE：官方脚本进程内封装（与官方 CLI 对拍）/ label 第二轴任一越线即降级 / "
                        "缺 PAE → INCOMPLETE / geometry 判据与只报告", _test_ipsae),
                       ("[10] CLI 端到端：合并跨协议清单时统计与核验同口径（其他协议损坏不中断本协议评估、"
                        "复用统计只计本协议、本协议损坏仍拦截）", _test_cli_cross_protocol),
                       ("[11] S1 双引擎同向判定：同向 hi / OD 象限 C partial / OD 阴性 fail / 非收敛 other / "
                        "缺 OD 不放行 / both_strict 优先 / 近似模式 / 守卫对历史 strict_hi 产物必拦", _test_s1_concordance),
                       ("[12] 序列 liabilities 预扫：糖基化 / Cys 数硬剔除（WT 相对 vs 全序列、free_cys_allowed）/ 注记 / "
                        "PASS 子集原列回写 / 配置自洽 / CLI", _test_liabilities_scan),
                       ("[13] 湿实验基因合成打包：最频密码子 + 反译对拍 / 双链与简并位点检测 / 单 + 双密码子避让 / "
                        "核心子集 / 不覆盖旧包 / CLI", _test_wetlab_package),
                       ("[14] --set 整值占位符还原布尔 / null 标量（布尔开关可覆盖，嵌入路径仍是字符串）", _test_set_scalar_coercion)):
        try:
            fn()
            say(f"{label_}: 通过")
        except Exception as e:  # noqa: BLE001
            import traceback
            fails.append(f"{label_} 异常: {type(e).__name__}: {e}\n{traceback.format_exc()[-600:]}")

    if fails:
        print("自检失败:")
        for f in fails:
            print("  -", f)
        return 1
    print("自检全部通过")
    return 0
