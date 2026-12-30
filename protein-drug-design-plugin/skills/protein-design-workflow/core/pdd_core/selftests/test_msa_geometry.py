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
from .test_ipsae_cli import _aggregate_rows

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
    from .. import identity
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
        from .. import scheduling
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
    from .. import results as R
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


