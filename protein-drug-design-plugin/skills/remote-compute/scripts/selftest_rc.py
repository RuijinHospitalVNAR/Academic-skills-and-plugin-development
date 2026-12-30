#!/usr/bin/env python3
"""remote-compute 配套脚本的回归自检（合成数据：不连远端、不用 GPU、不跑引擎）。

用法:
  python3 skills/remote-compute/scripts/selftest_rc.py                            # A / B / C 三组
  python3 skills/remote-compute/scripts/selftest_rc.py --verbose                  # 逐项打印
  python3 skills/remote-compute/scripts/selftest_rc.py --docker <含 python3 的镜像>  # 加跑 D 组

分组:
  A  accept_check.py                按清单逐项验收：缺失 / 空壳 / 额外 / 多条 / 缺结构 / **结构不可用
                                    （实际解析，空 CIF 拦下）** / 缺 PAE（逐清单行依据）/**PAE 维度不符
                                    （2×2 占位矩阵 vs 结构 token 数）** / **归属冲突（一份结果被两个协议
                                    认领）** / 精简包 / 同五元组多行 / 缺 seed 的旧清单
  B  pack_results.sh + recv_check.sh  必需产物配对核对、相对路径清单、pipefail、.part、逐项 SHA-256、
                                    **收包三方核对（清单 ↔ 哈希清单 ↔ 解包产物：缺哈希行 / 夹带都拦）**、
                                    **软链在源端处理（可解析 → tar -h 实体入包；悬空 → 明确报错）**
                                    （截断 / 篡改 / 缺成员都确认不了）
  C  端到端                          schedule → 合成引擎输出 → 打包 → 收包 → 验收 → cache 登记 → label；
                                    并复现 v0.9.26 旧示例（只收 cif + summary）被 cache 拒登
  D  docker stop 语义（可选）        SIGTERM 是否送得到引擎取决于容器入口写法（需本机 Docker + 含 python3 的镜像）
依赖: bash、tar、zstd、sha256sum；同插件 protein-design-workflow/core（≥ v0.9.17）及其运行依赖
      （结构解析需 biopython）。退出码: 0 全部通过 / 1 有失败 / 2 环境或参数错误。只写临时目录。
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, List

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.abspath(os.path.join(HERE, "..", "..", "protein-design-workflow", "core"))
sys.path.insert(0, CORE)

from pdd_core import identity, labeling  # noqa: E402
from pdd_core import scheduling as SCH  # noqa: E402
from pdd_core.scenario import Scenario  # noqa: E402
from pdd_core.selftest import _synthetic_scenario_dict, _write_full_data, _write_mmcif, _write_scene  # noqa: E402

PACK = os.path.join(HERE, "pack_results.sh")
RECV = os.path.join(HERE, "recv_check.sh")
ACCEPT = os.path.join(HERE, "accept_check.py")
CHAINS = {"A": 30, "B": 30}
TOK = {"A": 2, "B": 2}            # A 组用小结构：4 token → PAE 须为 4×4（维度核对）
GOOD_PAE = {"token_pair_pae": [[0.1, 0.2], [0.3, 0.4]]}   # B 组用：打包收包不解析内容

TALLY: Dict[str, List[int]] = {}
FAILS: List[str] = []
VERBOSE = False


def check(group: str, name: str, cond: bool, detail: Any = "") -> None:
    t = TALLY.setdefault(group, [0, 0])
    t[1] += 1
    if cond:
        t[0] += 1
    else:
        FAILS.append(f"[{group}] {name}  ← {detail}")
    if VERBOSE or not cond:
        print(("  通过  " if cond else "  失败  ") + f"[{group}] {name}" + ("" if cond else f"  ← {detail}"))


def pdir(root, job: str, seed: int) -> pathlib.Path:
    d = pathlib.Path(root, "primary_out", "g0", job, f"seed_{seed}", "predictions")
    d.mkdir(parents=True, exist_ok=True)
    return d


def pack(root: str, need: str, *mode: str, out: str = None, script: str = PACK):
    """与文档同形：bash -s -- <out_root> <need> [mode] < pack_results.sh [> 包]"""
    kw = {"stdout": open(out, "wb")} if out else {"stdout": subprocess.PIPE}
    with open(script, "rb") as fin:
        r = subprocess.run(["bash", "-s", "--", root, need, *mode], stdin=fin, stderr=subprocess.PIPE, **kw)
    if out:
        kw["stdout"].close()
        third: Any = out
    else:
        third = r.stdout.decode()
    return r.returncode, r.stderr.decode()[-600:], third


def recv(part: str, dest: str):
    r = subprocess.run(["bash", RECV, part, dest], capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr)[-700:]


def members(archive: str) -> List[str]:
    z = subprocess.run(["zstd", "-dc", archive], capture_output=True)
    t = subprocess.run(["tar", "-tf", "-"], input=z.stdout, capture_output=True)
    return [m for m in t.stdout.decode().split("\n") if m]


def repack(root: str, out: str, *extra_members: str) -> None:
    """按打包命令重新封包，**故意不带 -h**（伪造外来 / 被动过的归档：软链保持软链、可夹带成员）"""
    members = ["./.ship/filelist.txt", "./.ship/filelist.sha256", "./.ship/need.txt", *extra_members]
    cmd = (f"cd {json.dumps(root)} && tar -cf - --no-recursion -T .ship/filelist.txt "
           + " ".join(json.dumps(m) for m in members) + f" | zstd -3 -q > {json.dumps(out)}")
    subprocess.run(["bash", "-c", cmd], capture_output=True, check=True)


# ===================================================================== A. accept_check.py
def group_accept(tmp: str) -> None:
    g = "A"

    def scene(name: str, ipsae: bool = False) -> str:
        d = _synthetic_scenario_dict()
        d["id"] = name
        gate = {"discard": 0.5, "review": 0.8, "source": "manual"}
        if ipsae:
            gate["ipsae"] = {"primary": {"binary": {"discard": 0.2, "review": 0.25, "variant": "max"}}}
        d["gates"] = {"s05": gate, "s1": {"source": "s00"}}
        return _write_scene(tmp, d, name=name)

    def result(root, job: str, seed: int, cif: bool = False, pae: str = None,
               summary_body: Any = None, cif_body: str = None) -> None:
        dd = pdir(root, job, seed)
        body = {"iptm": 0.9} if summary_body is None else summary_body
        name = f"{job}_summary_confidence_sample_0.json"
        if summary_body == "TRUNC":
            (dd / name).write_text("{truncated")
        else:
            (dd / name).write_text(json.dumps(body))
        cp = dd / f"{job}_sample_0.cif"
        if cif_body == "EMPTY":
            cp.write_text("")                       # 空 CIF：能过打包 / 收包，下游解析必炸
        elif cif_body == "GARBAGE":
            cp.write_text("this is not a cif at all\n")
        elif cif:
            _write_mmcif(str(cp), TOK)              # 真实 mmCIF（Biopython 可解析，4 token）
        fd = dd / f"{job}_full_data_sample_0.json"
        if pae == "good":
            _write_full_data(str(fd), TOK, 0.3, 4.0)          # 4×4，与结构 token 数一致
        elif pae == "small":
            _write_full_data(str(fd), {"A": 1, "B": 1}, 0.3, 4.0)   # 2×2 合法方阵，维度对不上
        elif pae == "junk":
            fd.write_text("{}")

    def manifest(path: str, rows: List[Dict[str, Any]]) -> None:
        with open(path, "w") as fh:
            for r in rows:
                fh.write(json.dumps({"id": r["job_name"], "protocol": "s05", "engine_key": "primary",
                                     "assembly": "binary", **r}) + "\n")

    def run(scn: str, ev: str, root: str, *extra: str):
        r = subprocess.run([sys.executable, ACCEPT, "--scenario", scn, "--requests", ev, "--root", root,
                            "--set", f"SELFTEST_TMP={tmp}", "--json", *extra], capture_output=True, text=True)
        return r.returncode, (json.loads(r.stdout) if r.stdout.strip().startswith("{") else None), r.stderr[-300:]

    # A1 缺失 / 空壳 / 缺结构 / **结构不可用** / 缺 PAE / **PAE 维度不符** / 额外 / 多条结果
    s_a = scene("rc-accept-a")
    root_a = pathlib.Path(tmp, "rootA")
    result(root_a, "jobA", 1000, cif=True, pae="good")       # 清单 pae_required → 全部可用
    result(root_a, "jobA", 1001, cif=True)                   # pae_required 但无 full_data → 缺 PAE
    result(root_a, "jobA", 1002)                             # 只有 summary → 缺结构
    # jobA seed 1003：目录都不建 → 缺失
    result(root_a, "jobA", 1004, summary_body="TRUNC")       # 空壳 → 不可解析 + 缺失
    result(root_a, "jobA", 1006, cif=True)                   # 未要求 PAE → 齐（不该被误报缺 PAE）
    result(root_a, "jobA", 1007, cif=True, cif_body="EMPTY")     # 空 CIF → 结构不可用（新查实际解析）
    result(root_a, "jobA", 1008, cif=True, pae="small")          # 2×2 PAE + 4 token 结构 → 维度不符
    result(root_a, "jobA", 1009, cif=True)                   # 清单外 → 额外
    result(pathlib.Path(tmp, "rootA", "dup"), "jobA", 1000, cif=True, pae="good")  # 同 (job, seed) 第二份 → 多条
    pathlib.Path(root_a, "other", "seed_1", "predictions").mkdir(parents=True)
    pathlib.Path(root_a, "other", "seed_1", "predictions", "other_summary_confidence_sample_0.json").write_text("garbage")
    ev_a = str(pathlib.Path(tmp, "evA.jsonl"))
    manifest(ev_a, [{"job_name": "jobA", "seed": 1000, "reused": False, "pae_required": True},
                    {"job_name": "jobA", "seed": 1001, "reused": False, "pae_required": True},
                    {"job_name": "jobA", "seed": 1002, "reused": False},
                    {"job_name": "jobA", "seed": 1003, "reused": False},
                    {"job_name": "jobA", "seed": 1004, "reused": False},
                    {"job_name": "jobA", "seed": 1005, "reused": True},
                    {"job_name": "jobA", "seed": 1006, "reused": False},
                    {"job_name": "jobA", "seed": 1007, "reused": False},
                    {"job_name": "jobA", "seed": 1008, "reused": False, "pae_required": True}])
    rc, j, err = run(s_a, ev_a, str(root_a))
    check(g, "不可用结果存在时不通过（退出码 1）", rc == 1, (rc, err))
    check(g, "缺失 = {1003, 1004}（空壳按缺失计）", bool(j) and {x[3] for x in j["missing"]} == {1003, 1004}, j and j["missing"])
    check(g, "缺结构 = {1002}", bool(j) and [x[3] for x in j["no_structure"]] == [1002], j and j["no_structure"])
    check(g, "结构不可用 = {1007}（空 CIF 实际解析拦下）",
          bool(j) and [x["tag"][3] for x in j["bad_structure"]] == [1007]
          and j["bad_structure"][0]["structure"].endswith("jobA_sample_0.cif"), j and j["bad_structure"])
    check(g, "缺 PAE = {1001}，依据只有本行的 pae_required",
          bool(j) and [x[0][3] for x in j["no_pae"]] == [1001] and j["no_pae"][0][1] == ["清单行 pae_required"], j and j["no_pae"])
    check(g, "PAE 维度不符 = {1008}（矩阵 2×2 vs 结构 4 token）",
          bool(j) and [x["tag"][3] for x in j["pae_dim_mismatch"]] == [1008]
          and j["pae_dim_mismatch"][0]["matrix"] == [2, 2] and j["pae_dim_mismatch"][0]["tokens"] == 4, j and j["pae_dim_mismatch"])
    check(g, "归属冲突 = []（本组无双协议认领）", bool(j) and j["conflicts"] == [], j and j["conflicts"])
    check(g, "未要求 PAE 的 1006 不被误报", bool(j) and 1006 not in {x[0][3] for x in j["no_pae"]}, j and j["no_pae"])
    check(g, "历史复用 1005 不计缺失", bool(j) and 1005 not in {x[3] for x in j["missing"]})
    check(g, "额外 = 清单外 1009 + 异物空壳（期望作业的空壳不算额外）",
          bool(j) and len(j["extra"]) == 2 and any("seed_1009" in p for p in j["extra"]) and any("/other/" in p for p in j["extra"])
          and not any("seed_1004" in p for p in j["extra"]), j and j["extra"])
    check(g, "多条结果 = 1000（两份）", bool(j) and [x[0][3] for x in j["multiple"]] == [1000], j and j["multiple"])
    check(g, "不可解析 = 期望空壳 + 异物空壳", bool(j) and len(j["unparseable"]) == 2, j and j["unparseable"])
    check(g, "n_new=8 / n_reused=1 / n_ok=2（1000 与 1006 完全可用）",
          bool(j) and j["n_new"] == 8 and j["n_reused"] == 1 and j["n_ok"] == 2, j and (j["n_new"], j["n_reused"], j["n_ok"]))

    # A1b **归属冲突**：同名同 seed 的 s05 + s1 两行，包里只有一份结果——报冲突而不是 2/2
    root_c2 = pathlib.Path(tmp, "rootConf")
    result(root_c2, "jobA", 1010, cif=True)
    ev_c2 = str(pathlib.Path(tmp, "evConf.jsonl"))
    manifest(ev_c2, [{"job_name": "jobA", "seed": 1010, "reused": False},
                     {"job_name": "jobA", "seed": 1010, "reused": False, "protocol": "s1"}])
    rc, j, err = run(s_a, ev_c2, str(root_c2))
    check(g, "双协议认领同一结果 → 不通过（退出码 1）", rc == 1, (rc, err))
    check(g, "归属冲突 = 1 项，claimed_by 是先认领的 s05 行",
          bool(j) and len(j["conflicts"]) == 1
          and j["conflicts"][0]["claimed_by"] == ["primary", "s05", "jobA", 1010, 0]
          and j["conflicts"][0]["tag"] == ["primary", "s1", "jobA", 1010, 0]
          and j["conflicts"][0]["path"].endswith("seed_1010/predictions/jobA_summary_confidence_sample_0.json"),
          j and j["conflicts"])
    check(g, "冲突行不计入配对齐全（n_ok=1 / n_new=2，不是 2/2）",
          bool(j) and j["n_ok"] == 1 and j["n_new"] == 2, j and (j["n_ok"], j["n_new"]))
    r = subprocess.run([sys.executable, ACCEPT, "--scenario", s_a, "--requests", ev_c2, "--root", str(root_c2),
                        "--set", f"SELFTEST_TMP={tmp}"], capture_output=True, text=True)
    check(g, "文本输出点名归属冲突 + 冲突未解决前不要登记 / 清理",
          r.returncode == 1 and "[归属冲突]" in r.stdout and "不要登记 / 清理" in r.stdout, r.stdout[-500:])

    # A2 齐全包通过；额外默认阻断、--allow-extra 放行
    root_b = pathlib.Path(tmp, "rootB")
    result(root_b, "jobB", 2000, cif=True, pae="good")
    result(root_b, "jobB", 2001, cif=True, pae="good")
    ev_b = str(pathlib.Path(tmp, "evB.jsonl"))
    manifest(ev_b, [{"job_name": "jobB", "seed": 2000, "pae_required": True},
                    {"job_name": "jobB", "seed": 2001, "pae_required": True}])
    rc, j, err = run(s_a, ev_b, str(root_b))
    check(g, "齐全（结构可解析 + PAE 维度一致）→ 退出码 0，配对 2/2", rc == 0 and j["n_ok"] == 2, (rc, err, j))
    result(root_b, "jobB", 2099, cif=True)
    rc, j, err = run(s_a, ev_b, str(root_b))
    check(g, "出现清单外结果 → 退出码 1 且列入额外", rc == 1 and len(j["extra"]) == 1, (rc, j and j["extra"]))
    rc, j, err = run(s_a, ev_b, str(root_b), "--allow-extra")
    check(g, "--allow-extra → 退出码 0（仍列出额外）", rc == 0 and len(j["extra"]) == 1, (rc, err))

    # A3 两类文件计数都是 2，实际只有 1 对匹配（结构样本编号错位）
    root_c = pathlib.Path(tmp, "rootC")
    result(root_c, "jobC", 3000, cif=True)
    result(root_c, "jobC", 3001)
    (root_c / "primary_out" / "g0" / "jobC" / "seed_3001" / "predictions" / "jobC_sample_1.cif").write_text("data_x\n")
    n_cif = len(list(root_c.rglob("*_sample_*.cif")))
    n_sum = len(list(root_c.rglob("*summary_confidence_sample_*.json")))
    ev_c = str(pathlib.Path(tmp, "evC.jsonl"))
    manifest(ev_c, [{"job_name": "jobC", "seed": 3000}, {"job_name": "jobC", "seed": 3001}])
    rc, j, err = run(s_a, ev_c, str(root_c))
    check(g, "前提：cif 数 == summary 数 == 2", n_cif == 2 and n_sum == 2, (n_cif, n_sum))
    check(g, "计数相等仍逐项匹配后 1/2：3001 缺结构，不通过",
          rc == 1 and j["n_ok"] == 1 and [x[3] for x in j["no_structure"]] == [3001], (rc, j))

    # A4 需要 PAE 的其它依据：场景 ipSAE 线 / --require-pae
    s_d = scene("rc-accept-d", ipsae=True)
    root_d = pathlib.Path(tmp, "rootD")
    result(root_d, "jobD", 4000, cif=True)
    result(root_d, "jobD", 4001, cif=True, pae="junk")       # 有文件但不是方阵
    ev_d = str(pathlib.Path(tmp, "evD.jsonl"))
    manifest(ev_d, [{"job_name": "jobD", "seed": 4000}, {"job_name": "jobD", "seed": 4001}])
    rc, j, err = run(s_d, ev_d, str(root_d))
    check(g, "场景 ipSAE 线 → 无 full_data 与无效方阵都报缺 PAE",
          rc == 1 and {x[0][3] for x in j["no_pae"]} == {4000, 4001}
          and all("场景 ipSAE 线 primary×binary" in x[1] for x in j["no_pae"]), (rc, j and j["no_pae"]))
    root_d2 = pathlib.Path(tmp, "rootD2")
    result(root_d2, "jobD", 4000, cif=True)
    ev_d2 = str(pathlib.Path(tmp, "evD2.jsonl"))
    manifest(ev_d2, [{"job_name": "jobD", "seed": 4000}])
    rc, j, err = run(s_a, ev_d2, str(root_d2))
    check(g, "无任何依据时不要求 PAE → 通过", rc == 0, (rc, err))
    rc, j, err = run(s_a, ev_d2, str(root_d2), "--require-pae")
    check(g, "--require-pae → 报缺 PAE", rc == 1 and j["no_pae"][0][1] == ["--require-pae"], (rc, j and j["no_pae"]))

    # A5 旧式清单缺 seed → 退出码 2
    ev_e = str(pathlib.Path(tmp, "evE.jsonl"))
    manifest(ev_e, [{"job_name": "jobE"}])
    r = subprocess.run([sys.executable, ACCEPT, "--scenario", s_a, "--requests", ev_e, "--root", str(root_b),
                       "--set", f"SELFTEST_TMP={tmp}"], capture_output=True, text=True)
    check(g, "旧清单缺 seed → 退出码 2 + 提示重新登记",
          r.returncode == 2 and "重新 cache 登记" in r.stderr, (r.returncode, r.stderr[-200:]))

    # A6 精简包（只做 ipTM 汇总）：跳过结构 / PAE 维度核对
    root_f = pathlib.Path(tmp, "rootF")
    result(root_f, "jobF", 5000)
    result(root_f, "jobF", 5001)
    ev_f = str(pathlib.Path(tmp, "evF.jsonl"))
    manifest(ev_f, [{"job_name": "jobF", "seed": 5000}, {"job_name": "jobF", "seed": 5001}])
    rc, j, err = run(s_a, ev_f, str(root_f))
    check(g, "精简包默认 → 缺结构 2 项，不通过", rc == 1 and len(j["no_structure"]) == 2, (rc, j and j["no_structure"]))
    rc, j, err = run(s_a, ev_f, str(root_f), "--summary-only")
    check(g, "--summary-only → 通过（配对 2/2）", rc == 0 and j["n_ok"] == 2, (rc, err, j))
    rc, j, err = run(s_a, ev_f, str(root_f), "--summary-only", "--require-pae")
    check(g, "--summary-only 与 --require-pae 冲突 → 退出码 2（v0.9.32 P2）", rc == 2 and j is None, (rc, err))
    rc, j, err = run(s_a, ev_f, str(root_f), "--need", "ipsae")
    check(g, "--need ipsae（不精简）→ 缺 PAE 2 项", rc == 1 and len(j["no_pae"]) == 2, (rc, j and j["no_pae"]))

    # A7 同一五元组多行（历史复跑登记了两批，**输入指纹相同**）：包里一份即齐、不算冲突；PAE 依据取并集
    root_g2 = pathlib.Path(tmp, "rootG")
    result(root_g2, "jobG", 6000, cif=True)
    ev_g = str(pathlib.Path(tmp, "evG.jsonl"))
    manifest(ev_g, [{"job_name": "jobG", "seed": 6000, "fingerprint": "aaaa"},
                    {"job_name": "jobG", "seed": 6000, "fingerprint": "aaaa", "pae_required": True,
                     "pae_run_flag": "--need_atom_confidence true"}])
    rc, j, err = run(s_a, ev_g, str(root_g2))
    check(g, "同五元组多行（指纹一致）：新提交计 1 项、无冲突；任一行要求 PAE 即缺 PAE（依据并集）",
          rc == 1 and j["n_new"] == 1 and j["conflicts"] == [] and j["no_pae"][0][1] == ["清单行 pae_required"], (rc, j))
    r = subprocess.run([sys.executable, ACCEPT, "--scenario", s_a, "--requests", ev_g, "--root", str(root_g2),
                        "--set", f"SELFTEST_TMP={tmp}"], capture_output=True, text=True)
    check(g, "文本输出给出重跑开关",
          r.returncode == 1 and "运行端带了 PAE 开关（--need_atom_confidence true）" in r.stdout, r.stdout[-400:])
    # 同键多行但输入指纹不同 = 归属不明（v0.9.34 P1-2）：统一拒绝，不再随行顺序择一
    ev_g2 = str(pathlib.Path(tmp, "evG2.jsonl"))
    manifest(ev_g2, [{"job_name": "jobG", "seed": 6000, "fingerprint": "aaaa"},
                     {"job_name": "jobG", "seed": 6000, "fingerprint": "bbbb"}])
    rc, j, err = run(s_a, ev_g2, str(root_g2))
    check(g, "同五元组多行但指纹不同 → 退出码 2，列出冲突行",
          rc == 2 and "多个输入指纹" in err and "evG2.jsonl:1" in err and "evG2.jsonl:2" in err, (rc, err))

    # A8 空清单 ≠ 全部复用（v0.9.31 P1）：空 evaluation.jsonl 下任何包都会 0/0 通过——改为输入错误；
    #    非空清单全部 reused=True 才是「全部复用」：通过但明确说明「无新结果可验」
    ev_empty = str(pathlib.Path(tmp, "evEmpty.jsonl"))
    open(ev_empty, "w").close()
    rc, j, err = run(s_a, ev_empty, str(root_b))
    check(g, "空评估清单 → 退出码 2（不是 0/0 通过）", rc == 2 and j is None and "评估清单为空" in err, (rc, err))
    ev_allreused = str(pathlib.Path(tmp, "evAllReused.jsonl"))
    manifest(ev_allreused, [{"job_name": "jobD", "seed": 4000, "reused": True}])   # rootD2 只有 jobD 4000，无夹带
    rc, j, err = run(s_a, ev_allreused, str(root_d2))
    check(g, "全部复用的非空清单 → 通过且 all_reused=True、n_new=0",
          rc == 0 and j["all_reused"] is True and j["n_new"] == 0, (rc, j, err))
    r = subprocess.run([sys.executable, ACCEPT, "--scenario", s_a, "--requests", ev_allreused, "--root", str(root_d2),
                        "--set", f"SELFTEST_TMP={tmp}"], capture_output=True, text=True)
    check(g, "全部复用的文本输出明确「无新结果可验」", "全部为历史复用" in r.stdout, r.stdout[-300:])
    # 全部复用 + 包里有清单外结果 → 仍按夹带拦（「无新结果」不等于不查夹带）
    rc, j, err = run(s_a, ev_allreused, str(root_b))
    check(g, "全部复用但包里有清单外结果 → 不通过（夹带照拦）", rc == 1 and len(j["extra"]) == 3, (rc, j and j["extra"]))

    # A9 必需链（v0.9.31 P1）：CIF 可解析、token 数对、PAE 维度对，但体系声明的链缺一条 → 结构不可用
    root_i = pathlib.Path(tmp, "rootI")
    result(root_i, "jobI", 7100, cif=True, pae="good")
    cp = root_i / "primary_out" / "g0" / "jobI" / "seed_7100" / "predictions" / "jobI_sample_0.cif"
    cp.write_text(cp.read_text().replace(" B ", " C "))        # 链 B 改名 C：体系需要 {A, B}，结构里是 {A, C}
    ev_i = str(pathlib.Path(tmp, "evI.jsonl"))
    manifest(ev_i, [{"job_name": "jobI", "seed": 7100, "pae_required": True}])
    rc, j, err = run(s_a, ev_i, str(root_i))
    check(g, "缺必需链 → 结构不可用（why 点名缺的链），不通过",
          rc == 1 and len(j["bad_structure"]) == 1 and "缺必需链 ['B']" in j["bad_structure"][0]["why"], (rc, j and j["bad_structure"]))

    # A10 原子数组截短（v0.9.31 P1）：方阵维度对、链齐，但 atom_plddt 比结构原子数短 → 官方 ipsae.py 必报错
    root_j = pathlib.Path(tmp, "rootJ")
    result(root_j, "jobJ", 7200, cif=True, pae="good")
    fp = root_j / "primary_out" / "g0" / "jobJ" / "seed_7200" / "predictions" / "jobJ_full_data_sample_0.json"
    d_json = json.loads(fp.read_text())
    d_json["atom_plddt"] = d_json["atom_plddt"][:-3]
    fp.write_text(json.dumps(d_json))
    ev_j = str(pathlib.Path(tmp, "evJ.jsonl"))
    manifest(ev_j, [{"job_name": "jobJ", "seed": 7200, "pae_required": True}])
    rc, j, err = run(s_a, ev_j, str(root_j))
    check(g, "atom_plddt 截短 → PAE 原子数组不符，不通过",
          rc == 1 and len(j["pae_atoms_mismatch"]) == 1 and j["pae_atoms_mismatch"][0]["structure_atoms"] > 0
          and j["pae_atoms_mismatch"][0]["n_atoms"] == j["pae_atoms_mismatch"][0]["structure_atoms"] - 3, (rc, j, err))

    # A11 档位透传（v0.9.31 P2）：清单 / 场景都没要求 PAE 时，错维度的 full_data 不能默认通过；
    #     --need summary = 精简包（跳结构 / 维度）；--need ipsae = 要求 PAE；checks 逐项列出实际执行项
    root_k = pathlib.Path(tmp, "rootK")
    result(root_k, "jobK", 7300, cif=True, pae="small")        # 2×2 合法方阵 vs 4 token：没有任何依据要求 PAE
    ev_k = str(pathlib.Path(tmp, "evK.jsonl"))
    manifest(ev_k, [{"job_name": "jobK", "seed": 7300}])
    rc, j, err = run(s_a, ev_k, str(root_k))
    check(g, "无任何依据要求 PAE：包里带了错维度 full_data 仍被点名（不默认通过）",
          rc == 1 and len(j["pae_dim_mismatch"]) == 1
          and any("PAE 维度" in c["name"] and c["executed"] == 1 for c in j["checks"]), (rc, j, err))
    rc, j, err = run(s_a, ev_k, str(root_k), "--need", "summary")
    check(g, "--need summary → 跳过结构 / 维度核对（精简包口径）通过，checks 逐项标跳过",
          rc == 0 and j["need"] == "summary"
          and any("PAE 维度" in c["name"] and c["executed"] == 0 and c["skipped"] >= 1 for c in j["checks"])
          and not any("PAE 维度" in c["name"] and c["executed"] > 0 for c in j["checks"]), (rc, j, err))
    result(root_k, "jobK", 7301, cif=True)                      # 没有 full_data 的新结果
    manifest(ev_k, [{"job_name": "jobK", "seed": 7300}, {"job_name": "jobK", "seed": 7301}])
    rc, j, err = run(s_a, ev_k, str(root_k), "--need", "ipsae")
    check(g, "--need ipsae → 等同 --require-pae：缺 full_data 的结果报缺 PAE",
          rc == 1 and {x[0][3] for x in j["no_pae"]} == {7301} and "--require-pae" in j["no_pae"][0][1], (rc, j and j["no_pae"]))

    # A12 作业名错配（v0.9.32 P1）：目录 J 里放一套 J_rerun_* 文件 → 不认领、单独成类、不通过
    root_m = pathlib.Path(tmp, "rootM")
    result(root_m, "J", 7400, cif=True, pae="good")            # 先按正确名字建
    dd = root_m / "primary_out" / "g0" / "J" / "seed_7400" / "predictions"
    for f in dd.iterdir():
        f.rename(dd / f.name.replace("J_", "J_rerun_", 1))
    ev_m = str(pathlib.Path(tmp, "evM.jsonl"))
    manifest(ev_m, [{"job_name": "J", "seed": 7400, "pae_required": True}])
    rc, j, err = run(s_a, ev_m, str(root_m))
    check(g, "作业名错配 → 不通过并点名两边（目录 J / 文件名 J_rerun）",
          rc == 1 and len(j["name_mismatch"]) == 1 and j["name_mismatch"][0]["dir_job"] == "J"
          and j["name_mismatch"][0]["file_job"] == "J_rerun" and j["n_ok"] == 0, (rc, j, err))
    rc, err, _ = pack(str(root_m), "ipsae", "--check")
    check(g, "作业名错配：pack_results --check → 7（源端就拦）", rc == 7 and "作业名错配" in err, (rc, err))

    # A13 字段类型错误 / 非方阵（v0.9.32 P1-b）：atom_plddt 写成字符串、无 PAE 要求时的非方阵，都点名
    root_n = pathlib.Path(tmp, "rootN")
    result(root_n, "jobN", 7500, cif=True, pae="good")
    fp = root_n / "primary_out" / "g0" / "jobN" / "seed_7500" / "predictions" / "jobN_full_data_sample_0.json"
    d_json = json.loads(fp.read_text())
    d_json["atom_plddt"] = "0.9"                                  # 字符串：修复前被当成「没有数组」、检查被跳过
    fp.write_text(json.dumps(d_json))
    ev_n = str(pathlib.Path(tmp, "evN.jsonl"))
    manifest(ev_n, [{"job_name": "jobN", "seed": 7500, "pae_required": True}])
    rc, j, err = run(s_a, ev_n, str(root_n), "--need", "ipsae")
    check(g, "atom_plddt 为字符串 → full_data 无效（点出类型错误），不通过",
          rc == 1 and len(j["bad_full_data"]) == 1 and "类型错误" in j["bad_full_data"][0]["why"], (rc, j, err))
    fp.write_text(json.dumps({"token_pair_pae": [[0.1, 0.2], [0.3]]}))   # 非方阵 + 无 atom_plddt
    ev_n2 = str(pathlib.Path(tmp, "evN2.jsonl"))
    manifest(ev_n2, [{"job_name": "jobN", "seed": 7500}])         # 清单 / 场景都不要求 PAE、不传 --need
    rc, j, err = run(s_a, ev_n2, str(root_n))
    check(g, "无 PAE 要求时随包的非方阵 full_data 也被点名（不默认通过）",
          rc == 1 and len(j["bad_full_data"]) == 1 and "方阵" in j["bad_full_data"][0]["why"], (rc, j, err))

    # A14 输入格式（v0.9.32 P2）：reused 必须是 JSON 布尔；体系必须已在场景声明
    ev_bad = str(pathlib.Path(tmp, "evBad.jsonl"))
    with open(ev_bad, "w") as fh:
        fh.write(json.dumps({"job_name": "jobB", "id": "jobB", "protocol": "s05", "engine_key": "primary",
                             "assembly": "binary", "seed": 2000, "reused": "false"}) + "\n")
    rc, j, err = run(s_a, ev_bad, str(root_b))
    check(g, "reused 为字符串 \"false\" → 退出码 2（修复前会被当成全部复用）", rc == 2 and "reused 必须是 JSON 布尔" in err, (rc, err))
    ev_asm = str(pathlib.Path(tmp, "evAsm.jsonl"))
    manifest(ev_asm, [{"job_name": "jobB", "seed": 2000, "assembly": "ternary"}])
    rc, j, err = run(s_a, ev_asm, str(root_b))
    check(g, "清单引用未声明体系 → 退出码 2，带清单行号（修复前链校验被静默跳过）",
          rc == 2 and "未在场景声明" in err and "evAsm.jsonl:1" in err, (rc, err))
    # 协议 / 引擎不存在或与协议不匹配（v0.9.33 P2）：同样退出 2，不抛未捕获异常
    ev_proto = str(pathlib.Path(tmp, "evProto.jsonl"))
    manifest(ev_proto, [{"job_name": "jobB", "seed": 2000, "protocol": "s99"}])
    rc, j, err = run(s_a, ev_proto, str(root_b))
    check(g, "清单引用未声明协议 → 退出码 2（修复前显式 assembly 下可通过）",
          rc == 2 and "协议 's99' 未在场景声明" in err, (rc, err))
    ev_eng = str(pathlib.Path(tmp, "evEng.jsonl"))
    with open(ev_eng, "w") as fh:
        fh.write(json.dumps({"job_name": "jobB", "id": "jobB", "protocol": "s05", "engine_key": "nope",
                             "assembly": "binary", "seed": 2000, "reused": False}) + "\n")
    rc, j, err = run(s_a, ev_eng, str(root_b))
    check(g, "清单引用未声明引擎 → 退出码 2（修复前触发未捕获异常）",
          rc == 2 and "引擎 'nope' 未在场景声明" in err, (rc, err))

    # A15 档位随归档（v0.9.32）：.ship/need.txt 自动采用；与 --need 冲突即报错
    root_p = pathlib.Path(tmp, "rootP")
    result(root_p, "jobP", 7600, cif=True, pae="good")
    ev_p = str(pathlib.Path(tmp, "evP.jsonl"))
    manifest(ev_p, [{"job_name": "jobP", "seed": 7600, "pae_required": True}])
    ship = pathlib.Path(root_p, ".ship"); ship.mkdir(exist_ok=True)
    (ship / "need.txt").write_text("ipsae\n")
    rc, j, err = run(s_a, ev_p, str(root_p))
    check(g, "归档 .ship/need.txt=ipsae 自动采用（无需重复传参）",
          rc == 0 and j["packed_need"] == "ipsae" and j["need"] == "ipsae", (rc, j, err))
    rc, j, err = run(s_a, ev_p, str(root_p), "--need", "summary")
    check(g, "--need 与归档档位不一致 → 退出码 2", rc == 2 and "不一致" in err, (rc, err))
    (ship / "need.txt").write_text("bogus\n")
    rc, j, err = run(s_a, ev_p, str(root_p))
    check(g, ".ship/need.txt 内容非法 → 退出码 2", rc == 2 and "内容非法" in err, (rc, err))
    (ship / "need.txt").unlink()

    # A16 回执准确性（v0.9.32 P2）：全部复用 / 无新结果时显示「零条可验」，不虚报执行过
    r = subprocess.run([sys.executable, ACCEPT, "--scenario", s_a, "--requests", ev_allreused, "--root", str(root_d2),
                        "--set", f"SELFTEST_TMP={tmp}"], capture_output=True, text=True)
    check(g, "全部复用的回执显示「零条可验」且不列已执行的逐项检查",
          r.returncode == 0 and "零条可验" in r.stdout and "结构可解析" not in r.stdout, r.stdout[-300:])

    # A17 归档档位与旧开关的冲突（v0.9.33 P1）：档位来自归档时同样要参与冲突检查
    #     修复前：归档 ipsae + --summary-only → 退出 0、5/5 通过（结构解析 0 次却显示 need=ipsae）
    root_q = pathlib.Path(tmp, "rootQ")
    for s in (1000, 1001, 1002, 1003, 1004):
        result(root_q, "jobQ", s, cif=True, pae="good")
    for s in (1000, 1001, 1002, 1003, 1004):          # 把结构写坏：只有真做结构解析才会被发现
        cp = root_q / "primary_out" / "g0" / "jobQ" / f"seed_{s}" / "predictions" / "jobQ_sample_0.cif"
        cp.write_text("not a cif\n")
    ev_q = str(pathlib.Path(tmp, "evQ.jsonl"))
    manifest(ev_q, [{"job_name": "jobQ", "seed": s, "pae_required": True} for s in (1000, 1001, 1002, 1003, 1004)])
    ship_q = pathlib.Path(root_q, ".ship"); ship_q.mkdir(exist_ok=True)
    for level, args, want_rc in (("ipsae", [], 1), ("ipsae", ["--summary-only"], 2),
                                 ("ipsae", ["--need", "ipsae", "--summary-only"], 2),
                                 ("struct", [], 1), ("struct", ["--need", "struct", "--summary-only"], 2),
                                 ("summary", ["--require-pae"], 2)):
        (ship_q / "need.txt").write_text(level + "\n")
        rc, j, err = run(s_a, ev_q, str(root_q), *args)
        check(g, f"归档档位 {level} + {' '.join(args) or '不传档位参数'} → 退出码 {want_rc}",
              rc == want_rc, (rc, (j or {}).get("n_ok") if j else None, err[:120]))
    # A18 计数在执行处（v0.9.33 P2）：缺结果的行不计入结构 / PAE 的执行与通过；维度与原子数组各自判断
    root_r = pathlib.Path(tmp, "rootR")
    result(root_r, "jobR", 7700, cif=True, pae="good")          # 只有 1 个 seed 有结果
    ev_r = str(pathlib.Path(tmp, "evR.jsonl"))
    manifest(ev_r, [{"job_name": "jobR", "seed": 7700, "pae_required": True},
                    {"job_name": "jobR", "seed": 7701, "pae_required": True}])   # 7701 完全缺失
    rc, j, err = run(s_a, ev_r, str(root_r))
    by_name = {c["name"]: c for c in j["checks"]}
    st_ok = next(c for n, c in by_name.items() if n.startswith("结构存在"))
    pae_req = next(c for n, c in by_name.items() if n.startswith("必需 PAE"))
    check(g, "缺结果的行不计入执行 / 通过（结构存在 1/1/1/1，PAE 必需 2/1/1/1）",
          rc == 1 and st_ok["executed"] == 1 and st_ok["passed"] == 1 and st_ok["not_executed"] == 1
          and pae_req["executed"] == 1 and pae_req["passed"] == 1 and pae_req["not_executed"] == 1, (rc, j["checks"]))
    fp = root_r / "primary_out" / "g0" / "jobR" / "seed_7700" / "predictions" / "jobR_full_data_sample_0.json"
    dj = json.loads(fp.read_text())
    dj["token_pair_pae"] = [[0.1, 0.2], [0.3, 0.4]]             # 2×2：维度错
    dj["atom_plddt"] = dj["atom_plddt"][:-2]                    # 原子数组也截短
    fp.write_text(json.dumps(dj))
    rc, j, err = run(s_a, ev_r, str(root_r))
    check(g, "维度与原子数组同时错 → 两类都报（修复前 elif 只报维度、原子长度显示通过）",
          rc == 1 and len(j["pae_dim_mismatch"]) == 1 and len(j["pae_atoms_mismatch"]) == 1, (rc, j, err))

    # A19 原子数组含 ±inf（v0.9.33 P2）：1e999 读成 inf，必须判无效（修复前只查 NaN）
    root_s2 = pathlib.Path(tmp, "rootS2")
    result(root_s2, "jobS2", 7800, cif=True, pae="good")
    fp = root_s2 / "primary_out" / "g0" / "jobS2" / "seed_7800" / "predictions" / "jobS2_full_data_sample_0.json"
    txt = fp.read_text().replace('"atom_plddt": [', '"atom_plddt": [1e999, ', 1)
    fp.write_text(txt)
    ev_s2 = str(pathlib.Path(tmp, "evS2.jsonl"))
    manifest(ev_s2, [{"job_name": "jobS2", "seed": 7800, "pae_required": True}])
    rc, j, err = run(s_a, ev_s2, str(root_s2), "--need", "ipsae")
    check(g, "atom_plddt 含 1e999（正无穷）→ full_data 无效，不通过",
          rc == 1 and len(j["bad_full_data"]) == 1 and "非有限数值" in j["bad_full_data"][0]["why"], (rc, j, err))

    # A20 体系声明冲突（v0.9.34 P1-2）：协议声明固定体系时清单只能省略（继承）或填同一个；
    #      同一键多行体系不同 → 统一拒绝，结果与行顺序无关（修复前取最后一行的体系，先三元后二元 5/5 通过）
    d_t = _synthetic_scenario_dict()
    d_t["id"] = "rc-accept-ternary"
    d_t["assemblies"]["ternary"] = {"chains": [{"id": "A", "role": "binder", "source": "design"},
                                               {"id": "B", "role": "target", "source": "target"},
                                               {"id": "C", "role": "target", "source": "target"}]}
    d_t["protocols"]["s05"]["assembly"] = "ternary"
    s_t = _write_scene(tmp, d_t, name="rc-accept-ternary")
    root_t = pathlib.Path(tmp, "rootT")
    result(root_t, "jobT", 7900, cif=True, pae="good")      # 结构只有 A/B（三元需要 A/B/C）

    def rows_t(path: str, specs: List[Dict[str, Any]]) -> str:
        with open(path, "w") as fh:
            for r in specs:
                fh.write(json.dumps({"id": "jobT", "job_name": "jobT", "protocol": "s05", "engine_key": "primary",
                                     "seed": 7900, "reused": False, "fingerprint": "aaaa",
                                     "pae_required": True, **r}) + "\n")
        return path

    ev_t1 = rows_t(str(pathlib.Path(tmp, "evT1.jsonl")), [{"assembly": "ternary"}])
    rc, j, err = run(s_t, ev_t1, str(root_t))
    check(g, "协议三元 + 清单三元 → 0/1，正确报缺必需链 C（保留）",
          rc == 1 and len(j["bad_structure"]) == 1 and "缺必需链 ['C']" in j["bad_structure"][0]["why"], (rc, j, err))
    ev_t2 = rows_t(str(pathlib.Path(tmp, "evT2.jsonl")), [{"assembly": "binary"}])
    rc, j, err = run(s_t, ev_t2, str(root_t))
    check(g, "协议三元 + 清单错填已声明的二元 → 退出码 2，指出协议与清单体系不符（修复前 1/1 通过）",
          rc == 2 and "与协议 's05' 声明的体系 'ternary' 不符" in err and "evT2.jsonl:1" in err, (rc, err))
    ev_t3 = rows_t(str(pathlib.Path(tmp, "evT3.jsonl")), [{"assembly": "ternary"}, {"assembly": "binary"}])
    ev_t4 = rows_t(str(pathlib.Path(tmp, "evT4.jsonl")), [{"assembly": "binary"}, {"assembly": "ternary"}])
    rc3, _, err3 = run(s_t, ev_t3, str(root_t))
    rc4, _, err4 = run(s_t, ev_t4, str(root_t))
    # 协议已声明固定体系时，逐行核对先拦下与协议不符的那一行（两种顺序都退出码 2 并点名冲突行）
    check(g, "同键多行体系冲突（协议已声明体系）：两种行顺序都退出码 2 并点名冲突行",
          rc3 == 2 and rc4 == 2 and "evT3.jsonl:2" in err3 and "evT4.jsonl:1" in err4,
          (rc3, rc4, err3[-160:], err4[-160:]))
    # 协议未声明固定体系时，同键多行体系不同由核心清单归并拦下（三个入口共用同一口径）
    d_f = _synthetic_scenario_dict()
    d_f["id"] = "rc-accept-free"
    d_f["assemblies"]["ternary"] = d_t["assemblies"]["ternary"]
    s_f = _write_scene(tmp, d_f, name="rc-accept-free")
    for i, specs in enumerate(([{"assembly": "ternary"}, {"assembly": "binary"}],
                               [{"assembly": "binary"}, {"assembly": "ternary"}])):
        ev_f = rows_t(str(pathlib.Path(tmp, f"evF{i}.jsonl")), specs)
        rc, j, err = run(s_f, ev_f, str(root_t))
        check(g, f"同键多行体系冲突（协议未声明固定体系，顺序 {i}）→ 退出码 2 并列出冲突行",
              rc == 2 and "多个体系" in err and f"evF{i}.jsonl:1" in err and f"evF{i}.jsonl:2" in err,
              (rc, err[-200:]))
    ev_t5 = rows_t(str(pathlib.Path(tmp, "evT5.jsonl")), [{}])       # 省略体系 → 继承协议的三元
    rc, j, err = run(s_t, ev_t5, str(root_t))
    check(g, "清单省略体系 → 继承协议配置（三元），仍报缺链（不是 1/1 通过）",
          rc == 1 and len(j["bad_structure"]) == 1 and "缺必需链 ['C']" in j["bad_structure"][0]["why"], (rc, j, err))
    # 多份清单的传入顺序不影响结论
    r1 = subprocess.run([sys.executable, ACCEPT, "--scenario", s_t, "--requests", ev_t1, "--requests", ev_t2,
                         "--root", str(root_t), "--set", f"SELFTEST_TMP={tmp}", "--json"],
                        capture_output=True, text=True)
    r2 = subprocess.run([sys.executable, ACCEPT, "--scenario", s_t, "--requests", ev_t2, "--requests", ev_t1,
                         "--root", str(root_t), "--set", f"SELFTEST_TMP={tmp}", "--json"],
                        capture_output=True, text=True)
    check(g, "多份清单传入顺序互换 → 同样退出码 2（与顺序无关）",
          r1.returncode == 2 and r2.returncode == 2 and "清单行无法验收" in r1.stderr
          and "清单行无法验收" in r2.stderr, (r1.returncode, r2.returncode, r1.stderr[-160:]))

    # A21 回执计数口径统一（v0.9.34 P3）：每项 applicable = executed + not_executed；JSON 各项字段一致
    root_u = pathlib.Path(tmp, "rootU")
    result(root_u, "jobU", 8000, cif=True, pae="good")
    ev_u = str(pathlib.Path(tmp, "evU.jsonl"))
    manifest(ev_u, [{"job_name": "jobU", "seed": 8000, "pae_required": True},
                    {"job_name": "jobU", "seed": 8001, "pae_required": True}])   # 8001 整份缺失
    rc, j, err = run(s_a, ev_u, str(root_u))
    by_u = {c["name"]: c for c in j["checks"]}
    st_parse = next(c for n, c in by_u.items() if n.startswith("结构可解析"))
    check(g, "缺整份结果：结构解析项 适用 2 / 执行 1 / 未执行 1（修复前未执行显示 0）",
          rc == 1 and st_parse["applicable"] == 2 and st_parse["executed"] == 1 and st_parse["not_executed"] == 1,
          (rc, j["checks"]))
    cp = root_u / "primary_out" / "g0" / "jobU" / "seed_8000" / "predictions" / "jobU_sample_0.cif"
    cp.write_text("not a cif\n")                                  # 结构不可用 → PAE 尺寸检查走不到
    rc, j, err = run(s_a, ev_u, str(root_u))
    by_u = {c["name"]: c for c in j["checks"]}
    dim_c = next(c for n, c in by_u.items() if n.startswith("PAE 维度"))
    check(g, "坏 CIF：PAE 维度项 适用 1 / 执行 0 / 未执行 1（修复前适用显示 0）",
          rc == 1 and dim_c["applicable"] == 1 and dim_c["executed"] == 0 and dim_c["not_executed"] == 1,
          (rc, j["checks"]))
    keys_ok = all(set(c) == {"name", "applicable", "executed", "passed", "not_executed", "skipped", "skip_reason"}
                  and c["applicable"] == c["executed"] + c["not_executed"] for c in j["checks"])
    check(g, "回执各项字段一致且 适用 = 执行 + 未执行", keys_ok, j["checks"])

    # A22 身份歧义（v0.9.35 P1-2 / P2）：同一键不得混用「本轮新提交」与「历史复用」两种身份；
    #      指纹一条有一条无同样拒绝——两种行顺序、多份清单传入顺序都拒绝（与核心 label / geometry 同一口径）
    root_v = pathlib.Path(tmp, "rootV")
    result(root_v, "jobV", 8100, cif=True, pae="good")
    ev_v1 = str(pathlib.Path(tmp, "evV1.jsonl"))
    ev_v2 = str(pathlib.Path(tmp, "evV2.jsonl"))
    manifest(ev_v1, [{"job_name": "jobV", "seed": 8100, "reused": False, "fingerprint": "aaaa"}])
    manifest(ev_v2, [{"job_name": "jobV", "seed": 8100, "reused": True, "fingerprint": "aaaa"}])
    for tag, files in (("新→复用", [ev_v1, ev_v2]), ("复用→新", [ev_v2, ev_v1])):
        r = subprocess.run([sys.executable, ACCEPT, "--scenario", s_a, "--root", str(root_v), "--json",
                            "--set", f"SELFTEST_TMP={tmp}", "--requests", files[0], "--requests", files[1]],
                           capture_output=True, text=True)
        check(g, f"同键新增 + 复用两种身份（{tag}）→ 退出码 2 并列出冲突行",
              r.returncode == 2 and "两种身份" in r.stderr and "evV1.jsonl:1" in r.stderr
              and "evV2.jsonl:1" in r.stderr, (r.returncode, r.stderr[-200:]))
    ev_v3 = str(pathlib.Path(tmp, "evV3.jsonl"))
    with open(ev_v3, "w") as fh:
        fh.write(json.dumps({"id": "jobV", "job_name": "jobV", "protocol": "s05", "engine_key": "primary",
                             "assembly": "binary", "seed": 8100, "reused": False, "fingerprint": "aaaa"}) + "\n")
        fh.write(json.dumps({"id": "jobV", "job_name": "jobV", "protocol": "s05", "engine_key": "primary",
                             "assembly": "binary", "seed": 8100, "reused": False}) + "\n")
    rc, j, err = run(s_a, ev_v3, str(root_v))
    check(g, "同键一条带指纹、一条不带 → 退出码 2（无法确认来源）",
          rc == 2 and "一条带输入指纹" in err, (rc, err))
    # 多条合法复用登记（指纹一致）仍可合并
    ev_v4 = str(pathlib.Path(tmp, "evV4.jsonl"))
    manifest(ev_v4, [{"job_name": "jobV", "seed": 8100, "reused": True, "fingerprint": "aaaa"},
                     {"job_name": "jobV", "seed": 8100, "reused": True, "fingerprint": "aaaa"}])
    rc, j, err = run(s_a, ev_v4, str(root_v))
    check(g, "同键多条合法复用登记（指纹一致）→ 不算冲突，全部复用口径照常",
          rc == 0 and j["all_reused"] is True and j["n_new"] == 0, (rc, j, err))

    # A23 验收端与核心共用清单校验与替代关系（v0.9.36 P1-1 / P2-§3）
    ev_w1 = str(pathlib.Path(tmp, "evW1.jsonl"))
    ev_w2 = str(pathlib.Path(tmp, "evW2.jsonl"))
    manifest(ev_w1, [{"job_name": "jobW", "seed": 8200, "reused": False, "fingerprint": "aaaa"}])
    with open(ev_w2, "w") as fh:
        fh.write(json.dumps({"id": "other", "job_name": "jobW", "protocol": "s05", "engine_key": "primary",
                             "assembly": "binary", "seed": 8200, "reused": False, "fingerprint": "aaaa"}) + "\n")
    root_w = pathlib.Path(tmp, "rootW")
    result(root_w, "jobW", 8200, cif=True, pae="good")
    rc, j, err = run(s_a, ev_w1, str(root_w))
    check(g, "单份清单（候选 ID 正常）→ 1/1 通过", rc == 0 and j["n_new"] == 1 and j["n_ok"] == 1, (rc, j, err))
    for tag, files in (("A→B", [ev_w1, ev_w2]), ("B→A", [ev_w2, ev_w1])):
        r = subprocess.run([sys.executable, ACCEPT, "--scenario", s_a, "--root", str(root_w), "--json",
                            "--set", f"SELFTEST_TMP={tmp}", "--requests", files[0], "--requests", files[1]],
                           capture_output=True, text=True)
        check(g, f"同键不同候选 ID（{tag}）→ 退出码 2 并点名冲突 ID 与行号",
              r.returncode == 2 and "多个候选 ID" in r.stderr and "evW1.jsonl:1" in r.stderr
              and "evW2.jsonl:1" in r.stderr, (r.returncode, r.stderr[-200:]))
    # 被替代的旧作业不计入预期：补跑返回前 0/1、返回后 1/1（验收目录只放新返回的结果）
    d_c = _synthetic_scenario_dict()
    d_c["id"] = "rc-accept-sup"
    s_c = _write_scene(tmp, d_c, name="rc-accept-sup")
    scn_c = Scenario.load(s_c, overrides={"SELFTEST_TMP": tmp})
    cand_c = os.path.join(tmp, "cand_c.csv")
    open(cand_c, "w").write("id,sequence\nsup,M" + "A" * 109 + "\n")
    plan_c = SCH.plan(scn_c, cand_c, os.path.join(tmp, "plan_c"), protocol="s05")
    rows_c = [json.loads(l) for l in open(plan_c["requests"]) if l.strip()]
    root_c = pathlib.Path(tmp, "rootC")
    for r in rows_c:
        result(root_c, r["job_name"], r["seed"], cif=True, pae="good")
    cache_c = identity.register(scn_c, os.path.join(tmp, "cache_c"), engine_key="primary", protocol="s05",
                                results_glob=os.path.join(root_c, "**", "*summary_confidence_sample_0.json"),
                                requests=[plan_c["requests"]])["cache"]
    victim = rows_c[0]
    os.remove(pdir(root_c, victim["job_name"], victim["seed"]) / f"{victim['job_name']}_full_data_sample_0.json")
    plan_c2 = SCH.plan(scn_c, cand_c, os.path.join(tmp, "plan_c2"), protocol="s05", cache_paths=[cache_c])
    first_only = str(pathlib.Path(tmp, "evFirstOnly.jsonl"))
    with open(first_only, "w") as fh:
        for r in (json.loads(l) for l in open(plan_c["evaluation"]) if l.strip()):
            if r["job_name"] == victim["job_name"]:
                fh.write(json.dumps(r) + "\n")
    new_root = pathlib.Path(tmp, "rootCnew")
    new_root.mkdir(exist_ok=True)
    args_c = [sys.executable, ACCEPT, "--scenario", s_c, "--root", str(new_root), "--json",
              "--set", f"SELFTEST_TMP={tmp}", "--requests", first_only, "--requests", plan_c2["evaluation"]]
    r = subprocess.run(args_c, capture_output=True, text=True)
    j = json.loads(r.stdout) if r.stdout.strip().startswith("{") else None
    check(g, "被替代的旧作业行 + 最新完整清单（补跑返回前）→ 0/1，退出码 1（旧作业不计入预期）",
          r.returncode == 1 and j is not None and j["n_new"] == 1 and j["n_ok"] == 0 and len(j["missing"]) == 1,
          (r.returncode, j, r.stderr[-200:]))
    new_row = next(x for x in (json.loads(l) for l in open(plan_c2["evaluation"]) if l.strip())
                   if not x["reused"])
    result(new_root, new_row["job_name"], new_row["seed"], cif=True, pae="good")
    r = subprocess.run(args_c, capture_output=True, text=True)
    j = json.loads(r.stdout) if r.stdout.strip().startswith("{") else None
    check(g, "补跑返回后 → 1/1，退出码 0（验收与评估对同一组结果给出一致结论）",
          r.returncode == 0 and j is not None and j["n_new"] == 1 and j["n_ok"] == 1, (r.returncode, j, r.stderr[-200:]))


    # A24 身份未核实（v0.9.37 P2-§3）：seed 被改且缺 pae 哈希 → 保守隔离；补跑返回前两种扫描范围都 0/1
    d_t = _synthetic_scenario_dict()
    d_t["id"] = "rc-accept-trust"
    s_t = _write_scene(tmp, d_t, name="rc-accept-trust")
    scn_t = Scenario.load(s_t, overrides={"SELFTEST_TMP": tmp})
    cand_t = os.path.join(tmp, "cand_t.csv")
    open(cand_t, "w").write("id,sequence\ntrust,M" + "A" * 109 + "\n")
    plan_t = SCH.plan(scn_t, cand_t, os.path.join(tmp, "plan_t"), protocol="s05")
    rows_t = [json.loads(l) for l in open(plan_t["requests"]) if l.strip()]
    root_t = pathlib.Path(tmp, "rootT")
    for r in rows_t:
        result(root_t, r["job_name"], r["seed"], cif=True, pae="good")
    cache_t = identity.register(scn_t, os.path.join(tmp, "cache_t"), engine_key="primary", protocol="s05",
                                results_glob=os.path.join(root_t, "**", "*summary_confidence_sample_0.json"),
                                requests=[plan_t["requests"]])["cache"]
    rows_cache = [json.loads(l) for l in open(cache_t) if l.strip()]
    # A24 扩展（v0.9.38 P1）：结构损坏 / 类型异常的早退分支（显式 null / iptm 字符串 / engine_key 空数组）
    # 与删键一样不得按自报 seed 归属——修复前只有删键那条带补跑标识，null 那条旧文件可顶替
    for v_name, v_mut, v_pop in (("删哈希键", {}, ("pae_sha256",)),
                                 ("哈希 null", {"pae_sha256": None}, ()),
                                 ("iptm 存成字符串", {"iptm": "0.9"}, ("pae_sha256",)),
                                 ("engine_key 空数组", {"engine_key": []}, ())):
        rows_v = [dict(r) for r in rows_cache]
        rows_v[0]["seed"] = 1001 if rows_v[0]["seed"] != 1001 else 1002
        for k, v in v_mut.items():
            rows_v[0][k] = v
        for k in v_pop:
            rows_v[0].pop(k, None)
        bad_cache = os.path.join(tmp, f"cache_t_bad_{len(v_mut)}_{len(v_pop)}.jsonl")
        with open(bad_cache, "w") as fh:
            for r in rows_v:
                fh.write(json.dumps(r) + "\n")
        plan_t2 = SCH.plan(scn_t, cand_t, os.path.join(tmp, f"plan_t2_{len(v_mut)}_{len(v_pop)}"),
                           protocol="s05", cache_paths=[bad_cache])
        ev_t = plan_t2["evaluation"]
        new_t = next(r for r in (json.loads(l) for l in open(ev_t) if l.strip()) if not r["reused"])
        check(g, f"{v_name}：新提交带补跑标识并点名异常旧路径",
              bool(new_t.get("resubmit_tag")) and bool(new_t.get("superseded")), new_t)
        new_root = pathlib.Path(tmp, "rootTnew")
        new_root.mkdir(exist_ok=True)
        rc, j, err = run(s_t, ev_t, str(new_root))
        check(g, f"{v_name}：补跑返回前（空新目录）→ 0/1，退出码 1",
              rc == 1 and j is not None and j["n_new"] == 1 and j["n_ok"] == 0, (rc, j, err))
        rc, j, err = run(s_t, ev_t, str(root_t), "--allow-extra")
        check(g, f"{v_name}：补跑返回前（共同父目录含旧异常文件）→ 0/1，退出码 1（旧文件不得顶替）",
              rc == 1 and j is not None and j["n_new"] == 1 and j["n_ok"] == 0, (rc, j, err))
        result(new_root, new_t["job_name"], new_t["seed"], cif=True, pae="good")
        rc, j, err = run(s_t, ev_t, str(new_root))
        check(g, f"{v_name}：补齐后 → 1/1，退出码 0",
              rc == 0 and j is not None and j["n_new"] == 1 and j["n_ok"] == 1, (rc, j, err))
        shutil.rmtree(new_root)

    # A25 多份清单合并（v0.9.38 P2-§3）：旧提交 + 补跑 + 同名独立复跑三份调度器原生清单合并时，验收只要求
    # 本轮补跑的 1 份（修复前按四元组回选原始行，独立复跑让原键继续存在，被替代的旧提交重新进入待回传集合 → 1/2）
    rows_all = [json.loads(l) for l in open(cache_t) if l.strip()]
    four = os.path.join(tmp, "four.jsonl")
    with open(four, "w") as fh:
        for r in rows_all:
            if r["seed"] != rows_all[0]["seed"]:
                fh.write(json.dumps(r) + "\n")
    seed0 = rows_all[0]["seed"]
    plan_f = SCH.plan(scn_t, cand_t, os.path.join(tmp, "plan_f"), protocol="s05", cache_paths=[four])
    scope = pathlib.Path(tmp, "scopeT")            # 本用例独立的三份结果目录（共同父目录扫描范围只含它们）
    indep = scope / "independent"
    for r in (json.loads(l) for l in open(plan_f["requests"]) if l.strip()):
        result(indep, r["job_name"], r["seed"], cif=True, pae="good")
    c_other = identity.register(scn_t, os.path.join(tmp, "cache_other"), engine_key="primary", protocol="s05",
                                results_glob=os.path.join(indep, "**", "*summary_confidence_sample_0.json"),
                                requests=[plan_f["requests"]])["cache"]
    plan_r = SCH.plan(scn_t, cand_t, os.path.join(tmp, "plan_r"), protocol="s05", cache_paths=[four, c_other])
    prev = scope / "previous"
    for r in (json.loads(l) for l in open(plan_f["requests"]) if l.strip()):
        result(prev, r["job_name"], r["seed"], cif=True, pae="good")
    c_orig = identity.register(scn_t, os.path.join(tmp, "cache_orig"), engine_key="primary", protocol="s05",
                               results_glob=os.path.join(prev, "**", "*summary_confidence_sample_0.json"),
                               requests=[plan_f["requests"]])["cache"]
    job0 = json.loads(open(plan_f["requests"]).readline())["job_name"]
    (pdir(prev, job0, seed0) / f"{job0}_full_data_sample_0.json").unlink()   # 只删本测试在临时目录生成的配套文件
    plan_l = SCH.plan(scn_t, cand_t, os.path.join(tmp, "plan_l"), protocol="s05", cache_paths=[four, c_orig])
    ev_l = plan_l["evaluation"]
    new_l = next(r for r in (json.loads(l) for l in open(ev_l) if l.strip()) if not r["reused"])
    latest_root = scope / "latest"
    result(latest_root, new_l["job_name"], new_l["seed"], cif=True, pae="good")

    def run_multi(scn: str, evs, root: str, *extra: str):
        args = [item for ev in evs for item in ("--requests", ev)]
        r = subprocess.run([sys.executable, ACCEPT, "--scenario", scn, *args, "--root", root,
                            "--set", f"SELFTEST_TMP={tmp}", "--json", *extra], capture_output=True, text=True)
        return r.returncode, (json.loads(r.stdout) if r.stdout.strip().startswith("{") else None), r.stderr[-300:]

    for tag, evs in (("仅补跑", [ev_l]), ("首次提交+补跑", [plan_f["evaluation"], ev_l]),
                     ("补跑+独立复跑", [ev_l, plan_r["evaluation"]]),
                     ("首次提交+补跑+独立复跑", [plan_f["evaluation"], ev_l, plan_r["evaluation"]]),
                     ("独立复跑+补跑+首次提交", [plan_r["evaluation"], ev_l, plan_f["evaluation"]])):
        rc, j, err = run_multi(s_t, evs, str(latest_root))
        check(g, f"清单合并「{tag}」→ 只要求回传本轮补跑 1 份：1/1，退出码 0",
              rc == 0 and j is not None and j["n_new"] == 1 and j["n_ok"] == 1, (rc, j, err))
        rc, j, err = run_multi(s_t, evs, str(scope), "--allow-extra")
        check(g, f"清单合并「{tag}」扫共同父目录 → 仍 1/1，退出码 0（旧作业不再多算）",
              rc == 0 and j is not None and j["n_new"] == 1 and j["n_ok"] == 1, (rc, j, err))

# ===================================================================== B. pack / recv
def group_archive(tmp: str) -> None:
    g = "B"

    def put(d: pathlib.Path, job: str, n: int = 0, cif: bool = True, pae: bool = True) -> None:
        (d / f"{job}_summary_confidence_sample_{n}.json").write_text(json.dumps({"iptm": 0.9}))
        if cif:
            (d / f"{job}_sample_{n}.cif").write_text("data_x\n")
        if pae:
            (d / f"{job}_full_data_sample_{n}.json").write_text(json.dumps(GOOD_PAE))

    # B1 完整树：--check 通过；逐作业 summary 计数命令可用
    out1 = pathlib.Path(tmp, "out1")
    for job, seeds in (("jobA", (1000, 1001)), ("jobB", (2000,))):
        for s in seeds:
            put(pdir(out1, job, s), job)
    put(pdir(out1, "jobB", 2000), "jobB", n=1)                            # 同目录第二个样本：同样要配齐
    pdir(out1, "jobA", 1000).joinpath("debug.npy").write_text("x" * 5000)  # 巨型中间文件：不进包
    pathlib.Path(out1, "ERR").mkdir()
    pathlib.Path(out1, "ERR", "jobX.txt").write_text("boom")
    pathlib.Path(out1, ".ship").mkdir(exist_ok=True)
    pathlib.Path(out1, ".ship", "filelist.txt").write_text("stale\n")      # 上一次打包残留
    n_files = 4 * 3                                                       # 4 份 summary × (summary + cif + full_data)
    rc, err, so = pack(str(out1), "ipsae", "--check")
    check(g, "--check ipsae → 0 且报配对齐全（不写 .ship）",
          rc == 0 and "配对齐全" in so and open(os.path.join(out1, ".ship", "filelist.txt")).read() == "stale\n", (rc, err, so))
    cnt = subprocess.run(f"find {out1} -name '*summary_confidence_sample_*.json' -printf '%h\\n' "
                         f"| awk -F/ '{{print $(NF-2)}}' | sort | uniq -c", shell=True, capture_output=True, text=True).stdout
    check(g, "逐作业 summary 实数命令：jobA 2 / jobB 2（含第二样本）", "2 jobA" in cnt and "2 jobB" in cnt, cnt)

    # B2 缺配对 full_data：ipsae 档拒绝，struct 档不受影响，--allow-partial 才打部分包
    os.remove(pdir(out1, "jobA", 1001) / "jobA_full_data_sample_0.json")
    rc, err, _ = pack(str(out1), "ipsae", "--check")
    check(g, "缺 full_data：--check ipsae → 4，点名缺 jobA_full_data_sample_0.json",
          rc == 4 and "jobA_full_data_sample_0.json" in err and "seed_1001" in err, (rc, err))
    rc, err, _ = pack(str(out1), "struct", "--check")
    check(g, "缺 full_data：--check struct → 0（不要求 full_data）", rc == 0, (rc, err))
    part_b = os.path.join(tmp, "b.tar.zst.part")
    rc, err, out_b = pack(str(out1), "ipsae", out=part_b)
    check(g, "缺 full_data：打包 ipsae → 4 且不产出归档字节", rc == 4 and os.path.getsize(out_b) == 0, (rc, err))
    out_b2 = os.path.join(tmp, "b2.tar.zst.part")
    rc, err, out_b2 = pack(str(out1), "ipsae", "--allow-partial", out=out_b2)
    check(g, "--allow-partial → 0，包内不含该 full_data",
          rc == 0 and not any("seed_1001" in m and "full_data" in m for m in members(out_b2)), (rc, err))
    put(pdir(out1, "jobA", 1001), "jobA")                                 # 补回

    # B3 样本编号错位（计数相等也过不了配对核对）
    d3 = pdir(pathlib.Path(tmp, "out3"), "jobC", 3000)
    (d3 / "jobC_summary_confidence_sample_0.json").write_text('{"iptm": 0.9}')
    (d3 / "jobC_sample_1.cif").write_text("data_x\n")
    rc, err, _ = pack(str(d3.parents[3]), "struct", "--check")
    check(g, "样本编号错位：--check struct → 4，点名缺 jobC_sample_0.cif",
          rc == 4 and "缺 jobC_sample_0.cif" in err, (rc, err))
    # B3b 别作业的同编号 CIF 顶替（v0.9.31）：目录里只有 jobOTHER_sample_0.cif → 配对核对不当成自家的
    os.rename(d3 / "jobC_sample_1.cif", d3 / "jobOTHER_sample_0.cif")
    rc, err, _ = pack(str(d3.parents[3]), "struct", "--check")
    check(g, "别作业同编号 CIF：--check struct → 4（不拿别家文件顶替）", rc == 4 and "缺 jobC_sample_0.cif" in err, (rc, err))

    # B4 正常打包 + 收包
    good = os.path.join(tmp, "good.tar.zst.part")
    rc, err, _ = pack(str(out1), "ipsae", out=good)
    ms = members(good)
    check(g, "打包 ipsae → 0", rc == 0, (rc, err))
    check(g, "成员全部是输出根内的相对路径（无宿主机层级）",
          all(m.startswith("./") for m in ms) and not any(tmp in m for m in ms), ms[:3])
    check(g, "成员 = 结果文件 + .ship 两份清单；不含 debug.npy / ERR / 旧清单",
          len(ms) == n_files + 3 and "./.ship/filelist.txt" in ms and "./.ship/filelist.sha256" in ms
          and "./.ship/need.txt" in ms
          and not any("debug.npy" in m or "ERR" in m for m in ms), (len(ms), ms))
    dest = str(pathlib.Path(tmp, "unpack_good"))
    rc, msg = recv(good, dest)
    final = good[:-5]
    check(g, "recv → 0，.part 转正、.part 消失、归档 .sha256 用正式名",
          rc == 0 and os.path.exists(final) and not os.path.exists(good)
          and os.path.basename(final) in open(final + ".sha256").read(), (rc, msg))
    n_disk = sum(len(fs) for _, _, fs in os.walk(dest))
    check(g, "解包文件数 = 清单 + 3（含 .ship/need.txt）", n_disk == n_files + 3, n_disk)
    sha_lines = [l for l in open(os.path.join(dest, ".ship", "filelist.sha256")).read().split("\n") if l.strip()]
    check(g, "逐项哈希清单覆盖全部结果文件且路径相对解包根",
          len(sha_lines) == n_files and all(l.split("  ")[1].startswith("./") for l in sha_lines), (len(sha_lines), sha_lines[:2]))
    rc, msg = recv(good, str(pathlib.Path(tmp, "unpack_again")))
    check(g, "同一 .part 再收 → 2（包不存在）", rc == 2, (rc, msg))

    # B5 截断包
    raw = open(final, "rb").read()
    cut = os.path.join(tmp, "cut.tar.zst.part")
    open(cut, "wb").write(raw[: len(raw) // 2])
    dest_e = str(pathlib.Path(tmp, "unpack_cut"))
    rc, msg = recv(cut, dest_e)
    check(g, "截断 → 3，.part 保留，解包根未建", rc == 3 and os.path.exists(cut) and not os.path.exists(dest_e), (rc, msg))

    # B6 篡改：包完整（zstd -t 过）但内容与打包时哈希不符
    good2 = os.path.join(tmp, "good2.tar.zst.part")
    shutil.copyfile(final, good2)
    dest_t = str(pathlib.Path(tmp, "unpack_tamper_src"))
    subprocess.run(["bash", RECV, good2, dest_t], capture_output=True)
    next(pathlib.Path(dest_t).rglob("jobA_summary_confidence_sample_0.json")).write_text('{"iptm": 0.1}')
    tamper = os.path.join(tmp, "tamper.tar.zst.part")
    repack(dest_t, tamper)
    rc, msg = recv(tamper, str(pathlib.Path(tmp, "unpack_tamper")))
    check(g, "篡改 → 5（FAILED），.part 保留不转正", rc == 5 and "FAILED" in msg and os.path.exists(tamper), (rc, msg))

    # B7 缺成员：归档少一个文件但哈希清单里有它
    dest_m = str(pathlib.Path(tmp, "unpack_missing_src"))
    good3 = os.path.join(tmp, "good3.tar.zst.part")
    shutil.copyfile(final, good3)
    subprocess.run(["bash", RECV, good3, dest_m], capture_output=True)
    victim = next(pathlib.Path(dest_m).rglob("jobB_full_data_sample_1.json"))
    lines = [l for l in open(os.path.join(dest_m, ".ship", "filelist.txt")).read().split("\n") if victim.name not in l]
    open(os.path.join(dest_m, ".ship", "filelist.txt"), "w").write("\n".join(lines) + "\n")
    missing = os.path.join(tmp, "missing.tar.zst.part")
    repack(dest_m, missing)
    rc, msg = recv(missing, str(pathlib.Path(tmp, "unpack_missing")))
    check(g, "缺成员 → 5，.part 保留", rc == 5 and os.path.exists(missing), (rc, msg))

    # B8 精简包：summary 档只收 summary
    put(pdir(pathlib.Path(tmp, "out8"), "jobH", 8000), "jobH", cif=False, pae=False)
    slim = os.path.join(tmp, "slim.tar.zst.part")
    rc, err, slim = pack(str(pathlib.Path(tmp, "out8")), "summary", out=slim)
    ms = members(slim)
    check(g, "summary 档 → 0，包内只有 summary + .ship 三份清单",
          rc == 0 and len(ms) == 4 and any(m.endswith("jobH_summary_confidence_sample_0.json") for m in ms)
          and "./.ship/need.txt" in ms, (rc, err, ms))

    # B9 用法 / 空根 / 无 summary
    rc, err, _ = pack(str(out1), "bogus", "--check")
    check(g, "未知档位 → 2", rc == 2, (rc, err))
    rc, err, _ = pack(str(out1), "ipsae", "--nope")
    check(g, "未知选项 → 2", rc == 2, (rc, err))
    empty = pathlib.Path(tmp, "empty")
    empty.mkdir()
    rc, err, _ = pack(str(empty), "ipsae", "--check")
    check(g, "空根 --check → 3", rc == 3, (rc, err))
    rc, err, _ = pack(str(empty), "ipsae")
    check(g, "空根打包 → 3", rc == 3, (rc, err))
    d9 = pdir(pathlib.Path(tmp, "only_cif"), "jobI", 9000)
    (d9 / "jobI_sample_0.cif").write_text("x")
    rc, err, _ = pack(str(d9.parents[3]), "ipsae", "--check")
    check(g, "只有 cif 没有 summary → 3", rc == 3, (rc, err))

    # B10 pipefail：文件在算完哈希后、打包前消失 → tar|zstd 管道非零（旧示例此处返回 0）
    victim_rel = "./primary_out/g0/jobA/seed_1000/predictions/jobA_full_data_sample_0.json"
    src = open(PACK).read()
    hooked = src.replace("tar -chf - --no-recursion", f"rm -f {victim_rel}\ntar -chf - --no-recursion")
    assert hooked != src
    hp = os.path.join(tmp, "pack_hooked.sh")
    open(hp, "w").write(hooked)
    rc, err, _ = pack(str(out1), "ipsae", out=os.path.join(tmp, "j.tar.zst"), script=hp)
    check(g, "打包途中缺文件 → 非零退出（pipefail 生效）", rc != 0, (rc, err))
    out_old = pathlib.Path(tmp, "out_old")
    d_old = pdir(out_old, "jobK", 1000)
    put(d_old, "jobK")
    old_list = os.path.join(tmp, "old_list.txt")
    open(old_list, "w").write(str(d_old / "jobK_sample_0.cif") + "\n" + str(d_old / "nope_sample_0.cif") + "\n")
    r_old = subprocess.run(f"tar -C {out_old} -cf - -T {old_list} | zstd -3 -T0 -q > {tmp}/old.tar.zst; echo $?",
                           shell=True, capture_output=True, text=True)
    check(g, "对照：旧示例管道退出码 = 0（吞掉缺失）", r_old.stdout.strip() == "0", r_old.stdout)

    # B11 收包三方核对：文件在清单里、但哈希清单缺它的记录 → sha256sum -c 查不出，覆盖核对拦下
    dest_cov = str(pathlib.Path(tmp, "unpack_cov_src"))
    good4 = os.path.join(tmp, "good4.tar.zst.part")
    shutil.copyfile(final, good4)
    subprocess.run(["bash", RECV, good4, dest_cov], capture_output=True)
    hpath = os.path.join(dest_cov, ".ship", "filelist.sha256")
    keep = [l for l in open(hpath).read().split("\n") if l.strip() and "jobB_full_data_sample_1.json" not in l]
    open(hpath, "w").write("\n".join(keep) + "\n")
    cov = os.path.join(tmp, "cov.tar.zst.part")
    repack(dest_cov, cov)
    rc, msg = recv(cov, str(pathlib.Path(tmp, "unpack_cov")))
    check(g, "清单有行、哈希清单缺行 → 5（覆盖不一致），.part 保留",
          rc == 5 and ("覆盖不一致" in msg or "只在清单" in msg) and os.path.exists(cov), (rc, msg))

    # B12 收包三方核对：解包出现清单外的文件（夹带）→ 拦下
    dest_x = str(pathlib.Path(tmp, "unpack_extra_src"))
    good5 = os.path.join(tmp, "good5.tar.zst.part")
    shutil.copyfile(final, good5)
    subprocess.run(["bash", RECV, good5, dest_x], capture_output=True)
    stray_rel = "./primary_out/g0/jobA/seed_1000/predictions/stray_injected.txt"
    pathlib.Path(dest_x, *stray_rel.strip("./").split("/")).write_text("smuggled")
    smuggle = os.path.join(tmp, "smuggle.tar.zst.part")
    subprocess.run(["bash", "-c",
                    f"cd {json.dumps(dest_x)} && tar -chf - --no-recursion -T .ship/filelist.txt "
                    f"./.ship/filelist.txt ./.ship/filelist.sha256 {json.dumps(stray_rel)} | zstd -3 -q > {json.dumps(smuggle)}"],
                   capture_output=True, check=True)
    rc, msg = recv(smuggle, str(pathlib.Path(tmp, "unpack_extra")))
    check(g, "解包出现清单外文件 → 5（夹带），.part 保留",
          rc == 5 and "清单外的文件" in msg and os.path.exists(smuggle), (rc, msg))

    # B13 软链（可解析）：打包端按实体入包（tar -h），收包端正常转正
    out_l = pathlib.Path(tmp, "out_link")
    for job, seed in (("jobL", 7000), ("jobL", 7001)):
        put(pdir(out_l, job, seed), job)
    dd0 = pdir(out_l, "jobL", 7000)
    (dd0 / "cif_store_7000.cif").write_text("data_real\n")          # 实体存在、不匹配清单模式
    (dd0 / "jobL_sample_0.cif").unlink()
    (dd0 / "jobL_sample_0.cif").symlink_to(dd0 / "cif_store_7000.cif")
    rc, err, _ = pack(str(out_l), "ipsae", "--check")
    check(g, "可解析软链：--check → 0 并说明按实体入包", rc == 0 and "软链按实体入包" in err, (rc, err))
    linkp = os.path.join(tmp, "link.tar.zst.part")
    rc, err, _ = pack(str(out_l), "ipsae", out=linkp)
    check(g, "可解析软链：打包 → 0（tar -h）", rc == 0, (rc, err))
    rc, msg = recv(linkp, str(pathlib.Path(tmp, "unpack_link")))
    check(g, "可解析软链：收包 → 0 转正（解出的是实体文件）",
          rc == 0 and not any(p.is_symlink() for p in pathlib.Path(tmp, "unpack_link").rglob("*") if ".ship" not in str(p)),
          (rc, msg))

    # B14 悬空软链：打包端明确报错（退出码 6），不再拖到收包端才暴露
    out_d = pathlib.Path(tmp, "out_dangling")
    for job, seed in (("jobM", 8000), ("jobM", 8001)):
        put(pdir(out_d, job, seed), job)
    dd1 = pdir(out_d, "jobM", 8000)
    (dd1 / "jobM_sample_0.cif").unlink()
    (dd1 / "jobM_sample_0.cif").symlink_to(dd1 / "gone_target.cif")   # 目标不存在
    rc, err, _ = pack(str(out_d), "ipsae", "--check")
    check(g, "悬空软链：--check → 6 并点名软链", rc == 6 and "悬空软链" in err and "jobM_sample_0.cif" in err, (rc, err))
    dang = os.path.join(tmp, "dang.tar.zst.part")
    rc, err, _ = pack(str(out_d), "ipsae", out=dang)
    check(g, "悬空软链：打包 → 6 且不产出归档字节", rc == 6 and os.path.getsize(dang) == 0, (rc, err))

    # B15 收包拒软链：外来归档（不带 -h）里混进软链成员 → 三方核对第③项拦下
    dest_s = pathlib.Path(tmp, "unpack_sym_src")
    good6 = os.path.join(tmp, "good6.tar.zst.part")
    shutil.copyfile(final, good6)
    subprocess.run(["bash", RECV, good6, str(dest_s)], capture_output=True)
    real_cif = dest_s / "primary_out" / "g0" / "jobA" / "seed_1000" / "predictions" / "jobA_sample_0.cif"
    sym_cif = dest_s / "primary_out" / "g0" / "jobB" / "seed_2000" / "predictions" / "jobB_sample_0.cif"
    sym_cif.unlink()
    sym_cif.symlink_to(real_cif)                                    # 软链目标也在包里（哈希核对能过）
    real_txt = real_cif.read_text()
    fl = dest_s / ".ship" / "filelist.txt"
    hs = dest_s / ".ship" / "filelist.sha256"
    # 哈希清单保持原样（软链读取内容与打包时一致）；filelist 不变；仅归档不带 -h → 软链保持软链
    repack(str(dest_s), os.path.join(tmp, "sym.tar.zst.part"))
    assert real_cif.read_text() == real_txt
    rc, msg = recv(os.path.join(tmp, "sym.tar.zst.part"), str(pathlib.Path(tmp, "unpack_sym")))
    check(g, "外来包含软链成员 → 5（解包存在软链），.part 保留",
          rc == 5 and "软链" in msg, (rc, msg))
    _ = (fl, hs)


# ===================================================================== C. 端到端
def group_e2e(tmp: str) -> None:
    g = "C"
    d = _synthetic_scenario_dict()
    d["id"] = "rc-e2e"
    d["engines"]["primary"]["pae_required_min_seeds"] = 5
    d["engines"]["primary"]["pae_run_flag"] = "--need_atom_confidence true"
    d["geometry"] = {"enabled": True, "contact_cutoff": 5.0, "ipsae": {"variant": "max"}}
    d["gates"] = {"s05": {"discard": 0.5, "review": 0.8, "source": "s00",
                          "ipsae": {"primary": {"binary": {"discard": 0.2, "review": 0.25, "variant": "max"}}}},
                  "s1": {"source": "s00"}}
    d["scheduling"] = {"protocols": {"s05": {"initial_seeds": 5}}}
    scene = _write_scene(tmp, d, name="rc-e2e")
    scn = Scenario.load(scene, overrides={"SELFTEST_TMP": tmp})
    cand = os.path.join(tmp, "cand.csv")
    open(cand, "w").write("id,sequence\nex,M" + "A" * 109 + "\n")

    def accept(req: str, root: str, *extra: str):
        r = subprocess.run([sys.executable, ACCEPT, "--scenario", scene, "--requests", req, "--root", root,
                            "--set", f"SELFTEST_TMP={tmp}", "--json", *extra], capture_output=True, text=True)
        return r.returncode, (json.loads(r.stdout) if r.stdout.strip().startswith("{") else None), r.stderr[-300:]

    # C1 schedule：PAE 政策开启 → 清单逐行标 pae_required
    plan = SCH.plan(scn, cand, os.path.join(tmp, "plan"), protocol="s05")
    rows = [json.loads(x) for x in open(plan["requests"]) if x.strip()]
    check(g, "schedule：提交 5 个作业，逐行 pae_required + pae_run_flag",
          len(rows) == 5 and plan["pae_required_jobs"] == 5 and all(r.get("pae_required") and r.get("pae_run_flag") for r in rows),
          (len(rows), plan.get("pae_required_jobs")))

    # C2 合成引擎输出（模拟远端输出根）
    remote = pathlib.Path(tmp, "remote_out")
    for r in rows:
        dd = remote / "primary_out" / "g0" / r["job_name"] / f"seed_{r['seed']}" / "predictions"
        dd.mkdir(parents=True)
        (dd / f"{r['job_name']}_summary_confidence_sample_0.json").write_text(json.dumps({"iptm": 0.9}))
        _write_mmcif(str(dd / f"{r['job_name']}_sample_0.cif"), CHAINS)
        _write_full_data(str(dd / f"{r['job_name']}_full_data_sample_0.json"), CHAINS, 0.3, 4.0)

    # C3 v0.9.26 旧示例：只收 cif + summary
    slim = pathlib.Path(tmp, "remote_slim")
    shutil.copytree(remote, slim)
    for f in slim.rglob("*_full_data_sample_0.json"):
        os.remove(f)
    # 文件清单用**相对路径**（与 pack_results.sh 一致）：绝对路径会让 tar 把整条绝对路径打进归档，解包后在根下
    # 嵌套出 tmp/…/remote_slim/ 一串目录；若其中含隐藏目录（如 TMPDIR=/run/user/x/.abc），Python glob 的 `**`
    # 不会进入隐藏目录 → 验收 / 登记全部扫不到（本机复现于 2026-12-30，与代码无关的环境敏感）
    old_list = os.path.join(tmp, "old_filelist.txt")
    subprocess.run(f"cd {slim} && find primary_out \\( -name '*_sample_*.cif' -o -name '*summary_confidence_sample_*.json' \\) > {old_list}",
                   shell=True, check=True)
    old = os.path.join(tmp, "old.tar.zst")
    subprocess.run(f"tar -C {slim} -cf - -T {old_list} | zstd -3 -T0 -q > {old}", shell=True, check=True,
                   capture_output=True)
    unpack_old = str(pathlib.Path(tmp, "unpack_old"))
    os.makedirs(unpack_old)
    subprocess.run(f"zstd -dc {old} | tar -xf - -C {unpack_old}", shell=True, check=True)
    rc, j, err = accept(plan["evaluation"], unpack_old)
    check(g, "旧包：cif 与 summary 各 5 份（计数相等）",
          len(list(pathlib.Path(unpack_old).rglob("*_sample_0.cif"))) == 5
          and len(list(pathlib.Path(unpack_old).rglob("*summary_confidence_sample_0.json"))) == 5)
    check(g, "旧包：accept_check → 1，5 份全报缺 PAE（依据含清单行与场景 ipSAE 线）",
          rc == 1 and len(j["no_pae"]) == 5 and all(r["job_name"] == x[0][2] for r, x in zip(rows, j["no_pae"]))
          and j["no_pae"][0][1] == ["清单行 pae_required", "场景 ipSAE 线 primary×binary"], (rc, j and j["no_pae"][:2], err))
    try:
        identity.register(scn, os.path.join(tmp, "cache_old"), engine_key="primary", protocol="s05",
                          results_glob=os.path.join(unpack_old, "**", "*summary_confidence_sample_0.json"),
                          requests=[plan["requests"]])
        check(g, "旧包：cache --requests 拒登（PAE 政策）", False, "未报错")
    except ValueError as e:
        check(g, "旧包：cache --requests 拒登（PAE 政策）", "PAE 政策" in str(e), str(e)[:200])
    rc, err, _ = pack(str(slim), "ipsae", "--check")
    check(g, "旧包的源目录用新脚本 --check ipsae → 4（回传前就拦下）", rc == 4, (rc, err))

    # C4 新流程：--check → 打包 → 收包 → 验收 → cache → label
    rc, err, so = pack(str(remote), "ipsae", "--check")
    check(g, "新流程 a：--check ipsae → 0", rc == 0 and "配对齐全" in so, (rc, err, so))
    part = os.path.join(tmp, "batch.tar.zst.part")
    rc, err, _ = pack(str(remote), "ipsae", out=part)
    check(g, "新流程 b：打包 → 0", rc == 0 and os.path.getsize(part) > 0, (rc, err))
    unpack = str(pathlib.Path(tmp, "unpack_new"))
    rc, msg = recv(part, unpack)
    check(g, "新流程 c：recv_check → 0，.part 转正", rc == 0 and os.path.exists(part[:-5]) and not os.path.exists(part), (rc, msg))
    rc, j, err = accept(plan["evaluation"], unpack)
    check(g, "新流程 d：accept_check → 0，逐项配对 5/5（结构解析 + PAE 维度通过、无冲突）",
          rc == 0 and j["n_new"] == 5 and j["n_ok"] == 5 and j["passed"]
          and j["bad_structure"] == [] and j["pae_dim_mismatch"] == [] and j["conflicts"] == [], (rc, j, err))
    reg = identity.register(scn, os.path.join(tmp, "cache_new"), engine_key="primary", protocol="s05",
                            results_glob=os.path.join(unpack, "**", "*summary_confidence_sample_0.json"),
                            requests=[plan["requests"]])
    check(g, "新流程 e：cache --requests 登记 5 份，PAE 核验通过",
          reg["registered"] == 5 and not reg["missing"] and "通过" in reg["pae_check"], reg)
    thr = {"scenario": scn.data["id"], "engine_key": "primary",
           "protocol": {"name": "s05", "seeds": list(scn.protocol_seeds("s05"))},
           "status": "ready", "accepted": True,
           "thresholds": {"s05_discard": {"value": 0.5}, "s05_review": {"value": 0.8},
                          "s1_pool_floor": {"value": 0.45}, "s1_axis2_highconf": {"value": 0.75}}}
    lab = labeling.label(scn, thr, [os.path.join(unpack, "**", "*summary_confidence_sample_0.json")],
                         requests=[plan["evaluation"]])
    row = lab[0] if lab else {}
    check(g, "新流程 f：label（传 evaluation.jsonl）→ 1 条候选，5 seeds，s05 PASS，ipSAE 读数在",
          len(lab) == 1 and row.get("n_seeds") == 5 and row.get("s05") == "PASS" and row.get("median_ipsae") is not None
          and abs(row["median_ipsae"] - 0.946) < 0.01, row)


# ===================================================================== D. docker stop 语义（可选）
def group_docker(tmp: str, image: str) -> None:
    g = "D"
    sig = os.path.join(tmp, "sig")
    os.makedirs(sig)
    open(os.path.join(sig, "engine.py"), "w").write(
        "import signal, sys, time\n"
        "def on_term(*_):\n"
        "    open('/sig/marker_' + sys.argv[1], 'w').write('PY_TERM')\n"
        "    sys.exit(0)\n"
        "signal.signal(signal.SIGTERM, on_term)\n"
        "time.sleep(120)\n")
    open(os.path.join(sig, "nohandler.py"), "w").write("import time\ntime.sleep(120)\n")
    run_tag = str(int(time.time()))
    wrap = "python3 /sig/engine.py {tag} > /sig/o_{tag}.log 2>&1; echo done >> /sig/o_{tag}.log"

    def case(cid: str, label: str, extra: List[str], entry: str, marker: bool, fast: bool) -> None:
        name = f"rc_m_{cid}"
        tag = f"{cid}_{run_tag}"
        r = subprocess.run(["docker", "run", "-d", "--rm", *extra, "--user", f"{os.getuid()}:{os.getgid()}",
                            "--name", name, "-v", f"{sig}:/sig",
                            "--entrypoint", "bash", image, "-c", entry.replace("{tag}", tag)],
                           capture_output=True, text=True)
        if r.returncode != 0:
            check(g, label, False, f"启动失败 {r.stderr[-200:]}")
            return
        time.sleep(2)
        t0 = time.time()
        s = subprocess.run(["docker", "stop", "-t", "10", name], capture_output=True, text=True)
        dt = time.time() - t0
        got = os.path.exists(os.path.join(sig, f"marker_{tag}"))
        check(g, f"{label}：{'写出' if marker else '未写出'}收尾标记、{'宽限内' if fast else '等满 10 s'}停止",
              s.returncode == 0 and got == marker and (dt < 3 if fast else dt >= 9.5), f"用时 {dt:.2f}s，标记{'写出' if got else '未写出'}")

    print(f"[{g}] docker stop -t 10 语义矩阵（镜像 {image}）")
    case("c8", "--init + exec（init 的直接子进程）", ["--init"], "exec python3 /sig/engine.py {tag}", True, True)
    case("c9", "无 init + exec（引擎是 PID 1，装了处理器）", [], "exec python3 /sig/engine.py {tag}", True, True)
    case("c10", "无 init，shell 包装留在中间（两条命令）", [], wrap, False, False)
    case("c11", "--init，shell 包装留在中间（两条命令）", ["--init"], wrap, False, True)
    case("c14", "无 init，单条命令带重定向（仍是 PID 1）", [],
         "python3 /sig/engine.py {tag} > /sig/o_{tag}.log 2>&1", False, False)
    case("c12", "无 init + exec，引擎不装处理器（PID 1 忽略默认信号）", [], "exec python3 /sig/nohandler.py", False, False)
    case("c13", "--init + exec，引擎不装处理器（默认动作终止）", ["--init"], "exec python3 /sig/nohandler.py", False, True)
    left = subprocess.run(["docker", "ps", "-a", "--filter", "name=rc_m_", "--format", "{{.Names}}"],
                          capture_output=True, text=True).stdout.split()
    check(g, "矩阵跑完无残留容器", not left, left)


def main() -> int:
    global VERBOSE
    ap = argparse.ArgumentParser(description="remote-compute 配套脚本的回归自检（合成数据）")
    ap.add_argument("--verbose", action="store_true", help="逐项打印")
    ap.add_argument("--docker", metavar="IMAGE", help="加跑 docker stop 语义矩阵（镜像须含 python3）")
    a = ap.parse_args()
    VERBOSE = a.verbose
    for tool in ("bash", "tar", "zstd", "sha256sum", "xargs"):
        if shutil.which(tool) is None:
            print(f"环境错误: 缺 {tool}", file=sys.stderr)
            return 2
    if a.docker and shutil.which("docker") is None:
        print("环境错误: 缺 docker", file=sys.stderr)
        return 2

    tmp = tempfile.mkdtemp(prefix="rc_selftest_")
    titles = {"A": "accept_check.py 逐项验收", "B": "pack_results.sh + recv_check.sh", "C": "端到端"}
    try:
        for title, fn in (("A", group_accept), ("B", group_archive), ("C", group_e2e)):
            print(f"[{title}] {titles[title]}")
            fn(tmp)
        if a.docker:
            group_docker(tmp, a.docker)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    n_ok = sum(t[0] for t in TALLY.values())
    n_all = sum(t[1] for t in TALLY.values())
    for g in sorted(TALLY):
        print(f"[{g}] {TALLY[g][0]}/{TALLY[g][1]} 通过")
    print("结果:", f"全部通过（{n_ok} 项）" if not FAILS else f"{len(FAILS)} 项失败（共 {n_all} 项）")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
