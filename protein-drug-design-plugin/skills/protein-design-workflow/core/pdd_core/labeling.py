"""labeling — 用阈值表给一批引擎结果打标签（S0.5 DROP/REVIEW/PASS/PENDING/INCOMPLETE + S1 双门）。

聚合口径（用户 2026-12-09 定稿，v0.9.7 收紧）: 以「候选 × 输入版本」为单位，不以作业名为单位。
- schedule 按 seed 拆作业、首轮与补跑又是不同作业名 → 按作业名分组会把一个候选的 5 个 seed 打成 5 条标签。
- 同一候选 ID 改过输入后重新排期 → 两版输入的 base_fingerprint 不同 → **必须分别输出**，
  不得把不同输入的读数合并成一个中位数（混用两轮清单曾把 0.90/PASS 与 0.20/DROP 混成 0.55/REVIEW）。
- 读数聚合与调度**共用**「同 seed 先取中位，再对 seed 取中位」（results.median_of_seed_medians）：
  一个 seed 重复跑 3 次 0.90、另两个各 0.20 → 0.20，不会因重复运行次数多而误判。

给 --requests 时：按请求清单把作业名映射回候选与输入指纹，按「候选 × 引擎 × 协议 × 体系 × base_fingerprint」
归并，seed 是统计单位。清单同时是**预期结果集合**（v0.9.7）：
- 已排期但没有任何结果文件 → INCOMPLETE（附原因），不会从结果里消失；
- 排了多个 seed 只返回一部分 → **PENDING**（补跑未齐，不下结论；首轮单 seed 分诊保留原口径）；
- 有结果但读数非有限 → INCOMPLETE；
- 整批没有匹配结果 → 命令返回 1，`--csv` 只写表头覆盖旧文件。
不给 --requests：保留「一文件一作业」的既有多 seed 单作业入口（按作业名分组，base_fingerprint 为空）。
**显式传入空清单 ≠ 省略 --requests**：空清单只报告「无计划作业」，不退回按作业名扫描目录中的其他作业。

ipSAE 轴（v0.9.12，可选的 S0.5 第二轴）: 场景 gates.s05 给了 `ipsae_discard` / `ipsae_review`（或阈值表带
`s05_ipsae_discard` / `s05_ipsae_review`）即启用。读数来自**官方 ipsae.py**（pdd_core/ipsae.py 进程内封装），
需要引擎输出 full_data PAE；聚合口径与 ipTM 相同（同 seed 取中位，再对 seed 取中位）。
**任一轴越线即降级**：候选标签 = ipTM 轴与 ipSAE 轴中较差的一个（DROP < REVIEW < PASS），`s05_iptm` / `ipsae`
两列分别保留各轴的判定。启用了 ipSAE 轴却没有任何可计算的读数（引擎没输出 PAE）→ INCOMPLETE，不静默放行；
部分 seed 缺读数 → 用其余 seed 判定并在 reason / `ipsae_missing_seeds` 注明。补种子（schedule）仍只看 ipTM 轴。
"""
from __future__ import annotations

import csv
import json
import os
import statistics
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from . import ipsae
from . import results as R
from .calibration import check_thresholds
from .identity import file_key, file_sha256, finite, _sha_ok
from .scenario import Scenario

INCOMPLETE = "INCOMPLETE"
PENDING = "PENDING"
NO_RESULT = "已排期但无结果文件"


def _iter_requests(request_paths: List[str]):
    for path in request_paths:
        with open(path, encoding="utf-8") as fh:
            for n, line in enumerate(fh, 1):
                if line.strip():
                    yield {**json.loads(line), "_line": f"{path}:{n}"}


ManifestKey = Tuple[str, str, str, Optional[int]]  # (engine_key, protocol, job_name, seed)


def _req_seed(req: Dict[str, Any]) -> Optional[int]:
    s = req.get("seed")
    return int(s) if s is not None else None


def _effective_assembly(scn: Optional[Scenario], req: Dict[str, Any]) -> Optional[str]:
    """清单行的生效体系：省略 → 继承协议配置；显式 → 必须是协议声明的那一个（v0.9.34 P1-2）。

    协议**声明了固定体系**时，清单显式填入另一个已声明体系 = 体系声明冲突（修复前同一份清单在验收与
    打标两个环节可以各自采用不同体系，结果随行顺序翻转）。给了场景才做这项核对（`scn=None` 的
    辅助函数只比显式值）。
    """
    explicit = req.get("assembly")
    if scn is None:
        return explicit
    where = req.get("_line", "?")
    proto = req.get("protocol")
    declared = scn.protocol(proto).get("assembly") if proto in scn.protocols() else None
    if explicit is not None:
        if explicit not in scn.assemblies():
            raise ValueError(f"清单行 {where} 的体系 {explicit!r} 未在场景声明"
                             f"（已声明: {sorted(scn.assemblies())}）")
        if declared is not None and explicit != declared:
            raise ValueError(f"清单行 {where} 的体系 {explicit!r} 与协议 {proto!r} 声明的体系 {declared!r} 不符——"
                             "协议已声明固定体系，清单只能省略（继承协议）或填同一个；"
                             "合并清单前先核对同一作业的协议与体系")
    return explicit or declared or "binary"


def load_request_map(request_paths: List[str], scn: Optional[Scenario] = None
                     ) -> Dict[ManifestKey, Dict[str, Any]]:
    """requests.jsonl / evaluation.jsonl → {(engine_key, protocol, job_name, seed): 清单行}。

    **索引键是四元组**（引擎 / 协议 / 作业名 / seed），与结果归属的核对维度一致：
    - 新式作业名自带输入指纹短标识，且一作业一 seed；
    - 历史作业（经 `cache --inputs-glob` 登记后被复用）常常**一个作业名下有多个 seed**
      （如一份 modelSeeds 含 100 个 seed 的对照输入），其 fingerprint 逐 seed 不同。
    指纹冲突只在**同一四元组**对应不同 fingerprint 时才算——不能因为作业名下有多个 seed 就拒绝整份清单。
    seed 缺失的清单行以 None 占位（旧清单兼容）。
    **同一四元组的多行不覆盖**（v0.9.18）：同名同 seed 的历史复跑可能登记了多批结果（不同目录的 cache），
    每行完整保留在 `rows` 里（主字段取第一行）——只保留一行会让两批复跑的取舍取决于清单传入顺序，
    标签可以因此翻转（DROP ↔ PASS）。
    **同一四元组的多行先核对体系与输入身份**（v0.9.34 P1-2）：体系不同或指纹不同一律拒绝（带清单文件名与
    行号），不再「主字段取第一行」——结果与行顺序、多份清单的传入顺序无关；体系与指纹都一致的多份历史
    测量照常全部保留。
    **同一四元组不得同时出现「本轮新提交」与「历史复用」两种身份**（v0.9.35 P1-2）：归属有歧义（新结果与
    登记路径无法区分）时拒绝并指出冲突行——修复前沿用首行的 `reused`，合并首轮与复用轮清单时标签随
    `--requests` 顺序翻转（10 条读数 / 0.50 / REVIEW ↔ 5 条 / 0.90 / PASS）。指纹一条有一条无同样拒绝。
    **明确被替代的旧作业按记录移除**（v0.9.35 P2-§3；v0.9.37 P1-§1）：补跑行 `superseded` 点名的旧记录不再
    计入预期集合、不再合成缺失记录；核对被替代记录的 `fingerprint` / `base_fingerprint`（新版条目）与规范化
    结果路径及已登记哈希，**只排除确实被替代的那个旧结果**——另一候选的同名同 seed 历史作业、同一输入的
    独立复跑路径必须保留（v0.9.36 按作业名 + seed 整组移除曾让另一候选从 5/5 缩成 3/3、中位数 0.10 → 0.90）。
    旧版条目缺输入指纹 / 旧提交行无法核实时拒绝合并（带来源行与冲突说明），不靠猜测定归属。
    """
    rows_all: List[Dict[str, Any]] = []
    for req in _iter_requests(request_paths):
        name = req.get("job_name")
        if not name:
            raise ValueError(f"请求清单缺少 job_name: {req.get('id')!r}")
        for key in ("id", "protocol", "engine_key"):       # 缺字段给明确诊断（不抛 KeyError）
            if key not in req:
                raise ValueError(f"清单行 {req.get('_line', '?')} 缺少 {key}（job_name={name!r}）")
        seed = _req_seed(req)
        # 路径类字段必须是字符串或 null（v0.9.39 P2-§5）：数字 / 数组 / 对象会在下游路径函数上抛 TypeError，
        # 改为带清单文件与行号的诊断；请用可信输入和结果重新生成有问题的缓存与清单
        for key in ("result_path", "pae_path", "structure_path"):
            val = req.get(key)
            if val is not None and not isinstance(val, str):
                raise ValueError(f"清单行 {req.get('_line', '?')} 的 {key} 不是字符串（{type(val).__name__} "
                                 f"{str(val)[:40]!r}；job_name={name!r}），无法核对路径——请用可信输入和结果"
                                 "重新生成有问题的缓存，再生成计划")
        rows_all.append({
            "id": req["id"], "job_name": name, "protocol": req["protocol"], "engine_key": req["engine_key"],
            "assembly": _effective_assembly(scn, req), "fingerprint": req.get("fingerprint"),
            "base_fingerprint": req.get("base_fingerprint"), "seed": seed,
            "reused": bool(req.get("reused")),
            "result_path": req.get("result_path"), "result_sha256": req.get("result_sha256"),
            "pae_path": req.get("pae_path"), "pae_sha256": req.get("pae_sha256"),
            "structure_path": req.get("structure_path"), "structure_sha256": req.get("structure_sha256"),
            "superseded": req.get("superseded") or [], "_line": req.get("_line")})
    # 按**记录**核对替代关系（v0.9.37 P1-§1）：移除被点名的旧记录，再按剩余有效记录重建分组并核对冲突
    targets = _supersession_targets(rows_all)
    kept: List[Dict[str, Any]] = []
    dropped_seeds: Dict[Tuple[Any, ...], Set[int]] = {}
    for row in rows_all:
        mk = (row["engine_key"], row["protocol"], row["job_name"], row["seed"])
        drop = False
        for src, entry in targets.get(mk, []):
            if _superseded_decision(row, src, entry):
                drop = True
                break
        if drop:
            if row.get("seed") is not None:
                gk = (row["id"], row.get("base_fingerprint"), row["engine_key"], row["protocol"])
                dropped_seeds.setdefault(gk, set()).add(int(row["seed"]))
            continue
        kept.append(row)
    # v0.9.37 P1-§1：按记录移除后，核对每个候选 × 输入版本 × 引擎 × 协议的预期 seed 集合没有缩小——
    # 移除旧记录只能替换同一 seed，不能让某个 seed 从清单里消失（修复前 A 补跑会把 B 同名行整组删掉，
    # B 从 5 个 seed 缩成 3 个，打标/几何仍报 3/3 通过，仅凭缺失数为零无法确认候选数据完整）。
    # 合法的重复读数（同 seed 多份）不改变 seed 集合，不报错。
    if dropped_seeds:
        kept_seeds: Dict[Tuple[Any, ...], Set[int]] = {}
        for row in kept:
            if row.get("seed") is not None:
                gk = (row["id"], row.get("base_fingerprint"), row["engine_key"], row["protocol"])
                kept_seeds.setdefault(gk, set()).add(int(row["seed"]))
        for gk, ds in dropped_seeds.items():
            lost = sorted(int(x) for x in ds - kept_seeds.get(gk, set()))
            if lost:
                base_txt = str(gk[1])[:12] + "…" if gk[1] else str(gk[1])
                raise ValueError(
                    f"按记录移除被替代行后，候选 {gk[0]!r}（输入 {base_txt} · {gk[2]} / {gk[3]}）的预期 seed 集合"
                    f"缺少 {lost}——预期数被缩小，不能确认候选数据完整；请重新运行 schedule 生成完整 "
                    "evaluation.jsonl，不要合并会丢掉记录的清单")
    out: Dict[ManifestKey, Dict[str, Any]] = {}
    for row in kept:
        mk = (row["engine_key"], row["protocol"], row["job_name"], row["seed"])
        prev = out.get(mk)
        if prev is None:
            out[mk] = {**row, "rows": [row]}
        else:
            prev["rows"].append(row)
    for mk, meta in out.items():
        rows_here = meta["rows"]
        if len(rows_here) < 2:
            continue
        first, name, seed = rows_here[0], mk[2], mk[3]
        for row in rows_here[1:]:
            if first["id"] != row["id"]:
                raise ValueError(f"请求清单中作业 {name!r}（seed {seed}）对应多个候选 ID（{first['id']!r} 与 "
                                 f"{row['id']!r}），拒绝归并（{first.get('_line')} 与 {row.get('_line')}）——"
                                 "同一历史作业只能对应一个候选；跨批次合并前先核对同一历史作业的候选 ID"
                                 "（如需合并别名，须显式记录代表 ID 与别名，不得靠读到的第一行决定归属）")
            prev_fp, row_fp = first.get("fingerprint"), row.get("fingerprint")
            if (prev_fp is None) != (row_fp is None):
                raise ValueError(f"请求清单中作业 {name!r}（seed {seed}）的登记一条带输入指纹、一条不带，无法确认"
                                 f"来源，拒绝归并（{first.get('_line')} 与 {row.get('_line')}）——"
                                 "旧式缺指纹记录与新版记录混用时无法核对归属；请用最新完整清单")
            if prev_fp != row_fp:
                raise ValueError(f"请求清单中作业 {name!r}（seed {seed}）对应多个输入指纹，拒绝归并："
                                 f"{str(prev_fp)[:12]}… 与 {str(row_fp)[:12]}…"
                                 f"（{first.get('_line')} 与 {row.get('_line')}）")
            if first.get("assembly") is not None and row.get("assembly") is not None \
                    and first["assembly"] != row["assembly"]:
                raise ValueError(f"请求清单中作业 {name!r}（seed {seed}）对应多个体系（{first['assembly']!r} 与 "
                                 f"{row['assembly']!r}），拒绝归并（{first.get('_line')} 与 {row.get('_line')}）——"
                                 "同一作业只能对应一个体系；合并清单前先核对同一作业的协议与体系")
            if first["reused"] != row["reused"]:
                raise ValueError(f"请求清单中作业 {name!r}（seed {seed}）同时出现「本轮新提交」与「历史复用」两种"
                                 f"身份，拒绝归并（{first.get('_line')} 与 {row.get('_line')}）——同一作业的归属有"
                                 "歧义（新结果与登记路径无法区分）；请使用覆盖本轮新提交与历史复用项的最新完整 "
                                 "evaluation.jsonl，不要合并首轮与复用轮清单")
    return out


def _path_key(path: Optional[str]) -> Optional[Tuple[Any, ...]]:
    """清单里登记的结果路径 → 物理文件身份（软链接 / 硬链接别名与真实路径是同一个文件，v0.9.39 P1-§2）；
    非字符串 / 空值 → None。"""
    return file_key(path) if isinstance(path, str) and path else None


def _supersession_targets(rows: List[Dict[str, Any]]
                          ) -> Dict[ManifestKey, List[Tuple[Dict[str, Any], Dict[str, Any]]]]:
    """补跑行 `superseded` 点名的目标键 → [(补跑行, 条目)]（v0.9.37 P1-§1）。

    目标键的 seed 取补跑行自己的 seed（被替代旧作业与补跑作业同 seed），引擎 / 协议取补跑行。
    条目未带 job_name 或补跑行没有 seed → 不构成替代目标（不静默移除任何行）。
    """
    out: Dict[ManifestKey, List[Tuple[Dict[str, Any], Dict[str, Any]]]] = {}
    for src in rows:
        if src.get("seed") is None:
            continue
        for entry in src.get("superseded") or []:
            if not isinstance(entry, dict):
                continue
            name = entry.get("job_name")
            if not name:
                continue
            mk = (src["engine_key"], src["protocol"], str(name), int(src["seed"]))
            out.setdefault(mk, []).append((src, entry))
    return out


def _superseded_decision(row: Dict[str, Any], src: Dict[str, Any], entry: Dict[str, Any]) -> bool:
    """清单行 `row` 是否被补跑行 `src` 的 superseded 条目 `entry` 确切替代（v0.9.37 P1-§1）。

    True=移除该行；False=不是该条目替代的旧记录（另一候选、不同输入、或同一输入的独立复跑路径，保留）；
    无法确认归属时抛 ValueError（带来源行与冲突说明）——拒绝含糊的合并，不靠猜测定归属。
    """
    e_fp, e_base = entry.get("fingerprint"), entry.get("base_fingerprint")
    where = (f"清单行 {row.get('_line')}（候选 {row.get('id')!r} 作业 {row.get('job_name')!r} seed "
             f"{row.get('seed')} result_path={row.get('result_path')!r}）与补跑行 {src.get('_line')}（候选 "
             f"{src.get('id')!r} 作业 {src.get('job_name')!r} seed {src.get('seed')}）的 superseded 记录"
             f"（作业 {entry.get('job_name')!r}，缓存来源 {entry.get('cache')}:{entry.get('line')}）")
    if e_fp is not None or e_base is not None:
        if not (isinstance(e_fp, str) and e_fp and isinstance(e_base, str) and e_base):
            raise ValueError(f"{where}带不完整的输入指纹（fingerprint={e_fp!r} base_fingerprint={e_base!r}），"
                             "无法核对输入身份，拒绝含糊的合并；请用最新完整 evaluation.jsonl")
        exp_fp, exp_base, fp_source = e_fp, e_base, "被替代条目"
    else:
        # 旧版条目没有保存被替代记录的输入指纹：退而用补跑行自己的输入指纹（同一输入补跑）
        s_fp, s_base = src.get("fingerprint"), src.get("base_fingerprint")
        if isinstance(s_fp, str) and s_fp and isinstance(s_base, str) and s_base:
            exp_fp, exp_base, fp_source = s_fp, s_base, "补跑行"
        else:
            exp_fp = exp_base = fp_source = None
    r_fp, r_base = row.get("fingerprint"), row.get("base_fingerprint")
    row_fp_ok = isinstance(r_fp, str) and bool(r_fp) and isinstance(r_base, str) and bool(r_base)
    if exp_fp is not None:
        if not row_fp_ok:
            # 旧版缺指纹行无法核实输入身份；路径已明确不同的可安全保留，其余拒绝
            rp0, ep0 = _path_key(row.get("result_path")), _path_key(entry.get("result_path"))
            if rp0 is not None and ep0 is not None and rp0 != ep0:
                return False
            raise ValueError(f"{where}的清单行缺少完整输入指纹（fingerprint={r_fp!r} base_fingerprint={r_base!r}），"
                             f"无法与{fp_source}的输入身份核对，拒绝含糊的合并；请用最新完整 evaluation.jsonl")
        if r_fp != exp_fp or r_base != exp_base:
            return False                  # 不同输入的记录不可相互替代（另一候选 / 另一版输入）：保留
    # 同一输入内替代关系只能发生在同一个候选 ID 上
    if row.get("id") != src.get("id"):
        raise ValueError(f"{where}指向不同候选 ID（{row.get('id')!r} 与 {src.get('id')!r}），无法确认替代归属，"
                         "拒绝含糊的合并——跨批次合并前先核对同一作业的候选 ID")
    rp = _path_key(row.get("result_path"))
    ep = _path_key(entry.get("result_path"))
    rsha, esha = row.get("result_sha256"), entry.get("result_sha256")
    hashes_ok = isinstance(rsha, str) and bool(rsha) and isinstance(esha, str) and bool(esha)
    if rp is not None:
        # 有结果路径的历史复用行：核对规范化路径 / 已登记哈希，只排除该结果路径
        if ep is None:
            raise ValueError(f"{where}缺被替代结果的路径，无法区分同一输入的独立复跑路径，拒绝含糊的合并；"
                             "请用最新完整 evaluation.jsonl")
        if rp != ep:
            return False                  # 另一个路径的独立复跑：保留
        if hashes_ok and rsha != esha:
            raise ValueError(f"{where}指向同一路径但登记哈希不一致（{rsha[:12]}… 与 {esha[:12]}…）——登记冲突，"
                             "无法确认替代归属，拒绝含糊的合并")
        if not hashes_ok and exp_fp is None:
            raise ValueError(f"{where}的旧版条目没有输入指纹且登记哈希不全，无法核对输入身份，拒绝含糊的合并；"
                             "请用最新完整 evaluation.jsonl 重新生成清单")
        return True
    if row.get("reused"):
        raise ValueError(f"{where}登记为历史复用却缺少 result_path，无法核对被替代路径，拒绝含糊的合并")
    # 没有结果路径的旧提交行：输入指纹（条目或补跑行）、引擎、协议、作业名、seed 均须核实（键已匹配）
    if exp_fp is None:
        raise ValueError(f"{where}的旧版条目没有输入指纹，无法核实旧提交行的输入身份，拒绝含糊的合并；"
                         "请用最新完整 evaluation.jsonl 重新生成清单")
    return True


def superseded_paths(job_map: Dict[ManifestKey, Dict[str, Any]]) -> Set[str]:
    """清单行记录的被隔离旧结果（v0.9.34 P1）：补跑前的登记文件，打标 / 几何一律不认领。

    schedule 把被体检隔离的登记记录写进补跑行的 `superseded`（作业名 / 结果路径 / 登记哈希 / 缓存文件与
    行号 / 原因），补跑作业名另带运行标识——两条保险：旧作业名的文件对不上新行，被隔离的路径再显式排除，
    补跑结果回来之前旧文件填不上空缺。
    """
    # 只有非空合法路径才进入排除集合（v0.9.39 P2-§5：数字 / 数组 / 对象等坏字段不得进路径函数）；判定用
    # 物理文件身份（别名路径与真实路径是同一个文件，v0.9.39 P1-§2）
    out: Set[Tuple[Any, ...]] = set()
    for meta in job_map.values():
        for row in meta["rows"]:
            for entry in row.get("superseded") or []:
                path = entry.get("result_path") if isinstance(entry, dict) else None
                if isinstance(path, str) and path:
                    out.add(file_key(path))
    return out


def lookup_meta(job_map: Dict[ManifestKey, Dict[str, Any]], *, engine_key: str, protocol: Optional[str],
                job: str, seed: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """按 (引擎, 协议, 作业名, seed) 取清单行；seed 精确优先，其次回退到该作业名下 seed 缺失的旧式行。"""
    if protocol is not None:
        hit = job_map.get((engine_key, protocol, job, seed))
        if hit is not None:
            return hit
        return job_map.get((engine_key, protocol, job, None))
    for (ekey, proto, name, s), meta in job_map.items():
        if ekey == engine_key and name == job and (s == seed or s is None):
            return meta
    return None


def iter_manifest(request_paths: Optional[List[str]]) -> List[Dict[str, Any]]:
    """清单全部行（去重后），供按引擎/协议遍历。"""
    return list(load_request_map(request_paths or []).values())


def _seed_in(selected: Optional[Iterable[int]], row_seed: Optional[int]) -> bool:
    """seed 子集过滤（v0.9.22）：未选子集 = 全部通过；选了子集则行 seed 必须在其中。

    seed 缺失的旧式行无法确认属于子集 → 子集模式下排除（该行文件不核验、不纳入、不计数）。
    """
    if selected is None:
        return True
    return row_seed is not None and int(row_seed) in {int(s) for s in selected}


def reused_results(request_paths: List[str], *, engine_key: Optional[str] = None,
                   protocol: Optional[str] = None,
                   seeds: Optional[Iterable[int]] = None) -> List[Tuple[str, Optional[str]]]:
    """评估清单里**历史复用**作业的结果文件（按规范化路径去重）：[(绝对路径, sha256)]。

    schedule 的 evaluation.jsonl 把已复用的历史作业也列进来，并带上登记缓存时核验过的 result_path /
    result_sha256。label / geometry **只从这些已登记的路径读取**历史复用结果。
    engine_key / protocol 给定时只取该引擎 / 协议的复用作业（v0.9.20：**哈希核验只对本次选中的引擎与
    协议执行**——合并清单里其他协议的文件由路径索引识别并跳过，其内容损坏不应中断本次评估）。
    seeds 给定时只取所选 seed 的复用作业（v0.9.22：子集运行时核验与纳入同 scan 的 seed 过滤对齐——
    子集外的文件损坏不应中断子集评估，统计也只计实际纳入的文件）。
    同一 (作业, seed) 的**多批复跑登记全部保留**（v0.9.18，按路径去重）——每批都是一次独立重复测量，
    由「同 seed 先取中位」口径合并，取舍不得取决于清单传入顺序。同一路径在新旧清单都登记过时
    （归属一致），**优先保留带 seed（能定位核验 sha）的记录**（v0.9.24 P1）——先遇到的旧行（无 seed、
    可能无 sha）不该决定核验与纳入，否则结果取决于清单顺序。
    """
    # 按物理文件身份去重（v0.9.39 P1-§2）：同一文件的别名路径只算一份，代表路径用于定位与扫描
    best: Dict[Tuple[Any, ...], Tuple[Optional[str], Optional[int]]] = {}
    order: List[Tuple[Tuple[Any, ...], str]] = []
    for meta in iter_manifest(request_paths):
        if engine_key is not None and meta["engine_key"] != engine_key:
            continue
        if protocol is not None and meta["protocol"] != protocol:
            continue
        for row in meta["rows"]:
            if not row["reused"] or not isinstance(row.get("result_path"), str) or not row["result_path"]:
                continue
            if not _seed_in(seeds, row.get("seed")):
                continue
            p = os.path.abspath(os.path.expanduser(row["result_path"]))
            k = file_key(p)
            prev = best.get(k)
            if prev is None:
                order.append((k, p))
                best[k] = (row.get("result_sha256"), row.get("seed"))
                continue
            # 同一路径两个不同的非空 summary 哈希 = 登记冲突（同一文件修改前后分别登记过），
            # 无法判定哪个版本有效——显式报错（v0.9.25 P2-b），不随清单顺序静默择一
            prev_sha, row_sha = prev[0], row.get("result_sha256")
            if prev_sha and row_sha and prev_sha != row_sha:
                raise ValueError(f"同一结果文件 {p} 被登记了两个不同的 summary 哈希（{str(prev_sha)[:8]}… 与 "
                                 f"{str(row_sha)[:8]}…）——同一文件修改前后分别登记过，登记冲突：请选定一个"
                                 "有效版本（用最新登记重新生成评估清单），不要合并新旧清单")
            # 归属一致的重复登记：带 seed 的记录优先（能定位核验；旧行无 seed 时 sha 常缺失）
            if prev[1] is None and row.get("seed") is not None:
                best[k] = (row.get("result_sha256"), row.get("seed"))
            elif prev[1] is not None and row.get("seed") is not None \
                    and not prev[0] and row.get("result_sha256"):
                best[k] = (row.get("result_sha256"), row.get("seed"))
    return [(p, best[k][0]) for k, p in order]


def reused_result_inputs(request_paths: Optional[List[str]], *,
                         engine_key: Optional[str] = None,
                         protocol: Optional[str] = None,
                         seeds: Optional[Iterable[int]] = None) -> List[str]:
    """历史复用结果中**当前存在且内容未变**的文件路径；用于并入 label / geometry 的读取输入。

    文件已不在 → 不纳入（该 seed 按缺结果处理，进入 PENDING / INCOMPLETE）；
    内容与登记时不同 → 报错（须重新 cache 登记后再 schedule）。
    引擎 / 协议 / seed 过滤语义同 reused_results（v0.9.20 / v0.9.22）：本次评估选中的引擎、协议与
    seed 之外的复用文件不并入读取、不做核验（它们本就进不了读数——子集运行时子集外的损坏不应中断）。
    """
    inputs: List[str] = []
    for p, sha in reused_results(request_paths or [], engine_key=engine_key, protocol=protocol,
                                 seeds=seeds):
        if not os.path.isfile(p):
            continue
        if sha and file_sha256(p) != sha:
            raise ValueError(f"历史复用结果内容已改变：{p}；须用原始输入重新 cache 登记后再 schedule")
        inputs.append(p)
    return inputs


def reused_assets(request_paths: Optional[List[str]], *,
                  engine_key: Optional[str] = None,
                  protocol: Optional[str] = None,
                  seeds: Optional[Iterable[int]] = None) -> Dict[str, Dict[str, str]]:
    """历史复用结果登记过的 ipSAE 原料：{summary 物理文件身份: {"pae": 路径, "structure": 路径}}。

    v0.9.16：登记行可带 pae_path / pae_sha256 / structure_path / structure_sha256（cache 登记启用 ipSAE 的
    引擎时写入）。本函数核验**内容**（sha 与登记时不一致 → 报错：登记后 PAE / 结构被改动，PASS ↔ DROP 可以
    被这样操纵，必须拒绝）；文件缺失 → 不进映射（该 seed 的 ipSAE 按缺原料处理，ipTM 复用不受影响）。
    v0.9.20：核验范围限定在**本次选中的引擎与协议**——合并清单里其他协议的复用文件不做 PAE/结构校验
    （其 summary/PAE 损坏不应中断本次协议的评估；文件本身由归属规则跳过，不参与读数）。
    v0.9.22：同样限定在**所选 seed 子集**——子集外的文件不核验、不进映射（文件不在读取范围内）。
    """
    out: Dict[str, Dict[str, str]] = {}
    for meta in iter_manifest(request_paths or []):
        if engine_key is not None and meta["engine_key"] != engine_key:
            continue
        if protocol is not None and meta["protocol"] != protocol:
            continue
        for row in meta["rows"]:
            if not row["reused"] or not row.get("result_path") \
                    or not row.get("pae_path") or not row.get("structure_path"):
                continue
            if not _seed_in(seeds, row.get("seed")):
                continue
            # 声明了配套文件路径就必须带有效哈希（v0.9.36 P2-§4.1）：异常登记的文件不得参与评估——
            # 不进映射即「该文件不参与 ipSAE」，与旧格式（完全没登记配套文件）的兼容逻辑分开
            if not _sha_ok(row.get("pae_sha256")) or not _sha_ok(row.get("structure_sha256")):
                continue
            if any(not isinstance(row.get(k), str) or not row[k]
                   for k in ("result_path", "pae_path", "structure_path")):
                continue  # 路径字段类型异常的登记不参与（load_request_map 已对清单行给出诊断）
            sp = os.path.abspath(os.path.expanduser(row["result_path"]))
            if not os.path.isfile(sp):
                continue  # summary 缺失由 reused_result_inputs / 缺结果逻辑处理
            assets: Dict[str, str] = {}
            for path, sha, what in ((row["pae_path"], row.get("pae_sha256"), "PAE"),
                                    (row["structure_path"], row.get("structure_sha256"), "结构")):
                path = os.path.abspath(os.path.expanduser(path))
                if not os.path.isfile(path):
                    # 登记时原料存在、复用时消失 = 被移走 / 删除（删掉 PAE 即可把 DROP 洗成 ipTM-only 的 PASS）→ 拒绝
                    raise ValueError(f"历史复用作业登记的 {what} 文件缺失：{path}；该结果登记时带 ipSAE 原料，"
                                     "复用时必须原样存在（恢复文件或重新 cache 登记后再打标）")
                if sha and file_sha256(path) != sha:
                    raise ValueError(f"历史复用的 ipSAE 原料内容已改变（{what}）：{path}；登记后被改动会让 "
                                     "PASS ↔ DROP 被静默操纵，拒绝打标——请重新 cache 登记或恢复文件")
                assets[what] = path
            out[file_key(sp)] = {"pae": assets["PAE"], "structure": assets["结构"]}
    return out


def check_reused_assets(rec: Dict[str, Any], asset_map: Dict[str, Dict[str, str]]) -> None:
    """扫描解析到的 full_data / 结构必须与登记过的路径一致；不一致 = 目录内容被改动，拒绝。

    登记行与扫描解析都可能以相对路径形式出现（如相对 --results 的解析结果），比较前统一规范化，
    否则同一文件会因写法不同被误报为「路径不一致」。
    """
    a = asset_map.get(file_key(rec["summary_path"]))
    if a is None:
        return
    # 同一物理文件（别名路径）视为一致（v0.9.39 P1-§2）
    fd = file_key(rec["full_data"]) if rec.get("full_data") else None
    st = file_key(rec["structure"]) if rec.get("structure") else None
    fd_t, st_t = (file_key(a["pae"]) if a.get("pae") else None, file_key(a["structure"]) if a.get("structure") else None)
    if fd != fd_t:
        raise ValueError(f"历史复用结果 {rec['summary_path']} 的 PAE 与登记不一致：登记 {a['pae']}，"
                         f"现在解析到 {rec.get('full_data')}——目录内容已改变，拒绝打标")
    if st != st_t:
        raise ValueError(f"历史复用结果 {rec['summary_path']} 的结构与登记不一致：登记 {a['structure']}，"
                         f"现在解析到 {rec.get('structure')}——目录内容已改变，拒绝打标")


def reuse_path_index(job_map: Dict[ManifestKey, Dict[str, Any]], *,
                     engine_key: Optional[str] = None) -> Dict[Tuple[Any, ...], Tuple[Dict[str, Any], Dict[str, Any]]]:
    """复用文件的「物理文件身份 → (清单行组, 具体登记行)」索引（label 与 geometry 共用；别名路径归并，
    v0.9.39 P1-§2）。

    不按引擎预过滤：跨引擎重复登记（同一路径被两个引擎的行登记）在这里就能发现；认领时的引擎 /
    协议 / seed 核对见 claim_scan_record。同一路径对应两个不同输入指纹 = 归属不明，拒绝。
    v0.9.23 同时保留**具体登记行**（含其 seed 字段）——seed 子集过滤要在认领时按行的 seed 判断，
    缺 seed 的旧式行才能被识别并提示重新登记。
    """
    out: Dict[Tuple[Any, ...], Tuple[Dict[str, Any], Dict[str, Any]]] = {}
    for meta in job_map.values():
        for row in meta["rows"]:
            if not row["reused"] or not isinstance(row.get("result_path"), str) or not row["result_path"]:
                continue
            p = os.path.abspath(os.path.expanduser(row["result_path"]))
            k = file_key(p)
            prev = out.get(k)
            if prev is None:
                out[k] = (meta, row)
                continue
            prev_fp, row_fp = prev[1].get("fingerprint"), row.get("fingerprint")
            # 真正的冲突 = 双方都带指纹且不同（归属矛盾）。旧式清单常不带指纹（None）——无法比对，
            # 不算冲突，只参与「优先保留带 seed 行」的排序
            if prev_fp is not None and row_fp is not None and prev_fp != row_fp:
                raise ValueError(f"同一结果文件 {p} 被两个不同输入指纹的清单行登记，归属不明，拒绝处理")
            # 同一路径两个不同的非空 summary 哈希 = 登记冲突（v0.9.25 P2-b，与清单顺序无关）
            prev_sha, row_sha = prev[1].get("result_sha256"), row.get("result_sha256")
            if prev_sha and row_sha and prev_sha != row_sha:
                raise ValueError(f"同一结果文件 {p} 被登记了两个不同的 summary 哈希（{str(prev_sha)[:8]}… 与 "
                                 f"{str(row_sha)[:8]}…）——同一文件修改前后分别登记过，登记冲突：请选定一个"
                                 "有效版本（用最新登记重新生成评估清单），不要合并新旧清单")
            # 归属一致的重复记录（同一路径在新旧清单都登记过）：**优先保留带 seed 的行**（v0.9.24 P1）——
            # 谁后写谁覆盖会让认领结果取决于清单传入顺序（旧行在后 → 子集口径下 unseeded 跳过 → 漏读；
            # 新行在后 → 正常认领）。带 seed 的行能通过认领层的子集过滤与哈希定位，是更完整的登记。
            if prev[1].get("seed") is None and row.get("seed") is not None:
                out[k] = (meta, row)
    return out


def claim_scan_record(sp: str, *, job: str, seed: int, job_map: Dict[ManifestKey, Dict[str, Any]],
                      reuse_by_path: Dict[str, Tuple[Dict[str, Any], Dict[str, Any]]],
                      engine_key: str, protocol: Optional[str],
                      seeds: Optional[Iterable[int]] = None,
                      superseded: Optional[Set[Tuple[Any, ...]]] = None
                      ) -> Tuple[Optional[Dict[str, Any]], bool, Optional[str]]:
    """清单模式下一条扫描结果的归属（label 与 geometry 共用，v0.9.19 统一）。

    返回 (meta, 按路径认领, 跳过原因)；跳过原因 ∈ None / "foreign" / "unselected" / "unseeded" / "superseded"。
    ⓪ 路径在清单记录的被隔离旧结果里（v0.9.34 P1）→ "superseded"：**先于一切认领**——补跑前的旧文件
       既不能按登记行复用，也不能被同名同 seed 的新提交行认领；
    ① 路径命中复用索引 → **按登记行认领**（该登记行的引擎 / 协议 / seed 即文件的归属）：引擎或协议
       与本次评估不符 → "foreign"；seed 子集过滤（v0.9.23）在**认领时**按行的 seed 判断——
       行 seed 不在子集 → "unselected"；行缺 seed（旧式记录无法确认归属）→ "unseeded"
       （提示重新登记）。跳过的文件不参与读数，未经核验的内容也不会被认领；
    ② 未命中 → 按 引擎 / 协议 / 作业名 / seed 四重核对：seed 子集模式下**不做 seed 缺失行回退**
       （无法确认该文件属于所选子集）；无子集时保持原回退行为；
    ③ 两者皆无 → meta=None、skip=None（调用方按放错目录 / 未登记处理）。
    经②回退命中复用行时，调用方须核对本行登记路径与实际文件一致（命中别的批次不认领）。
    """
    k = file_key(sp)               # 物理文件身份：别名路径与真实路径是同一个文件（v0.9.39 P1-§2）
    if superseded and k in superseded:
        return None, False, "superseded"
    hit = reuse_by_path.get(k)
    if hit is not None:
        rp_meta, rp_row = hit
        if rp_meta["engine_key"] != engine_key or (protocol is not None and rp_meta["protocol"] != protocol):
            return None, False, "foreign"
        if not _seed_in(seeds, rp_row.get("seed")):
            # 带回 meta 供调用方按候选记账（v0.9.24 P1-b）：跳过的旧记录要折算进该候选的完整性判定
            return rp_meta, False, ("unseeded" if rp_row.get("seed") is None else "unselected")
        return rp_meta, True, None
    if protocol is not None:
        meta = job_map.get((engine_key, protocol, job, int(seed)))
        if meta is not None:
            return meta, False, None
        legacy_row = job_map.get((engine_key, protocol, job, None))
        if legacy_row is not None:
            if seeds is not None:
                # 子集口径无法确认该文件属于所选 seed → 跳过（带回 meta 供按候选记账）
                return legacy_row, False, "unseeded"
            return legacy_row, False, None  # 无子集口径：回退到 seed 缺失行（调用方核对本行登记路径）
        return None, False, None  # 清单里根本没有该作业 → 调用方按放错目录 / 未登记处理
    meta = lookup_meta(job_map, engine_key=engine_key, protocol=None, job=job, seed=int(seed))
    if meta is not None and seeds is not None:
        has_exact = any(r.get("seed") is not None and int(r["seed"]) == int(seed) for r in meta["rows"])
        if not has_exact:
            return meta, False, "unseeded"  # 只回退命中了 seed 缺失行 → 子集模式无法确认归属（带 meta 供记账）
    return meta, False, None


def planned_jobs(request_paths: List[str], *, engine_key: str, protocol: Optional[str] = None) -> List[Dict[str, Any]]:
    """清单中属于本引擎（和协议）的计划作业；用于区分「空清单」与「无匹配结果」。"""
    return [m for m in iter_manifest(request_paths)
            if m["engine_key"] == engine_key and (protocol is None or m["protocol"] == protocol)]


def _median(vals: List[float]) -> Optional[float]:
    return statistics.median(vals) if vals else None


def _seeds_text(seeds) -> str:
    return ",".join(str(s) for s in sorted(seeds)) or "-"


_AXIS_RANK = {"DROP": 0, "REVIEW": 1, "PASS": 2}


def _worse(a: Optional[str], b: Optional[str]) -> Optional[str]:
    """任一轴越线即降级：取两轴中较差的标签。"""
    if a is None:
        return b
    if b is None:
        return a
    return a if _AXIS_RANK[a] <= _AXIS_RANK[b] else b


def ipsae_lines(scn: Scenario, thresholds: Dict[str, Any], *, engine_key: Optional[str] = None,
                assembly: Optional[str] = None) -> Tuple[Optional[float], Optional[float]]:
    """ipSAE 轴的弃置线 / 复核线；两条都是 None = 该引擎 / 体系不启用 ipSAE 轴。

    **线只属于场景 gates，按「引擎 × 体系 × 计分口径」三重绑定**：
      `gates.s05.ipsae[engine_key][assembly] = {discard, review, variant, source}`。
    口径（variant）必须与场景 `geometry.ipsae.variant` 一致——0.150/0.453 是 max 口径标定的，换口径数值不可比。
    **阈值表不再携带 ipSAE 线**（v0.9.16）：表的表头（引擎 / 协议）与线的适用范围本就无关，裸线曾把
    OD 二元的线泄漏给 Mol-1 三元；ipSAE 线也不是 calibrate 派生的，表里带它没有任何合法用途。
    不分引擎 / 体系的简写 `gates.s05.ipsae_discard / ipsae_review` 仍可用，但只适合单引擎单体系场景，
    且口径固定按 max（场景 variant ≠ max 时必须在 validate 改写为嵌套形式）。
    """
    t = thresholds.get("thresholds") or {}
    for key in ("s05_ipsae_discard", "s05_ipsae_review"):
        if key in t:
            raise ValueError(
                f"阈值表含 {key}：ipSAE 线只属于场景 gates.s05.ipsae（按 引擎 × 体系 × 口径 标定），"
                "阈值表不再携带——裸线会跨体系 / 跨引擎泄漏（如把 OD 二元的线套到 Mol-1 三元）。"
                "请把线写进 scenario.yaml 后重新打标")
    variant = scn.get("geometry", "ipsae", "variant", default="max") or "max"
    gate = scn.get("gates", "s05") or {}
    if engine_key is not None and assembly is not None:
        spec = (gate.get("ipsae") or {}).get(engine_key, {}).get(assembly)
        if isinstance(spec, dict) and spec.get("source", "manual") in ("s00", "manual"):
            if (spec.get("variant") or "max") != variant:
                return None, None  # 口径不同：该线对本场景不生效（validate 会先报配置不一致）
            vals: List[Optional[float]] = []
            for field, what in (("discard", "ipSAE 弃置线"), ("review", "ipSAE 复核线")):
                v = spec.get(field)
                vals.append(finite(v, f"gates.s05.ipsae.{engine_key}.{assembly} {what}")
                            if v is not None else None)
            if vals[0] is not None or vals[1] is not None:
                return vals[0], vals[1]
    if gate.get("source") in ("s00", "manual") and variant == "max":
        vals = []
        for field, what in (("ipsae_discard", "ipSAE 弃置线"), ("ipsae_review", "ipSAE 复核线")):
            v = gate.get(field)
            vals.append(finite(v, f"gates.s05 {what}") if v is not None else None)
        if vals[0] is not None or vals[1] is not None:
            return vals[0], vals[1]
    return None, None


def _chain_roles(scn: Scenario, assembly: str) -> Tuple[str, str]:
    """体系里的 (binder 链 id, target 链 id)——ipSAE 的方向由它决定（asym = binder→target）。"""
    chains = scn.assembly(assembly)["chains"]
    b = next((c["id"] for c in chains if c["role"] == "binder"), None)
    t = next((c["id"] for c in chains if c["role"] == "target"), None)
    if not b or not t:
        raise ValueError(f"体系 {assembly!r} 缺 binder / target 链，无法确定 ipSAE 方向")
    return b, t


def _ipsae_reading(rec: Dict[str, Any], binder: str, target: str,
                   variant: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """一条结果记录的 ipSAE 读数（保留全部口径：max / asym / reverse / min）；缺原料 / 计算失败 → (None, 原因)。"""
    if not rec.get("full_data"):
        return None, "no_full_data(引擎未输出 PAE)"
    if not rec.get("structure"):
        return None, "no_structure"
    try:
        vals = ipsae.compute(rec["full_data"], rec["structure"], binder, target)
    except Exception as e:  # noqa: BLE001
        return None, f"ipsae_error({str(e)[:60]})"
    if ipsae.select(vals, variant) is None:
        return None, f"ipsae_missing(官方主表无 {variant} 读数)"
    return vals, None


def _ipsae_medians(groups: Dict[int, List[Dict[str, Any]]], variant: str) -> Optional[float]:
    """ipSAE 聚合：同 seed 取中位，再对 seed 取中位；variant 决定判读列。"""
    key = {"max": "ipsae_max", "asym": "ipsae_asym", "min": "ipsae_min"}[variant]
    per_seed: Dict[int, List[float]] = {}
    for seed, readings in groups.items():
        vals = [r[key] for r in readings if r.get(key) is not None]
        if vals:
            per_seed[seed] = [statistics.median(vals)]
    return R.median_of_seed_medians(per_seed) if per_seed else None


def _ipsae_coverage_floor(min_coverage: float, expected_seeds: Set[int], n_iptm: int) -> int:
    """ipSAE 可判 seed 数的下限（绝对个数）：期望 seed 集合存在时按覆盖率 × 期望数，否则按 ipTM seed 数。"""
    base = len(expected_seeds) if expected_seeds else n_iptm
    import math
    return max(1, math.ceil(min_coverage * base))


def label(scn: Scenario, thresholds: Dict[str, Any], results_globs: List[str], *,
          engine_key: str = "primary", csv_path: Optional[str] = None,
          metric: str = "iptm", requests: Optional[List[str]] = None,
          allow_unaccepted: bool = False, protocol: Optional[str] = None) -> List[Dict[str, Any]]:
    """返回按「候选 × 输入版本」聚合的标签行。缺结果/部分完成/缺有限读数 → 明确状态，不静默放行。

    S1 晋级三列（v0.9.29 形态 A）：`s1_in_pool` / `s1_axis2_highconf`（ipTM 双轴布尔）之外新增
    `s1_ipsae` 三态列——复用场景 gates.s05.ipsae 的「引擎 × 体系」线判 PASS / REVIEW / DROP；
    未设线的引擎 × 体系、以及 PENDING / INCOMPLETE / seed 子集 / 混旧登记行一律留空 None。
    晋级口径 = 前两列都真 且 s1_ipsae ≠ DROP（ipSAE 弃置级即使 ipTM 双轴过门也否决晋级）。
    """
    protocol = protocol or (thresholds.get("protocol") or {}).get("name")
    if not protocol:
        raise ValueError("阈值表缺 protocol.name，且未指定 --protocol")
    check_thresholds(scn, protocol, [engine_key], thresholds,
                     require_accepted=not allow_unaccepted, purpose="打标")
    engine = scn.engine(engine_key)
    proto_seeds = (thresholds.get("protocol") or {}).get("seeds")
    allowed = set(int(s) for s in proto_seeds) if proto_seeds else None
    t = thresholds["thresholds"]
    d_line = finite(t["s05_discard"]["value"], "s05_discard")
    r_line = finite(t["s05_review"]["value"], "s05_review")
    # ipSAE 轴（可选第二轴）：阈值表给了以表为准；否则按「引擎 × 体系」读场景 gates（manual / s00）。
    # 同一次打标里可能同时有二元与三元作业 → 门线按行所属体系解析；任一体系给了线就要为本次引擎计算读数。
    default_assembly = scn.protocol(protocol).get("assembly", "binary")
    _lines_cache: Dict[str, Tuple[Optional[float], Optional[float]]] = {}

    def _lines_for(asm: Optional[str]) -> Tuple[Optional[float], Optional[float]]:
        key_asm = asm or default_assembly
        if key_asm not in _lines_cache:
            _lines_cache[key_asm] = ipsae_lines(scn, thresholds, engine_key=engine_key, assembly=key_asm)
        return _lines_cache[key_asm]

    use_ipsae = any(l is not None for a in list(scn.assemblies()) + [default_assembly] for l in _lines_for(a))
    ipsae_variant = scn.get("geometry", "ipsae", "variant", default="max") or "max"
    if ipsae_variant not in ipsae.VARIANTS:
        raise ValueError(f"geometry.ipsae.variant 只能是 {ipsae.VARIANTS}，实际 {ipsae_variant!r}")
    report_ipsae = use_ipsae or bool(scn.get("geometry", "ipsae", "report"))
    cov_raw = scn.get("geometry", "ipsae", "min_seed_coverage", default=0.6)
    ipsae_min_coverage = float(0.6 if cov_raw is None else cov_raw)  # 显式 null = 按默认覆盖下限
    floor_raw, axis2_raw = t.get("s1_pool_floor", {}).get("value"), t.get("s1_axis2_highconf", {}).get("value")
    floor = finite(floor_raw, "s1_pool_floor") if floor_raw is not None else None
    axis2 = finite(axis2_raw, "s1_axis2_highconf") if axis2_raw is not None else None
    # S1 ipSAE 否决策略（v0.9.30）：drop = 仅弃置级否决（默认）；review = 弃置级与复核级都否决；
    # off = 不否决（s1_ipsae 仍计算并列出，供复核）。未设线的引擎 × 体系与 PENDING / INCOMPLETE 不受影响。
    ipsae_veto = scn.get("gates", "s1", "ipsae_veto", default="drop") or "drop"
    # 显式传入清单文件（哪怕为空）= 清单模式；省略 = 按作业名的兼容口径
    use_manifest = bool(requests)
    job_map = load_request_map(requests, scn=scn) if use_manifest else {}
    # 清单行记录的被隔离旧结果（v0.9.34 P1）：补跑前的登记文件一律不认领（与 geometry 共用同一判断）
    superseded = superseded_paths(job_map) if use_manifest else set()
    # 复用文件按「已登记路径」建索引（label 与 geometry 共用同一套归属逻辑，v0.9.19）
    reuse_by_path: Dict[str, Tuple[Dict[str, Any], Dict[str, Any]]] = \
        reuse_path_index(job_map) if use_manifest else {}
    # 真子集判定（v0.9.23）：正式阈值表总携带完整批次的 protocol.seeds——那不是子集。只有当清单里
    # 存在被 allowed 排除的计划 seed（expected ⊂ full_expected）时，核验 / 纳入 / 认领才按子集收紧；
    # 全批次表保持既往行为（无 seed 的旧式清单行照常核验与参与）
    subset_seeds = None
    if use_manifest and allowed is not None:
        for meta in job_map.values():
            if meta["engine_key"] != engine_key or meta["protocol"] != protocol:
                continue
            row_seeds = {int(r["seed"]) for r in meta["rows"] if r.get("seed") is not None}
            has_unseeded = any(not r.get("seed") for r in meta["rows"])
            # 两种情形都在认领 / 核验层收紧：清单 seed 被 thr 排除（真子集），或清单含缺 seed 的
            # 旧式行而 thr 按 seed 记账（seed 子集口径下无法确认旧文件归属 → 跳过并提示重新登记；
            # thr 不带 seeds 的旧口径不受影响，legacy 清单照常核验参与）
            if (row_seeds and row_seeds - {int(s) for s in allowed}) or has_unseeded:
                subset_seeds = allowed
                break
    # 历史复用结果登记过的 ipSAE 原料（PAE / 结构）：核验内容与解析一致性，防止 PASS ↔ DROP 被静默操纵
    asset_map = reused_assets(requests, engine_key=engine_key, protocol=protocol,
                              seeds=subset_seeds) if use_manifest else {}

    # key = (candidate, engine_key, protocol, assembly, base_fingerprint) → {seed: [readings]}
    groups: Dict[Tuple[str, str, str, str, Optional[str]], Dict[int, List[float]]] = {}
    jobs_of: Dict[Tuple[str, str, str, str, Optional[str]], set] = {}
    bad: Dict[Tuple[str, str, str, str, Optional[str]], int] = {}
    misplaced: Dict[Tuple[str, str, str, str, Optional[str]], int] = {}
    # 作业名错配（目录 ≠ 文件名，v0.9.32 P1）：按**目录作业名**归到候选名下，与「放错目录」同类
    mismatch_by_job: Dict[str, List[Dict[str, Any]]] = {}
    unregistered: Dict[Tuple[str, str, str, str, Optional[str]], int] = {}
    expected: Dict[Tuple[str, str, str, str, Optional[str]], Set[int]] = {}
    # 完整批次的 seed 全集（v0.9.23 P2）：清单里全部计划 seed；子集运行时 expected ⊆ full_expected
    full_expected: Dict[Tuple[str, str, str, str, Optional[str]], Set[int]] = {}
    scanned: Dict[Tuple[str, str, str, str, Optional[str]], Set[int]] = {}
    # ipSAE 轴：同 seed 多次读数先取中位再对 seed 取中位（与 ipTM 共用聚合口径）；bad 记每个 seed 的缺读数原因
    ipsae_groups: Dict[Tuple[str, str, str, str, Optional[str]], Dict[int, List[float]]] = {}
    ipsae_bad: Dict[Tuple[str, str, str, str, Optional[str]], Dict[int, str]] = {}
    # 旧格式缓存（v0.9.17）：只登记了 summary、没有 ipSAE 原料的复用**文件**不参与 ipSAE——
    # 跳过是逐文件的（v0.9.19，不是按 seed）：同 seed 的有效复跑 / 新结果照常计算，
    # 只记下每 seed 跳过了几份，行构建时再分流（有读数 → 注明；没读数 → 按缺原料处理）
    ipsae_skip_notes: Dict[Tuple[str, str, str, str, Optional[str]], Dict[int, int]] = {}
    n_foreign = 0
    n_superseded = 0
    roles: Dict[str, Tuple[str, str]] = {}
    # 旧式登记（缺 seed 字段）的「未确认计划记录」按候选**从清单统计**（v0.9.25 P1，不依赖扫描）——
    # 旧文件缺失或不在 --results 范围内时扫描层根本遇不到它们，完整性判定仍须计入：
    # 同一路径已被带 seed 的新版记录确认（同候选）→ 属重复登记，不算未确认；
    # 其余旧记录只要存在，候选就不判「批次齐全」→ S1 晋级列留空
    seeded_paths: Dict[Tuple[str, str, str, str, Optional[str]], Set[str]] = {}
    unconfirmed_legacy: Dict[Tuple[str, str, str, str, Optional[str]], Set[str]] = {}
    if use_manifest:
        # 清单即预期结果集合：先把本引擎/协议的全部 (作业, seed) 登记为空组，没结果也要出行。
        # v0.9.23 P2：**完整批次**（full_expected）与**本轮所选子集**（expected）分开记账——
        # seed 子集运行时，未选择的 seed 是「未选择」而非「已排期未返回」，不得判 PENDING
        for (ekey_m, proto_m, job, seed), meta in sorted(job_map.items(), key=lambda kv: tuple(str(x) for x in kv[0])):
            if meta["engine_key"] != engine_key or meta["protocol"] != protocol:
                continue
            key = (meta["id"], engine_key, protocol, meta["assembly"] or default_assembly,
                   meta["base_fingerprint"])
            groups.setdefault(key, {})
            jobs_of.setdefault(key, set()).add(job)
            if seed is not None:
                full_expected.setdefault(key, set()).add(int(seed))
                if allowed is None or int(seed) in allowed:
                    expected.setdefault(key, set()).add(int(seed))
            for row in meta["rows"]:
                if not row["reused"] or not isinstance(row.get("result_path"), str) or not row["result_path"]:
                    continue
                p = file_key(row["result_path"])     # 物理身份：别名路径与真实路径同一份
                if row.get("seed") is not None:
                    seeded_paths.setdefault(key, set()).add(p)
                else:
                    unconfirmed_legacy.setdefault(key, set()).add(p)
        for key, paths in list(unconfirmed_legacy.items()):
            unconfirmed_legacy[key] = paths - seeded_paths.get(key, set())
    seen_paths: Set[Tuple[Any, ...]] = set()
    # 历史复用结果（评估清单带 result_path）直接并入读取：不在本轮 --results 范围内也不漏算
    inputs: List[str] = list(results_globs) + reused_result_inputs(requests, engine_key=engine_key,
                                                                   protocol=protocol, seeds=subset_seeds)
    for pat in inputs:
        for rec in R.scan_records(pat, engine, allowed_seeds=allowed, sample=0):
            # 重叠的 --results glob / 别名目录：同一物理文件（设备号 + inode）只计一次；不同文件的同 seed 读数
            # 是独立重复测量，保留（v0.9.39 P1-§2：软链接目录、硬链接文件不得把 10 份读数算成 15 份）
            sp = os.path.abspath(os.path.expanduser(rec["summary_path"]))
            spk = file_key(sp)
            if spk in seen_paths:
                continue
            seen_paths.add(spk)
            job = rec["job"]
            if rec.get("name_mismatch"):
                # 作业名错配（目录 ≠ 文件名，v0.9.32 P1）：不认领；按目录作业名记到该候选名下（与「放错目录」
                # 同类），汇总时并入 n_misplaced 并在 reason 里点名两边的名字
                mismatch_by_job.setdefault(job, []).append(rec["name_mismatch"])
                continue
            # 归属判定（label 与 geometry 共用 claim_scan_record；seed 子集过滤在认领时按登记行判断）：
            skip_ipsae_file = False
            if use_manifest:
                meta, claimed_via_path, skip = claim_scan_record(
                    sp, job=job, seed=int(rec["seed"]), job_map=job_map, reuse_by_path=reuse_by_path,
                    engine_key=engine_key, protocol=protocol, seeds=subset_seeds, superseded=superseded)
                if skip == "superseded":
                    # 被体检隔离的旧结果（v0.9.34 P1）：补跑结果回来之前不得顶替，计数留痕
                    n_superseded += 1
                    continue
                if skip == "foreign":
                    # 路径已登记在**其他引擎 / 协议**名下：按其登记行归属，本次评估跳过——
                    # 不顶替本轮尚未返回的新作业，也不稀释本轮读数
                    n_foreign += 1
                    continue
                if skip == "unseeded":
                    # 登记行缺 seed 字段（旧式清单）：seed 子集口径下无法确认文件属于所选 seed——
                    # 未经核验的内容不得认领。完整性影响由清单统计（unconfirmed_legacy）负责，
                    # 不依赖扫描是否遇到这些文件（文件缺失 / 不在读取范围同样计入）
                    continue
                if skip == "unselected":
                    continue  # 登记行 seed 不在本轮子集内：未选择、非缺失，不参与读数
                if meta is None:
                    misplaced_groups = [k for k in groups
                                        if k[1] == engine_key and k[2] == protocol
                                        and any(j == job for j in jobs_of.get(k, set()))]
                    if misplaced_groups:
                        # 作业名在清单里，但该 seed 不在（放错目录的结果）→ 不认领，记到该候选名下
                        misplaced[misplaced_groups[0]] = misplaced.get(misplaced_groups[0], 0) + 1
                    continue
                # 组键用清单行自己的协议：合并多协议清单时各协议的读数各归各组，不串
                key = (meta["id"], engine_key, meta["protocol"] or protocol,
                       meta["assembly"] or default_assembly, meta["base_fingerprint"])
                if meta["reused"]:
                    if not claimed_via_path:
                        # 经作业名 / seed 回退命中（而非按登记路径直接认领）：核对本行的登记路径——
                        # 命中别的批次 / 别的登记行时，文件不认领（同名同 seed 的其他登记路径拦不住混淆）
                        rp = file_key(meta["result_path"]) if isinstance(meta.get("result_path"), str) \
                            and meta["result_path"] else None
                        if rp != spk:
                            unregistered[key] = unregistered.get(key, 0) + 1
                            continue
                    check_reused_assets(rec, asset_map)
                    # 逐文件判定（v0.9.19 P1）：这一份登记没有 ipSAE 原料（旧格式缓存 / 只带 summary 的批次）
                    # → 只有这份文件不参与 ipSAE；同 seed 带原料的复跑 / 新结果照常计算
                    skip_ipsae_file = spk not in asset_map
                    if skip_ipsae_file:
                        ipsae_skip_notes.setdefault(key, {})[int(rec["seed"])] = \
                            ipsae_skip_notes.setdefault(key, {}).get(int(rec["seed"]), 0) + 1
                scanned.setdefault(key, set()).add(int(rec["seed"]))
            else:
                key = (job, engine_key, protocol, default_assembly, None)
            if report_ipsae:
                if not skip_ipsae_file:
                    if key[3] not in roles:
                        roles[key[3]] = _chain_roles(scn, key[3])
                    vals, iwhy = _ipsae_reading(rec, *roles[key[3]], variant=ipsae_variant)
                    if vals is None:
                        ipsae_bad.setdefault(key, {})[int(rec["seed"])] = iwhy or "unknown"
                    else:
                        ipsae_groups.setdefault(key, {}).setdefault(int(rec["seed"]), []).append(vals)
            v = rec.get(metric)
            try:
                fv = finite(v, metric)
            except ValueError:
                bad[key] = bad.get(key, 0) + 1
                continue
            groups.setdefault(key, {}).setdefault(int(rec["seed"]), []).append(fv)
            jobs_of.setdefault(key, set()).add(job)

    rows: List[Dict[str, Any]] = []
    for key in sorted(groups.keys() | bad.keys(), key=lambda k: tuple(str(x) for x in k)):
        cand, ekey, proto, asm, base_fp = key
        seed_readings = groups.get(key, {})
        per_seed = {s: _median(v) for s, v in seed_readings.items()}
        vals = [v for v in per_seed.values() if v is not None]
        n_readings = sum(len(v) for v in seed_readings.values())
        n_bad = bad.get(key, 0)
        n_misplaced = misplaced.get(key, 0)
        mm_here = [m for j, lst in mismatch_by_job.items() if j in jobs_of.get(key, set()) for m in lst]
        n_mismatch = len(mm_here)
        n_misplaced += n_mismatch
        expected_seeds = expected.get(key, set())
        missing_files = sorted(expected_seeds - scanned.get(key, set()))       # 连结果文件都没有
        incomplete_seeds = sorted(expected_seeds - set(per_seed))              # 缺文件或读数非有限
        n_unregistered = unregistered.get(key, 0)
        n_unconfirmed = len(unconfirmed_legacy.get(key, set()))
        notes = (f"；{n_bad} 条非有限读数被拒" if n_bad else "") + \
                (f"；{n_misplaced} 份结果 seed 与清单不符（放错目录，已忽略）" if n_misplaced else "") + \
                (f"；其中 {n_mismatch} 份作业名错配（目录作业名 ≠ summary 文件名，放错目录 / 重跑后缀，已忽略；"
                 f"前 3 项: {[(m['dir_job'], m['file_job']) for m in mm_here[:3]]}）" if n_mismatch else "") + \
                (f"；{n_unregistered} 份同名同 seed 但未登记的结果文件被忽略（历史复用只认清单登记过的文件）"
                 if n_unregistered else "") + \
                (f"；{n_foreign} 份其他引擎 / 协议的已登记结果被跳过（按其登记行归属，不参与本次评估）"
                 if n_foreign else "") + \
                (f"；{n_superseded} 份已被体检隔离的旧结果未纳入（补跑前的登记；补跑结果回来前不得顶替）"
                 if n_superseded else "") + \
                (f"；{n_unconfirmed} 条旧式登记（清单行缺 seed 字段）的计划记录未经新版记录确认"
                 f"（对应文件缺失或未纳入读取范围同样计入）——该候选不判批次完整，S1 晋级列留空；"
                 f"重新 cache 登记生成带 seed 的评估清单后可恢复"
                 if n_unconfirmed else "")
        # seed 子集（v0.9.23 P2）：区分「本轮未选择」与「已选择但未返回」；完整批次仍要求齐 seed
        full_exp = full_expected.get(key, set())
        subset_active = allowed is not None and bool(full_exp) and expected_seeds != full_exp
        if subset_active:
            unselected = sorted(full_exp - expected_seeds)
            notes += (f"；本轮仅评估 seed 子集 {sorted(expected_seeds)}（完整批次 {len(full_exp)} seed，"
                      f"其余 {len(unselected)} 个未选择、非缺失）")
        ip_readings = ipsae_groups.get(key, {})
        ip_bad = ipsae_bad.get(key, {})
        var_col = {"max": "ipsae_max", "asym": "ipsae_asym", "min": "ipsae_min"}[ipsae_variant]
        n_ip_seeds = len({s for s, v in ip_readings.items()
                          if any(r.get(var_col) is not None for r in v)})
        # 逐文件跳过的旧登记结果分流（v0.9.19 P1）：seed 有已核验读数 → 只注明（部分参与）；
        # 整个 seed 没有任何可算读数 → 按缺原料处理（INCOMPLETE / 覆盖下限照常生效）
        skip_notes = ipsae_skip_notes.get(key, {})
        partial_skips = sorted(s for s in skip_notes
                               if any(r.get(var_col) is not None for r in ip_readings.get(s, [])))
        for s in skip_notes:
            if not any(r.get(var_col) is not None for r in ip_readings.get(s, [])):
                ip_bad.setdefault(s, "no_registered_assets（旧缓存只登记 summary，未经核验的 PAE/结构不参与 "
                                     "ipSAE；重新 cache 登记后即可参与）")
        med_ip = _ipsae_medians(ip_readings, ipsae_variant) if n_ip_seeds else None
        med_ip_txt = round(med_ip, 6) if med_ip is not None else None
        # 全部口径的中位（复核表用：max / asym / min 并排；口径名写进列名，min-max 差值在导出侧可算）
        med_by_var = {v: _ipsae_medians(ip_readings, v) for v in ("max", "asym", "min")}
        ip_cols = {"median_ipsae": med_ip_txt, "ipsae_variant": ipsae_variant,
                   "median_ipsae_max": (round(med_by_var["max"], 6) if med_by_var["max"] is not None else None),
                   "median_ipsae_asym": (round(med_by_var["asym"], 6) if med_by_var["asym"] is not None else None),
                   "median_ipsae_min": (round(med_by_var["min"], 6) if med_by_var["min"] is not None else None),
                   "n_ipsae_seeds": n_ip_seeds,
                   "ipsae_missing_seeds": _seeds_text(ip_bad)}
        # 门线按本行所属体系解析：二元与三元复合物的 ipSAE 分布不同，不能互套
        i_d, i_r = _lines_for(asm)
        axis_on = i_d is not None or i_r is not None
        row: Dict[str, Any] = {"candidate": cand, "engine_key": ekey, "protocol": proto, "assembly": asm,
                               "base_fingerprint": base_fp, "n_seeds": len(vals),
                               "n_expected_seeds": len(expected_seeds) or None,
                               "n_readings": n_readings, "n_bad_readings": n_bad,
                               "n_misplaced": n_misplaced, "n_unregistered": n_unregistered,
                               # 未确认的旧式登记条数（v0.9.34 P3：文档提到的 n_unconfirmed 此前只在 reason 里，
                               # 现在同时进导出表，下游不必解析文本）
                               "n_unconfirmed": n_unconfirmed,
                               "missing_seeds": _seeds_text(missing_files),
                               # 否决策略随**每一行**输出（含 PENDING / INCOMPLETE 行）：summarize 从行里读策略，
                               # 只在终判分支写会让未判行的缺字段被当成默认 drop、汇总出两种策略
                               "s1_ipsae_veto_policy": ipsae_veto,
                               # 逐行否决决定（v0.9.32 P2）：终判分支按生效策略填 True / False；未评估留空——
                               # 导出表凭这两列就能还原当次决定，不必回查 CLI 输出
                               "s1_ipsae_vetoed": None,
                               "manifest_verified": bool(requests),
                               "jobs": ";".join(sorted(jobs_of.get(key, set())))}
        if not vals:
            reason = NO_RESULT if (n_readings == 0 and base_fp is not None) else "无非有限读数"
            if missing_files:
                reason += f"；缺 seed {missing_files}（已排期未返回）"
            row.update({**ip_cols, "median_iptm": None, "s05_iptm": None, "ipsae": None, "s05": INCOMPLETE,
                        "s1_in_pool": None, "s1_axis2_highconf": None, "s1_ipsae": None, "status": INCOMPLETE,
                        "reason": reason + notes})
        else:
            med = R.median_of_seed_medians(seed_readings)
            gates = {"s1_in_pool": (med >= floor) if floor is not None else None,
                     "s1_axis2_highconf": (med >= axis2) if axis2 is not None else None,
                     "s1_ipsae": None}  # 终判分支按 ipSAE 轴三态填（形态 A：S1 第三列）
            # PENDING / INCOMPLETE 不给 S1 晋级信号：下游若只筛 s1_* 列，不能提前推进未完成/无法判定的候选
            no_gates = {"s1_in_pool": None, "s1_axis2_highconf": None, "s1_ipsae": None}
            if subset_active:
                # seed 子集（v0.9.23 P2）：完整批次的晋级判定须覆盖全部计划 seed——子集评估保留
                # s05 标签（便于小规模分诊），但 S1 晋级列留空，不会凭 2/5 的子集把候选推进 S1
                gates = dict(no_gates)
            elif n_unconfirmed:
                # 混入旧式登记（v0.9.25 P1）：候选仍有未经新版确认的计划记录（3 条带 seed + 2 条旧
                # 记录 ≠ 完整 5/5；旧文件缺失 / 不在读取范围同样算未确认）——按已核验读数判 s05
                # 标签，但晋级列留空，不得凭部分齐全发 S1 信号
                gates = dict(no_gates)
            if incomplete_seeds and len(expected_seeds) > 1:
                if missing_files:
                    # 排了多个 seed 只回来一部分：补跑未齐，不下结论（首轮单 seed 分诊不走此分支）
                    row.update({**ip_cols, "median_iptm": round(med, 6), "s05_iptm": None, "ipsae": None,
                                "s05": PENDING, **no_gates, "status": PENDING,
                                "reason": f"缺 seed {missing_files}（已排期未返回，补跑未齐，不下结论）" + notes})
                else:
                    row.update({**ip_cols, "median_iptm": round(med, 6), "s05_iptm": None, "ipsae": None,
                                "s05": INCOMPLETE, **no_gates, "status": INCOMPLETE,
                                "reason": f"seed {incomplete_seeds} 有结果但读数非有限数，无法判定" + notes})
            elif axis_on and med_ip is None:
                # 启用了 ipSAE 轴却没有任何可计算的读数（典型：引擎没开 PAE 输出）→ 不下结论，不静默放行
                why = "；".join(sorted(set(ip_bad.values()))) or "引擎未输出 full_data PAE"
                row.update({**ip_cols, "median_iptm": round(med, 6), "s05_iptm": None, "ipsae": None,
                            **no_gates, "s05": INCOMPLETE, "status": INCOMPLETE,
                            "reason": f"ipSAE 轴已启用但没有任何可计算的读数（{why}），不下结论" + notes})
            elif axis_on and n_ip_seeds < _ipsae_coverage_floor(ipsae_min_coverage, expected_seeds, len(vals)):
                # PAE 覆盖下限（v0.9.16）：可判 ipSAE 的 seed 占比不足 → INCOMPLETE（不是带着少数 seed 的 PASS；
                # S1 晋级列同样为空，只读晋级列的下游不会漏掉覆盖不足信号）
                row.update({**ip_cols, "median_iptm": round(med, 6), "s05_iptm": None, "ipsae": None,
                            **no_gates, "s05": INCOMPLETE, "status": INCOMPLETE,
                            "reason": f"ipSAE 覆盖不足：可判 seed {n_ip_seeds}"
                                      f"/{len(expected_seeds) or len(vals)}（下限 {ipsae_min_coverage:.0%}），"
                                      "不下结论；缺 PAE 的 seed 须带开关重跑" + notes})
            else:
                iptm_state = "DROP" if med < d_line else ("REVIEW" if med < r_line else "PASS")
                ip_state = None
                if axis_on:
                    ip_state = "DROP" if (i_d is not None and med_ip < i_d) else (
                        "REVIEW" if (i_r is not None and med_ip < i_r) else "PASS")
                    # S1 第三列（v0.9.29 形态 A）：复用本引擎 × 体系的 ipSAE 线判三态。
                    # 只在 S1 被评估（阈值表带 s1_pool_floor / s1_axis2_highconf 任一门）时输出——
                    # 与「阈值表不含 S1 门则 s1_* 为空」的既有口径一致。
                    # 三列同一口径（v0.9.31 P1）：seed 子集 / 未确认旧登记已把前两列清空，第三列同样留空——
                    # 否则下游只筛 s1_ipsae 会把未确认完整的候选当成晋级信号。
                    # 晋级口径 = s1_in_pool 且 s1_axis2_highconf 且 s1_ipsae 未被策略否决
                    if not (subset_active or n_unconfirmed) and (floor is not None or axis2 is not None):
                        gates["s1_ipsae"] = ip_state
                state = _worse(iptm_state, ip_state)
                reason = "seed 数 <3，标签不可靠" if len(vals) < 3 else ""
                if ip_state in ("DROP", "REVIEW") and _AXIS_RANK[ip_state] < _AXIS_RANK[iptm_state]:
                    line, name = (i_d, "弃置线") if ip_state == "DROP" else (i_r, "复核线")
                    reason += (f"{'；' if reason else ''}ipSAE {med_ip_txt} 低于{name} {line}"
                               f"（任一轴越线即降级；ipTM 轴 {iptm_state}）")
                if axis_on and ip_bad:
                    reason += (f"{'；' if reason else ''}ipSAE 缺 seed {sorted(ip_bad)} 的读数"
                               f"（{'；'.join(sorted(set(ip_bad.values())))}），按其余 {n_ip_seeds} 个 seed 判定")
                    if n_ip_seeds < 3:
                        reason += "；ipSAE 可判 seed 数 <3"
                if axis_on and partial_skips:
                    reason += (f"{'；' if reason else ''}ipSAE：seed {partial_skips} 有旧登记（登记时无 PAE/结构）"
                               f"的复跑结果未参与，按已核验读数判定")
                low = len(vals) < 3 or (axis_on and n_ip_seeds < 3)
                row.update({**ip_cols, "median_iptm": round(med, 6), "s05_iptm": iptm_state, "ipsae": ip_state,
                            "s05": state, **gates,
                            "status": "LOW_SEEDS" if low else "OK",
                            "reason": reason + notes})
                # 逐行否决决定（v0.9.32 P2）：s1_ipsae 有值才判；留空 = 未评估，不与「明确未否决」混淆
                if gates.get("s1_ipsae") is not None:
                    row["s1_ipsae_vetoed"] = _s1_ipsae_vetoed(gates["s1_ipsae"], ipsae_veto)
        rows.append(row)
    if csv_path:
        _write_csv(csv_path, rows)
    return rows


def _sort_key(r: Dict[str, Any]) -> Tuple[int, float]:
    return (1, 0.0) if r["median_iptm"] is None else (0, -r["median_iptm"])


def _write_csv(path: str, rows: List[Dict[str, Any]]) -> None:
    """即使本轮无行也写表头：旧 CSV 会被覆盖，不会被当成本轮产物。"""
    fields = ["candidate", "base_fingerprint", "engine_key", "protocol", "assembly", "n_seeds",
              "n_expected_seeds", "n_readings", "n_bad_readings", "n_misplaced", "n_unregistered", "n_unconfirmed",
              "missing_seeds",
              "median_iptm", "median_ipsae", "ipsae_variant", "median_ipsae_max", "median_ipsae_asym",
              "median_ipsae_min", "s05_iptm", "ipsae", "n_ipsae_seeds", "ipsae_missing_seeds",
              "s05", "s1_in_pool", "s1_axis2_highconf", "s1_ipsae",
              "s1_ipsae_veto_policy", "s1_ipsae_vetoed", "manifest_verified",
              "status", "reason", "jobs"]
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(sorted(rows, key=_sort_key))


def _s1_ipsae_vetoed(state: Optional[str], policy: str) -> bool:
    """S1 晋级的 ipSAE 否决判定（v0.9.30）：drop = 仅弃置级；review = 弃置级 + 复核级；off = 不否决。"""
    if state == "DROP":
        return policy in ("drop", "review")
    if state == "REVIEW":
        return policy == "review"
    return False


def summarize_labels(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    import collections
    c = collections.Counter(r["s05"] for r in rows)
    low = [r["candidate"] for r in rows if r["s05"] not in (INCOMPLETE, PENDING) and r["n_seeds"] < 3]
    incomplete = [r["candidate"] for r in rows if r["s05"] == INCOMPLETE]
    pending = [r["candidate"] for r in rows if r["s05"] == PENDING]
    no_result = [r["candidate"] for r in rows if NO_RESULT in (r.get("reason") or "")]
    misplaced = [r["candidate"] for r in rows if r.get("n_misplaced")]
    unregistered = [r["candidate"] for r in rows if r.get("n_unregistered")]
    # 只报告模式（轴未启用）下缺 PAE 是预期情形，不算告警；只有 ipSAE 轴给出了判定又缺了部分 seed 才提示
    ip_missing = [r["candidate"] for r in rows
                  if r.get("ipsae") is not None and r.get("ipsae_missing_seeds", "-") != "-"]
    ip_down = [r["candidate"] for r in rows
               if r.get("ipsae") in ("DROP", "REVIEW")
               and _AXIS_RANK[r["ipsae"]] < _AXIS_RANK.get(r.get("s05_iptm"), len(_AXIS_RANK))]
    # S1 ipSAE 否决记录（v0.9.30）：veto = 按生效策略被否决的候选；review = s1_ipsae 非 PASS 但未被否决
    # 的候选（review 策略下的复核级、或 off 策略下的全部非 PASS）——无论策略如何都留痕，供实验优先排序。
    # 策略由 label() 写进每行（rows 不带场景对象）；缺字段的旧行按默认 drop。
    # 「新增淘汰」单列（v0.9.31）：veto 里只有**前两列原本都过门**的才算 ipSAE 带来的新增淘汰——
    # 前两列本就失败 / 留空的 DROP 不在此列，不得把「本来就不过」算成 ipSAE 的功劳或代价。
    # 多版本候选带版本标识（candidate@指纹前 8 位），同一候选的不同输入版本不混为一个名字
    versions: Dict[str, set] = collections.defaultdict(set)
    for r in rows:
        if r.get("base_fingerprint"):
            versions[r["candidate"]].add(r["base_fingerprint"])

    def _tag(r: Dict[str, Any]) -> str:
        fp = r.get("base_fingerprint")
        return f"{r['candidate']}@{fp[:8]}" if fp and len(versions[r["candidate"]]) > 1 else r["candidate"]

    s1_veto, s1_newly, s1_ip_review = [], [], []
    policies = {r.get("s1_ipsae_veto_policy") or "drop" for r in rows}
    for r in rows:
        if _s1_ipsae_vetoed(r.get("s1_ipsae"), r.get("s1_ipsae_veto_policy") or "drop"):
            s1_veto.append(_tag(r))
            if r.get("s1_in_pool") is True and r.get("s1_axis2_highconf") is True:
                s1_newly.append(_tag(r))
        elif r.get("s1_ipsae") in ("DROP", "REVIEW"):
            s1_ip_review.append(_tag(r))
    multi = {cand: sorted(v) for cand, v in versions.items() if len(v) > 1}
    return {"n": len(rows), "DROP": c["DROP"], "REVIEW": c["REVIEW"], "PASS": c["PASS"],
            "PENDING": c[PENDING], "INCOMPLETE": c[INCOMPLETE],
            "low_seed_jobs": low, "incomplete_jobs": incomplete, "pending_jobs": pending,
            "no_result_jobs": no_result, "misplaced_jobs": misplaced, "unregistered_jobs": unregistered,
            "ipsae_missing_jobs": ip_missing, "ipsae_downgraded": ip_down,
            "s1_ipsae_veto": s1_veto, "s1_ipsae_newly_vetoed": s1_newly, "s1_ipsae_review": s1_ip_review,
            "s1_ipsae_veto_policy": sorted(policies)[0] if len(policies) == 1 else sorted(policies),
            "multi_version_candidates": multi}
