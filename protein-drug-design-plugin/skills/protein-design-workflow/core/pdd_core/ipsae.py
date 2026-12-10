"""ipsae — 接口置信度 ipSAE（Dunbrack Lab 官方 ipsae.py 的进程内封装，不重写公式）。

为什么直接用官方脚本: ipSAE 的 token 掩码（配体 / 修饰残基）、d0 的三档口径（d0res / d0chn / d0dom）、
asym（有方向）与 max（双向取大）行都有官方实现细节，手写复刻容易在边界上出现偏差。本模块只做三件事：
  1) 把引擎 full_data JSON 适配成官方 AF3 分支的输入（只做键名映射，不改数值：Mol-1 / OpenDDE 用
     token_pair_pae + atom_plddt，AF3 用 pae + atom_plddts——与各案例既有适配器同口径）；
  2) 在临时目录里**原样执行**官方脚本（vendor/ipsae.py，MIT 许可，文件头声明原样保留；输出文件落在
     临时目录，不污染引擎结果目录）；
  3) 解析官方主表，取 (binder, target) 链对的读数。
口径固定为官方推荐的 pae_cutoff = dist_cutoff = 10。

读数含义（官方主表）:
  asym 行  Chn1 → Chn2 方向：Chn1 每个界面残基（与 Chn2 的 PAE < 10）的 1/(1+(PAE/d0)²) 均值，再对 Chn1 取最大
  max 行   两个方向取大
ipSAE 一律 0–1、越高越好。**跨引擎绝对值不可比**（各引擎 PAE 标定不同），门值必须按引擎分别标定。
"""
from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
from contextlib import redirect_stdout
from typing import Any, Dict, Optional, Tuple

VENDOR = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "vendor", "ipsae.py"))
PAE_CUTOFF = 10.0
DIST_CUTOFF = 10.0
VARIANTS = ("max", "asym", "min")

_COLS = ("ipsae", "ipsae_d0chn", "ipsae_d0dom", "iptm_af", "iptm_d0chn", "pdockq", "pdockq2", "lis",
         "n0res", "n0chn", "n0dom", "d0res", "d0chn", "d0dom", "nres1", "nres2", "dist1", "dist2")
_INT_COLS = ("n0res", "n0chn", "n0dom", "nres1", "nres2", "dist1", "dist2")
_CODE: Optional[Any] = None


def _official_code():
    global _CODE
    if _CODE is None:
        with open(VENDOR, encoding="utf-8") as fh:
            _CODE = compile(fh.read(), VENDOR, "exec")
    return _CODE


def _run_official(pae_path: str, cif_path: str) -> None:
    """原样执行官方脚本。

    官方脚本在模块顶层读 sys.argv、把输出文件写到 CIF 同目录、改 numpy 打印选项且不关闭输出句柄；
    这里临时改 argv、在临时目录里跑，并把上述全局副作用收尾。脚本自己的错误分支是 print + sys.exit()。
    """
    import sys
    import numpy as np
    code = _official_code()
    ns: Dict[str, Any] = {"__name__": "__ipsae_official__", "__file__": VENDOR}
    opts = np.get_printoptions()
    argv = sys.argv
    buf = io.StringIO()
    sys.argv = [VENDOR, pae_path, cif_path, str(PAE_CUTOFF), str(DIST_CUTOFF)]
    try:
        with redirect_stdout(buf):
            exec(code, ns)  # noqa: S102 —— 第三方官方脚本，原样执行（不改动其内容）
    except SystemExit as e:
        raise ValueError(f"官方 ipsae.py 提前退出（code={e.code}）：{buf.getvalue().strip()[-160:]}") from None
    finally:
        sys.argv = argv
        np.set_printoptions(**opts)
        for key in ("OUT", "OUT2", "PML"):
            fh = ns.get(key)
            if fh is not None and not fh.closed:
                fh.close()


def _parse(path: str) -> Dict[Tuple[str, str, str], Dict[str, Any]]:
    """官方主表 → {(Chn1, Chn2, asym|max): 读数}。主表每行 23 列，第 5 列是行类型。"""
    out: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            t = line.split()
            if len(t) != 6 + len(_COLS) or t[4] not in ("asym", "max"):
                continue
            row: Dict[str, Any] = {}
            for k, v in zip(_COLS, t[5:5 + len(_COLS)]):
                try:
                    row[k] = int(v) if k in _INT_COLS else float(v)
                except ValueError:
                    row[k] = None
            out[(t[0], t[1], t[4])] = row
    return out


def compute(full_data: str, structure: str, binder: str, target: str) -> Dict[str, Any]:
    """一份 (full_data PAE JSON, 结构文件) → (binder, target) 链对的 ipSAE 读数。

    缺 PAE / 链对不在主表 / 官方脚本报错 → 抛 ValueError（调用方记为缺读数，不编数）。
    返回: ipsae_asym（binder→target）、ipsae_reverse（target→binder）、ipsae_max（双向取大）、ipsae_min（双向取小）、
          ipsae_d0chn_max、ipsae_n0res（取到 max 值的残基对应的界面配对残基数）、ipsae_nres_binder。
    """
    with open(full_data, encoding="utf-8") as fh:
        d = json.load(fh)
    pae = d.get("pae") if d.get("pae") is not None else d.get("token_pair_pae")
    plddt = d.get("atom_plddts") if d.get("atom_plddts") is not None else d.get("atom_plddt")
    if pae is None:
        raise ValueError(f"full_data 缺 pae / token_pair_pae：{full_data}")
    payload: Dict[str, Any] = {"pae": pae}
    if plddt is not None:
        payload["atom_plddts"] = plddt
    with tempfile.TemporaryDirectory(prefix="pdd_ipsae_") as td:
        pae_path = os.path.join(td, "pae.json")
        with open(pae_path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
        cif = os.path.join(td, "model.cif")
        try:
            os.symlink(os.path.abspath(structure), cif)
        except OSError:
            shutil.copyfile(structure, cif)
        _run_official(pae_path, cif)
        rows = _parse(os.path.join(td, f"model_{int(PAE_CUTOFF)}_{int(DIST_CUTOFF)}.txt"))
    fwd = rows.get((binder, target, "asym"))
    rev = rows.get((target, binder, "asym"))
    lo, hi = sorted((binder, target))
    mx = rows.get((lo, hi, "max"))
    if not (fwd or rev or mx):
        seen = sorted({k[0] for k in rows} | {k[1] for k in rows})
        raise ValueError(f"官方 ipsae.py 主表没有 ({binder}, {target}) 链对；结构里的链: {seen}")
    r6 = lambda v: None if v is None else round(float(v), 6)  # noqa: E731
    ip_min = None if (fwd is None or rev is None) else min(fwd["ipsae"], rev["ipsae"])
    return {"ipsae_asym": r6(fwd["ipsae"] if fwd else None),
            "ipsae_reverse": r6(rev["ipsae"] if rev else None),
            "ipsae_max": r6(mx["ipsae"] if mx else None),
            "ipsae_min": r6(ip_min),
            "ipsae_d0chn_max": r6(mx["ipsae_d0chn"] if mx else None),
            "ipsae_n0res": mx["n0res"] if mx else None,
            "ipsae_nres_binder": fwd["nres1"] if fwd else None}


def select(vals: Dict[str, Any], variant: str = "max") -> Optional[float]:
    """按场景口径取判读值：max = 双向取大；asym = binder→target 方向；min = 双向取小（两方向都有才算）。"""
    if variant not in VARIANTS:
        raise ValueError(f"ipsae.variant 只能是 {VARIANTS}，实际 {variant!r}")
    return vals["ipsae_max"] if variant == "max" else vals["ipsae_min"] if variant == "min" else vals["ipsae_asym"]
