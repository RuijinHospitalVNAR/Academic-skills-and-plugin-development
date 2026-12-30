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

from .. import calibration, engine_inputs, geometry, labeling, schema
from ..scenario import Scenario, ScenarioError

CORE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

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
