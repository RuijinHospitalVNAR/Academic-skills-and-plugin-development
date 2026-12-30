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
    from .. import ipsae as IPSAE
    from .. import results as R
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
        from .. import scheduling as SCH
        _expect_error(SCH.config, scn_bad, "s05", needle="ipTM 轴", what="调度近门引用 ipSAE 线")
        from ..calibration import scenario_thresholds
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
        from .. import engine_inputs as EI
        from .. import identity
        from .. import scheduling as SCH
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
        from .. import identity as _ident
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
