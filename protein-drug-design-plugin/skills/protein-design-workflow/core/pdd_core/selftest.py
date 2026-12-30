"""selftest — 核心自检入口（测试模块拆分于 pdd_core/selftests/）。

运行 `python pdd.py selftest` 会执行全部 22 组回归测试，证明「核心不含场景值」且「新增场景只靠配置即可跑通」。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from typing import List

from . import calibration, engine_inputs, labeling, schema
from .scenario import Scenario, ScenarioError
from .selftests.common import (
    ALLOWED_SUBSTRINGS,
    CORE_DIR,
    FORBIDDEN_TOKENS,
    _core_files,
    _expect_error,
    _fake_result,
    _fake_results,
    _synthetic_scenario_dict,
    _write_scene,
    _write_synthetic,
    check_no_scenario_tokens,
)
from .selftests.test_concordance_liabilities_wetlab import (
    _test_liabilities_scan,
    _test_s1_concordance,
    _test_set_scalar_coercion,
    _test_wetlab_package,
)
from .selftests.test_identity import (
    _test_identity_and_cache_priority,
    _test_identity_default_unverified,
    _test_order_independence,
    _test_physical_identity_and_fingerprint_checks,
    _test_supersession_and_identity_trust,
)
from .selftests.test_ipsae_cli import (
    _aggregate_rows,
    _ipsae_expected,
    _test_cli_cross_protocol,
    _test_ipsae,
    _write_full_data,
    _write_mmcif,
)
from .selftests.test_msa_geometry import _af3_scenario, _test_af3_msa, _test_geometry_states
from .selftests.test_scheduling_cache import (
    _test_dual_engine_cache,
    _test_evaluation_manifest,
    _test_multi_seed_history,
    _test_scheduling,
)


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
