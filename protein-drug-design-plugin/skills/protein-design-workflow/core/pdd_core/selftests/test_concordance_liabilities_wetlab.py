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

def _test_s1_concordance() -> None:
    """[11] S1 双引擎同向判定（v0.9.35）：战役复盘——label 单引擎逐行无跨引擎 join，
    strict_hi 曾只检主引擎 → OD 象限 C 候选漏进后续阶段。覆盖：同向 hi / OD C partial / OD 阴性 fail /
    非收敛 other / 缺 OD NOT_EVALUATED / both_strict 优先 / 守卫对历史产物必拦。"""
    import csv as _csv
    import tempfile
    from .. import concordance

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
    from .. import liabilities as L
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
    from .. import wetlab as W
    import csv
    import subprocess
    import sys
    from ..seqio import read_candidates_rows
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
    from .. import paths as P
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


