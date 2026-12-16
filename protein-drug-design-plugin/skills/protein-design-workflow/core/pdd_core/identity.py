"""预测输入身份与缓存登记。只复用完整输入、引擎和 seed 均匹配的结果。"""
from __future__ import annotations

import copy
import glob
import hashlib
import json
import os
import re
from functools import lru_cache
from typing import Any, Dict, Iterable, List, Optional, Tuple

from . import results as R
from .scenario import Scenario

FORMAT_VERSION = 2  # v2: MSA 以正文哈希进入身份（内联/路径同内容同身份）；v1 缓存行不再匹配
_MSA_FIELDS = {"unpaired": ("unpairedMsaPath", "unpairedMsa"),
               "paired": ("pairedMsaPath", "pairedMsa")}


@lru_cache(maxsize=None)
def _file_sha256(path: str, mtime_ns: int, size: int) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def file_sha256(path: str) -> str:
    stat = os.stat(path)
    return _file_sha256(path, stat.st_mtime_ns, stat.st_size)


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _hash(obj: Any) -> str:
    return hashlib.sha256(_canonical(obj).encode()).hexdigest()


def normalized_payload(job: Dict[str, Any], engine: Dict[str, Any]) -> Dict[str, Any]:
    """去掉改名和 seed 等非科学身份；MSA 用**正文**哈希表示，内联与路径只是同一内容的两种封装。

    三种状态进入身份：字段缺省（引擎自动生成 MSA）、空串（无外部 MSA）、有内容（按正文哈希）。
    """
    out = copy.deepcopy(job)
    out.pop("name", None)
    out.pop("_meta", None)
    out.pop("seed", None)
    out.pop("modelSeeds", None)
    out["dialect"] = out.get("dialect", engine["dialect"])
    out["version"] = out.get("version", engine.get("version", 1))
    for chain in out.get("sequences", []):
        body = chain.get("proteinChain", chain.get("protein", {}))
        if isinstance(body.get("id"), str):
            body["id"] = [body["id"]]
        if isinstance(body.get("id"), list):
            body["id"] = sorted(body["id"])
        body["count"] = body.get("count", 1)
        msa: Dict[str, str] = {}
        for kind, (path_key, inline_key) in _MSA_FIELDS.items():
            path_val, inline_val = body.get(path_key), body.get(inline_key)
            if path_val and inline_val:
                raise ValueError(f"同一链同时给出 {path_key} 与 {inline_key}，只能保留一种 MSA 封装")
            if path_val:
                path = os.path.abspath(os.path.expanduser(path_val))
                if not os.path.isfile(path):
                    raise FileNotFoundError(f"缓存身份所需 MSA 不存在: {path}")
                msa[kind] = file_sha256(path)
            elif inline_val:
                msa[kind] = hashlib.sha256(inline_val.encode("utf-8")).hexdigest()
            elif path_val is not None or inline_val is not None:
                msa[kind] = ""  # 显式空串 = 无外部 MSA
            body.pop(path_key, None)
            body.pop(inline_key, None)
        if msa:
            body["msa"] = msa
    return out


def fingerprint_body(scn: Scenario, job: Dict[str, Any], engine_key: str, protocol: str) -> Dict[str, Any]:
    """不带 seed 的身份正文（基础指纹 = 其哈希；带 seed 指纹 = 正文 + seed 的哈希）。

    payload 已去掉 seed / modelSeeds，所以同一输入的全部 seed 共用一个基础指纹——调度端据此**只规范化
    一次**输入（MSA 等大文件只读一次），再逐 seed 重算预期指纹。
    """
    engine = scn.engine(engine_key)
    p = scn.protocol(protocol)
    return {
        "format_version": FORMAT_VERSION,
        "scenario": scn.data["id"],
        "engine": {"name": engine["name"], "dialect": engine["dialect"],
                   "version": engine.get("version", 1), "top_level": engine.get("top_level", "list"),
                   "msa_mode": engine.get("msa_mode", "unpaired")},
        "engine_key": engine_key, "execution_options": engine.get("options", {}),
        "protocol": {"name": protocol, "assembly": p.get("assembly", "binary"),
                     "samples": scn.protocol_samples(protocol)},
        "payload": normalized_payload(job, engine),
    }


def fingerprints(scn: Scenario, job: Dict[str, Any], engine_key: str, protocol: str,
                 seed: int) -> Dict[str, str]:
    base = fingerprint_body(scn, job, engine_key, protocol)
    return {"base_fingerprint": _hash(base), "fingerprint": _hash({**base, "seed": int(seed)})}


def fingerprints_for_seeds(scn: Scenario, job: Dict[str, Any], engine_key: str, protocol: str,
                           seeds: Iterable[int]) -> Dict[str, str]:
    """{seed: 带 seed 指纹}——输入只规范化一次（v0.9.39 P1-§3）。

    调度端用**当前候选的输入**逐 seed 重算预期指纹，只接受登记指纹一致的缓存记录：一条缓存的基础指纹
    被改成另一候选的、而带 seed 指纹 / 作业名 / 结果路径仍属于原候选时，仅按基础指纹取历史结果会把
    别人的结果计入本候选（B 由 PENDING 4/5 变 OK / PASS 5/5，且随缓存顺序翻转）。
    """
    base = fingerprint_body(scn, job, engine_key, protocol)
    return {str(int(sd)): _hash({**base, "seed": int(sd)}) for sd in seeds}


def iter_input_jobs(path: str) -> Iterable[Dict[str, Any]]:
    with open(path, encoding="utf-8") as fh:
        payload = json.load(fh)
    jobs = payload if isinstance(payload, list) else [payload]
    for job in jobs:
        if not isinstance(job, dict) or not job.get("name"):
            raise ValueError(f"输入缺少 job.name: {path}")
        yield job


def input_seeds(job: Dict[str, Any]) -> List[int]:
    raw = job.get("modelSeeds", job.get("seed"))
    if raw is None:
        raise ValueError(f"输入缺少 seed/modelSeeds: {job.get('name')}")
    seeds = raw if isinstance(raw, list) else [raw]
    if not seeds or len(set(seeds)) != len(seeds):
        raise ValueError(f"输入 seeds 为空或重复: {job.get('name')}")
    return [int(s) for s in seeds]


def _input_records(scn: Scenario, engine_key: str, protocol: str,
                   inputs_glob: Optional[str], requests: Optional[List[str]]) -> List[Dict[str, Any]]:
    """把输入 json 展开为 (job_name, seed) → 指纹 的记录；同名同 seed 不允许对应多个输入指纹。

    双引擎清单（一次 schedule 同时产出 Mol-1 与 OpenDDE 作业）分别登记时，只处理**本次引擎与协议**的
    清单行，指纹必须用该作业自己的引擎重算；用当前引擎重算另一引擎作业的指纹必然不匹配，会误报
    「输入在计划后已改变」。
    """
    jobs: List[Dict[str, Any]] = []
    recorded: Dict[tuple, str] = {}
    matched_rows = 0
    if requests:
        for manifest in requests:
            base = os.path.dirname(os.path.abspath(manifest))
            with open(manifest, encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    req = json.loads(line)
                    if req.get("engine_key") not in (None, engine_key):
                        continue
                    if req.get("protocol") not in (None, protocol):
                        continue
                    matched_rows += 1
                    path = req.get("input")
                    if not path:
                        raise ValueError(
                            f"清单行 {req.get('job_name')!r} 没有 input（历史复用作业，来自 evaluation.jsonl）："
                            "cache --requests 只接受提交清单 requests.jsonl；评估清单请传给 label / geometry")
                    if not os.path.isabs(path):
                        path = os.path.join(base, path)
                    jobs.extend(iter_input_jobs(path))
                    if req.get("fingerprint") and req.get("seed") is not None:
                        recorded[(req.get("job_name"), int(req["seed"]))] = req["fingerprint"]
        if not matched_rows:
            raise ValueError(f"请求清单中没有引擎 {engine_key!r} / 协议 {protocol!r} 的作业，无可登记项")
    else:
        for path in sorted(glob.glob(os.path.expanduser(inputs_glob or ""), recursive=True)):
            if os.path.isfile(path):
                jobs.extend(iter_input_jobs(path))
    out = []
    by_key: Dict[tuple, Dict[str, Any]] = {}
    for job in jobs:
        for seed in input_seeds(job):
            ids = fingerprints(scn, job, engine_key, protocol, seed)
            key = (job["name"], seed)
            if recorded:
                want = recorded.get(key)
                if want is None:
                    raise ValueError(f"输入 job/seed 不在请求清单中，拒绝登记: {key}")
                if want != ids["fingerprint"]:
                    raise ValueError(f"输入文件在计划后已改变（job/seed/序列/MSA/选项不符），"
                                     f"拒绝把旧结果登记给新输入: {key}")
            rec = {**ids, "schema_version": 1, "format_version": FORMAT_VERSION,
                   "scenario": scn.data["id"], "engine_key": engine_key, "protocol": protocol,
                   "job_name": job["name"], "seed": seed}
            prev = by_key.get(key)
            if prev is not None and prev["fingerprint"] != rec["fingerprint"]:
                raise ValueError(f"同名同 seed 对应多个不同输入指纹，拒绝登记: {key}；"
                                 "请改用 --requests（计划带指纹）或让作业名携带输入指纹短标识")
            if prev is None:
                by_key[key] = rec
                out.append(rec)
    return out


def finite(value: Any, what: str) -> float:
    """读数必须是有限数值：bool / None / 字符串 / NaN / inf 一律拒绝。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{what} 不是数值: {value!r}")
    v = float(value)
    if v != v or v in (float("inf"), float("-inf")):
        raise ValueError(f"{what} 不是有限数值: {value!r}")
    return v


def full_data_problem(path: str) -> Optional[str]:
    """full_data 完整性：None = 有效；否则给出原因。**验收与登记共用**（v0.9.32 P1-b）。

    ① JSON 可解析且顶层是映射；② `pae` / `token_pair_pae` 是非空、行列一致、**全元素有限数值**的方阵
    （v0.9.17 / v0.9.18：只查存在会放行 `{}` / 截断；只查行首会漏掉内部的字符串 / NaN）；
    ③ `atom_plddt` / `atom_plddts` **若提供**必须是一维有限数值列表——官方 ipsae.py 逐原子读取，
    类型错误或截短在打标时才炸（修复前 accept_check 把非列表记成 None、长度检查被跳过，坏文件一路进缓存复用）。
    字段缺失是合法布局（部分引擎不输出 pLDDT 数组），不算问题。
    """
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return "JSON 不可解析"
    if not isinstance(data, dict):
        return "顶层不是 JSON 对象"
    mat = data.get("pae")
    if not isinstance(mat, list):
        mat = data.get("token_pair_pae")
    if not isinstance(mat, list) or not mat:
        return "缺 pae / token_pair_pae 或为空"
    n = len(mat)
    for row in mat:
        if not isinstance(row, list) or len(row) != n:
            return f"PAE 不是方阵（首行 {len(row) if isinstance(row, list) else type(row).__name__}，共 {n} 行）"
        for v in row:
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                return "PAE 含非数值元素"
            if v != v or v in (float("inf"), float("-inf")):
                return "PAE 含非有限数值"
    plddt = data.get("atom_plddts")
    if plddt is None:
        plddt = data.get("atom_plddt")
    if plddt is not None:
        if not isinstance(plddt, list):
            return f"atom_plddt 类型错误（{type(plddt).__name__}，应为数值列表）"
        for v in plddt:
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (float("inf"), float("-inf")):
                return "atom_plddt 含非有限数值"
    return None


def _pae_matrix_ok(path: str) -> bool:
    """full_data PAE 有效性（向后兼容入口）：有效 = 完整校验通过。"""
    return full_data_problem(path) is None


def register(scn: Scenario, out_dir: str, *, engine_key: str, protocol: str,
             results_glob: str, inputs_glob: Optional[str] = None,
             requests: Optional[List[str]] = None) -> Dict[str, Any]:
    """登记输入与结果可一一对应的作业；缺结果/重复结果均不静默猜测。

    归属规则: 一份结果文件只能登记给一个输入指纹；同名同 seed 的结果只能对应一个输入。
    """
    if bool(inputs_glob) == bool(requests):
        raise ValueError("cache 必须且只能提供 --inputs-glob 或 --requests 之一")
    engine = scn.engine(engine_key)
    # PAE 政策：引擎声明 pae_required_min_seeds 且协议 seed 数达到阈值 → 登记前核验每份结果都带 full_data PAE
    #（ipSAE 第二轴的原料）。缺 PAE 的结果不登记——带着开关重跑后才收。
    pae_min = engine.get("pae_required_min_seeds")
    proto_seeds = scn.protocol_seeds(protocol) or []
    pae_required = bool(pae_min) and len(proto_seeds) >= int(pae_min)
    pae_flag = engine.get("pae_run_flag") or "--need_atom_confidence true"
    pae_missing: List[str] = []
    corrupt_fd: List[tuple] = []   # 配对了 full_data 却不有效的文件（v0.9.32 P1-b）：不登记并报错
    # ipSAE 门已启用的引擎 × 体系：登记时把 PAE 与结构一并登记（路径 + sha），复用时逐文件核验
    from .labeling import ipsae_lines
    ipsae_on = any(v is not None for v in ipsae_lines(
        scn, {}, engine_key=engine_key,
        assembly=scn.protocol(protocol).get("assembly", "binary")))
    ipsae_missing: List[str] = []
    requests_in = _input_records(scn, engine_key, protocol, inputs_glob, requests)
    scanned = R.scan_records(results_glob, engine, sample=0)
    # 作业名错配（目录 ≠ 文件名，v0.9.32 P1）：这类文件可能是重跑后缀 / 合并目录 / 拷错位置的结果，
    # **不登记进缓存**，只记下两边的名字供排查
    name_mismatch = [r["name_mismatch"] for r in scanned if r.get("name_mismatch")]
    scanned = [r for r in scanned if not r.get("name_mismatch")]
    by_key: Dict[tuple, Dict[str, Any]] = {}
    for rec in scanned:
        if "iptm" not in rec:
            continue
        # 路径先规范化：同一结果以相对/绝对两种形式出现时必须视为同一份文件
        sp = os.path.abspath(os.path.expanduser(rec["summary_path"]))
        key = (rec["job"], int(rec["seed"]))
        if key in by_key and by_key[key]["summary_path"] != sp:
            raise ValueError(f"同名同 seed 有多个结果，拒绝猜测: {key}")
        by_key[key] = {**rec, "summary_path": sp}
    rows, missing = [], []
    seen = set()
    claimed: Dict[str, str] = {}
    for req in requests_in:
        key = (req["job_name"], req["seed"])
        rec = by_key.get(key)
        if rec is None:
            missing.append({"job_name": key[0], "seed": key[1]})
            continue
        pair = (req["fingerprint"], rec["summary_path"])
        if pair in seen:
            continue
        owner = claimed.get(rec["summary_path"])
        if owner is not None and owner != req["fingerprint"]:
            raise ValueError(f"同一份结果 {rec['summary_path']} 不能登记给两个输入指纹"
                             f"（{owner[:12]}… 与 {req['fingerprint'][:12]}…），拒绝登记")
        claimed[rec["summary_path"]] = req["fingerprint"]
        seen.add(pair)
        # PAE 可用性核验（v0.9.32 P1-b）：**只要配对了 full_data 文件就必须有效**——不管政策是否要求 PAE。
        # 缺文件在「不要求 PAE」时合法；文件在却损坏（JSON / 非方阵 / atom_plddt 类型错）一律不登记并报错，
        # 否则坏文件会登记成功、下一轮全量复用，直到打标才 INCOMPLETE（修复前）。
        fd = rec.get("full_data") or R.full_data_path(rec["summary_path"], engine, rec.get("sample"))
        fd_problem = full_data_problem(fd) if fd is not None else None
        if fd is not None and fd_problem is not None:
            corrupt_fd.append((fd, fd_problem))
        fd_ok = fd is not None and fd_problem is None
        st = rec.get("structure")
        if pae_required and not fd_ok:
            pae_missing.append(rec["summary_path"])
            if requests:
                continue  # 提交清单模式：缺 PAE / PAE 无效不登记（随后整体拒绝并要求带开关重跑）；
                          # inputs_glob 模式登记但计数告警（历史结果无法事后补算）
        if ipsae_on and (not fd_ok or st is None):
            # ipSAE 门已启用的引擎 × 体系：可用 PAE 与结构缺一不可——该 seed 不进缓存（带原料重跑后再登记）
            ipsae_missing.append(f"{key[0]} seed {key[1]}（{'缺可用 PAE' if not fd_ok else '缺结构文件'}）")
            continue
        rows.append({**req, "iptm": finite(rec["iptm"], f"结果 iptm（{key}）"),
                     "result_path": rec["summary_path"],
                     "result_sha256": file_sha256(rec["summary_path"]),
                     **({"pae_path": fd, "pae_sha256": file_sha256(fd),
                         "structure_path": st, "structure_sha256": file_sha256(st)} if fd_ok and st else {})})
    if corrupt_fd and requests:
        raise ValueError(f"配对的 full_data 文件无效，拒绝登记（{len(corrupt_fd)} 份，前 3 项: "
                         f"{[(os.path.basename(p), why) for p, why in corrupt_fd[:3]]}）——"
                         "PAE 必须是全元素有限数值的有效方阵、atom_plddt 必须是数值列表；"
                         "损坏的文件会一路复用，直到打标才 INCOMPLETE；确认运行端输出后重跑对应作业")
    if ipsae_on and ipsae_missing:
        raise ValueError(f"ipSAE 原料不完整：引擎 {engine_key!r} 协议 {protocol!r} 的 ipSAE 门已启用，"
                         f"以下 {len(ipsae_missing)} 份结果缺可用 PAE 或结构文件，拒绝登记（前 3 项: "
                         f"{ipsae_missing[:3]}）。ipSAE 复用必须连同 PAE 与结构一起登记核验，"
                         "否则改写 PAE 即可静默操纵复用读数（PASS ↔ DROP）")
    if pae_required and pae_missing and requests:
        raise ValueError(
            f"PAE 政策：引擎 {engine_key!r} 协议 {protocol!r} 共 {len(proto_seeds)} seeds"
            f"（≥ 引擎声明的 pae_required_min_seeds={pae_min}），运行必须带 {pae_flag}；"
            f"以下 {len(pae_missing)} 份结果没有可用的 full_data PAE（缺失、JSON 损坏或不是有效方阵），"
            f"拒绝登记（前 3 份: {pae_missing[:3]}）。"
            "请带该开关重跑这些作业后再登记——已有结果无法事后补算 PAE")
    os.makedirs(out_dir, exist_ok=True)
    cache_path = os.path.join(out_dir, "cache.jsonl")
    with open(cache_path, "w", encoding="utf-8") as fh:
        for row in sorted(rows, key=lambda r: r["fingerprint"]):
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    info = {"inputs": len(requests_in), "results": len(scanned), "registered": len(rows),
            "missing": missing, "cache": cache_path, "mode": "requests" if requests else "inputs_glob"}
    if name_mismatch:
        # 明确报告两边的名字（v0.9.32 P1）：错配文件不进缓存，历史批次若用过重跑后缀 / 合并目录先核对这一项
        info["name_mismatch"] = name_mismatch
        info["name_mismatch_note"] = ("以下文件的目录作业名与 summary 文件名不一致（重跑后缀 / 合并目录 / 拷错位置），"
                                      "已跳过、未登记；核对目录与文件名是否对应同一作业后再重登")
    if pae_required:
        if not pae_missing:
            info["pae_check"] = (f"通过：协议 {protocol} 共 {len(proto_seeds)} seeds（≥ {pae_min}），"
                                 "登记的结果都带可用的 full_data PAE（JSON 可解析且为有效方阵）")
        else:
            info["pae_missing_n"] = len(pae_missing)
            info["pae_check"] = (f"{len(pae_missing)} 份结果没有可用的 full_data PAE（缺失、JSON 损坏或不是"
                                 f"有效方阵；引擎声明 pae_required_min_seeds={pae_min}，运行须带 {pae_flag}）")
            if not requests:
                info["pae_missing_examples"] = pae_missing[:5]
                info["pae_check"] += "；inputs_glob 模式不拒绝（历史结果），但它们无法参与 ipSAE 第二轴"
    if not requests:
        info["provenance"] = ("inputs_glob 模式只按 job 名 + seed 配对，不核验计划指纹：调用方必须保证"
                              "输入 JSON 就是当时实际运行的那份；同一结果不得再登记给其他输入（load_cache 会拒绝）")
    with open(os.path.join(out_dir, "cache_report.json"), "w", encoding="utf-8") as fh:
        json.dump(info, fh, indent=2, ensure_ascii=False)
    return info


_CACHE_REQUIRED = ("fingerprint", "base_fingerprint", "result_path", "result_sha256", "iptm", "seed", "job_name")
_SUMMARY_FILE_RE = re.compile(r"^(?P<job>.+)_summary_confidence_sample_(?P<sample>\d+)\.json$")


def _cache_base(path: str, n: int, row: Dict[str, Any]) -> Dict[str, Any]:
    """问题记录的定位信息：缓存文件名 + 行号 + 结果路径（合并多个缓存时仍能回到来源）。"""
    return {"cache": path, "line": n, "job_name": row.get("job_name"), "seed": row.get("seed"),
            "result_path": row.get("result_path"), "result_sha256": row.get("result_sha256"),
            "fingerprint": row.get("fingerprint"), "base_fingerprint": row.get("base_fingerprint")}


def _abs_or_none(path: Optional[str]) -> Optional[str]:
    """规范化路径；非字符串 / 空值一律 None（类型异常的路径不得进入路径函数，v0.9.39 P2-§5）。"""
    return os.path.abspath(os.path.expanduser(path)) if isinstance(path, str) and path else None


def file_key(path: str) -> Tuple[Any, ...]:
    """读取期间的**物理文件身份**（v0.9.39 P1-§2）：缓存归并、复用路径、已隔离路径、打标与几何共用。

    存在且可 stat → `("ino", st_dev, st_ino)`：软链接目录、硬链接文件与真实路径归并为同一个文件
    （`os.stat` 跟随软链接；只做 realpath 覆盖不了硬链接）；否则 → `("path", 规范化绝对路径)`（文件暂不可读
    时保留缺失诊断，不抛异常）。设备号与 inode 只在本次读取期间有意义，**不作为跨机器的永久标识**；
    所有原始路径仍保留在登记与诊断里供定位。
    """
    norm = os.path.abspath(os.path.expanduser(path)) if isinstance(path, str) and path else ""
    try:
        st = os.stat(norm)
    except (OSError, ValueError, TypeError):
        return ("path", norm)
    return ("ino", st.st_dev, st.st_ino)


def _sha_ok(value: Any) -> bool:
    """登记哈希必须是 64 位十六进制字符串——空串 / null / 别的类型一律不算（**不得跳过核验**，v0.9.35 P2）。"""
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdefABCDEF" for c in value)


def _safe_sha(path: str) -> Optional[str]:
    try:
        return file_sha256(path)
    except OSError:
        return None


def _summary_iptm(path: str, engine: Optional[Dict[str, Any]]) -> tuple:
    """已核验的 summary 里的实际 iptm 读数 → (值, 原因)；读不到 → (None, 原因)。"""
    try:
        with open(path, encoding="utf-8") as fh:
            summary = json.load(fh)
    except (OSError, ValueError) as e:
        return None, f"summary 不可解析（{e}）"
    if not isinstance(summary, dict):
        return None, "summary 不是 JSON 对象"
    res = (engine or {}).get("results") or {}
    metrics = R.extract_metrics(summary, res.get("metric_keys"))
    if "iptm" not in metrics:
        return None, "summary 里没有 iptm 读数"
    try:
        return finite(metrics["iptm"], "summary iptm"), None
    except ValueError as e:
        return None, str(e)


def _summary_problem(row: Dict[str, Any], result: str, summary_sha: Optional[str]) -> Optional[tuple]:
    """summary 层面的核对（唯一会产生 fatal 的地方）：None = 通过；否则 (kind, reason)。

    分出来是为了**先于配套文件问题执行**（v0.9.36 P1-2）：同一次重跑同时改写 summary 与配套文件时，
    应当整批中止的来源冲突不能被配套文件冲突降级成局部恢复。
    """
    if summary_sha is None:
        return "recoverable", "结果文件缺失"
    reg = row.get("result_sha256")
    if not _sha_ok(reg):
        return "recoverable", "登记的 summary 哈希缺失或格式非法（无法核验，不跳过核验）"
    if summary_sha != reg:
        return "fatal", f"缓存结果内容已改变: {result}"
    return None


def _row_problem(row: Dict[str, Any], result: str, engines: Optional[Dict[str, Dict[str, Any]]],
                 summary_sha: Optional[str]) -> Optional[tuple]:
    """单条登记记录的体检：None = 可用；否则 (kind, reason, untrusted_identity, identity_verified)。

    kind ∈ recoverable / fatal；第三项标记「登记的作业名 / 引擎 / seed 不可信」（v0.9.36 P2-§4.2；
    v0.9.37 P2-§3）：调度端不得用它为补跑指定 seed 归属。第四项是**正面核实**标记（v0.9.38 P1）：只有
    按当前引擎布局重新解析、且登记的作业名与 seed 都与布局一致时为 True——调度端只凭这一项（而不是
    「没有发现不可信」）允许按 seed 精确归属；未做布局核对（engines=None）或任何提前返回的分支都是 False。

    **身份核对与文件可用性分开记录**（v0.9.37 P2-§3）：收集全部可恢复问题（以「；」连接），任一异常都
    继续执行布局身份核对——修复前在 iptm 不一致 / 摘要不可读 / 作业名错配 / 配套文件问题处提前返回，跳过
    后面的布局核对，被改错 seed 的记录因此不带 `untrusted_identity`，错误 seed 被用于补跑归属。
      * 结果文件缺失 / summary 哈希缺失或格式非法 → 见 `_summary_problem`（fatal 已在 `_scan_cache` 优先处理）；
      * 缓存 iptm 与已核验的 summary 读数不一致 → recoverable（调度端不再用被改写的缓存值）；
      * summary 文件名作业名 ≠ 目录作业名 → recoverable；
      * **声明了配套文件路径就必须带有效哈希**（v0.9.36 P2-§4.1）：缺失 / 格式非法 / 内容不符 / full_data
        无效 → recoverable（异常文件不得参与评估；完全没登记配套文件的历史结果保留现有兼容逻辑）；
      * 给了引擎配置（engines is not None）却找不到登记的引擎（缺 engine_key / 未知引擎）→ recoverable +
        untrusted_identity（明确诊断，避免因找不到引擎配置而跳过布局核对、把未经核验的行放入复用集合）；
      * 给了引擎配置时按**当前布局**重新解析：登记的作业名、seed、结构、full_data 必须与布局解析一致
        （v0.9.32 登记的无编号 `other.cif` 这类旧记录在此被拦下；seed / 作业名不一致、布局无法解析或扫描
        不到 → untrusted_identity=True：身份未被核实，不得用于指定补跑归属）。
    """
    problems: List[str] = []
    untrusted = False
    verified = False
    why = _summary_problem(row, result, summary_sha)
    if why is not None:
        problems.append(why[1])
    engine = (engines or {}).get(row.get("engine_key"))
    if engines is not None and engine is None:
        problems.append(f"未知或缺少引擎配置（engine_key={row.get('engine_key')!r}），"
                        "无法按当前布局核对作业名 / seed，隔离该路径")
        untrusted = True
    if why is None:
        actual, why_iptm = _summary_iptm(result, engine)
        if why_iptm is None:
            if float(row["iptm"]) != actual:
                problems.append(f"缓存 iptm {row['iptm']!r} 与已核验的 summary 读数 {actual} 不一致")
        elif engine is not None:
            problems.append(f"缓存 iptm 无法与已核验的 summary 核对: {why_iptm}")
    m = _SUMMARY_FILE_RE.match(os.path.basename(result))
    d = os.path.dirname(result)
    dir_job = os.path.basename(os.path.dirname(os.path.dirname(d)))  # <job>/seed_N/predictions/
    if m and dir_job and m.group("job") != dir_job:
        problems.append(f"作业名错配：目录 {dir_job!r} ≠ 文件名 {m.group('job')!r}")
    pae = _abs_or_none(row.get("pae_path"))
    st = _abs_or_none(row.get("structure_path"))
    for kind, path, sha, msgs in (
            ("full_data", pae, row.get("pae_sha256"),
             {"missing": "登记的 full_data 缺失",
              "hash": "登记的 full_data 哈希缺失或格式非法（声明了路径就必须能核验，异常文件不得参与评估）",
              "changed": "登记的 full_data 内容已改变（哈希不符）"}),
            ("structure", st, row.get("structure_sha256"),
             {"missing": "登记的结构文件缺失",
              "hash": "登记的结构哈希缺失或格式非法（声明了路径就必须能核验，异常文件不得参与评估）",
              "changed": "登记的结构内容已改变（哈希不符）"})):
        if path is None:
            continue                      # 完全没登记配套文件的历史结果：保留现有兼容逻辑
        if not os.path.isfile(path):
            problems.append(msgs["missing"])
            continue
        if not _sha_ok(sha):
            problems.append(msgs["hash"])
            continue
        if _safe_sha(path) != sha:
            problems.append(msgs["changed"])
            continue
        if kind == "full_data":
            why_fd = full_data_problem(path)
            if why_fd:
                problems.append(f"登记的 full_data 无效: {why_fd}")
    if engine is not None:
        try:
            recs = R.scan_records(result, engine, sample=0)
        except Exception as e:  # noqa: BLE001
            problems.append(f"按当前引擎布局解析失败: {str(e)[:60]}")
            recs = []
        if not recs:
            if not any("按当前引擎布局解析失败" in x for x in problems):
                problems.append("结果文件不符合当前引擎布局（按 results 布局扫描不到）")
            untrusted = True                      # 身份未能核实
        else:
            rec = recs[0]
            if rec.get("name_mismatch"):
                mm = rec["name_mismatch"]
                problems.append(f"作业名错配：目录 {mm['dir_job']!r} ≠ 文件名 {mm['file_job']!r}")
                untrusted = True
            job_ok = rec.get("job") == row.get("job_name") and int(rec["seed"]) == int(row["seed"])
            if not job_ok:
                problems.append(
                    f"登记的作业名 / seed 与实际布局解析不一致（登记 {row.get('job_name')!r} seed "
                    f"{row.get('seed')}，解析到 {rec.get('job')!r} seed {rec.get('seed')}）——归属不明，隔离该路径")
                untrusted = True
            # 布局核实通过（目录作业名 = 文件名作业名 = 登记作业名，seed 一致）才允许按 seed 精确归属
            verified = job_ok and not rec.get("name_mismatch")
            if st and st != _abs_or_none(rec.get("structure")):
                problems.append(f"登记的结构不是当前布局会认领的结构（登记 {st}，布局解析到 "
                                f"{rec.get('structure')}）")
            if pae and pae != _abs_or_none(rec.get("full_data")):
                problems.append(f"登记的 full_data 不是当前布局会认领的文件（登记 {pae}，布局解析到 "
                                f"{rec.get('full_data')}）")
    if not problems:
        return None
    return "recoverable", "；".join(problems), untrusted, verified


def _read_cache_rows(paths: List[str]) -> tuple:
    """逐行读缓存：返回 (结构完好的行条目, 结构问题列表)。

    **类型异常一律转成带文件名与行号的诊断**（v0.9.35 P2）：`seed=null`、缺 `job_name`、
    `format_version=null`、`result_path=null`、`fingerprint=[]` 这类损坏行不再让体检 / 调度抛
    TypeError / KeyError，而是进入隔离逻辑。
    """
    items: List[Dict[str, Any]] = []
    problems: List[Dict[str, Any]] = []
    for path in paths:
        try:
            fh = open(path, encoding="utf-8")
        except OSError as e:
            problems.append({**_cache_base(path, 0, {}), "kind": "fatal", "reason": f"缓存文件读不到: {e}"})
            continue
        with fh:
            for n, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                # **身份未经核验是默认状态**（v0.9.38 P1）：行结构损坏 / 缺字段 / 类型异常的记录没有走过布局
                # 核对，一律带 untrusted_identity=True、identity_verified=False——修复前这些早退分支不带该标记，
                # 调度器按其自报 seed 归属（seed 被改成 1001 且 pae_sha256=null 的行被挂到已有有效结果的 1001
                # 上），真正要补的 1000 沿用旧作业名且无补跑标识，旧文件在补跑前就能让验收 / 打标 / 几何通过
                try:
                    row = json.loads(line)
                except ValueError as e:
                    problems.append({**_cache_base(path, n, {}), "kind": "recoverable",
                                     "reason": f"行不是 JSON: {e}",
                                     "untrusted_identity": True, "identity_verified": False})
                    continue
                if not isinstance(row, dict):
                    problems.append({**_cache_base(path, n, {}), "kind": "recoverable",
                                     "reason": "行不是 JSON 对象",
                                     "untrusted_identity": True, "identity_verified": False})
                    continue
                base = _cache_base(path, n, row)
                missing = [k for k in _CACHE_REQUIRED if k not in row]
                if missing:
                    problems.append({**base, "kind": "recoverable", "reason": f"行缺少必需字段: {missing}",
                                     "untrusted_identity": True, "identity_verified": False})
                    continue
                bad: List[str] = []
                fv: Optional[int]
                try:
                    fv = int(row.get("format_version", 1))
                except (TypeError, ValueError):
                    bad.append(f"format_version（{type(row.get('format_version')).__name__}）")
                    fv = None
                for key in ("fingerprint", "base_fingerprint", "result_path", "job_name"):
                    if not isinstance(row[key], str) or not row[key]:
                        bad.append(f"{key}（{type(row[key]).__name__}）")
                if not isinstance(row["result_sha256"], str):
                    bad.append(f"result_sha256（{type(row['result_sha256']).__name__}）")
                # 可选字段：给了就必须是字符串（v0.9.36 P2-§4.2：engine_key=[] / pae_path=5 / pae_sha256=[]
                # 这类类型异常必须在归组与路径处理**之前**转成诊断，不能让体检抛 TypeError）
                for key in ("engine_key", "pae_path", "structure_path"):
                    if key in row and (not isinstance(row[key], str) or not row[key]):
                        bad.append(f"{key}（{type(row[key]).__name__}）")
                for key in ("pae_sha256", "structure_sha256"):
                    if key in row and not isinstance(row[key], str):
                        bad.append(f"{key}（{type(row[key]).__name__}）")
                if isinstance(row["seed"], bool) or not isinstance(row["seed"], int):
                    bad.append(f"seed（{type(row['seed']).__name__}）")
                try:
                    finite(row["iptm"], "iptm")
                except ValueError as e:
                    bad.append(f"iptm（{e}）")
                # 当前指纹规则的记录：两个输入指纹必须是 64 位十六进制（v0.9.39 P3-§6：截断串等格式非法值
                # 不是「有效证据」，按类型异常隔离这一条，不与同路径的有效登记比较）；summary 哈希的格式由
                # _summary_problem 单独诊断（缺失 / 格式非法 → 可恢复，不跳过核验）
                if fv == FORMAT_VERSION:
                    for key in ("fingerprint", "base_fingerprint"):
                        if not _sha_ok(row[key]):
                            bad.append(f"{key}（格式非法，应为 64 位十六进制）")
                if bad:
                    problems.append({**base, "kind": "recoverable", "reason": f"字段类型非法: {bad}",
                                     "untrusted_identity": True, "identity_verified": False})
                    continue
                if fv != FORMAT_VERSION:
                    continue  # 旧规则指纹：不可能匹配，跳过（不算问题）
                result = os.path.abspath(os.path.expanduser(row["result_path"]))
                items.append({"cache": path, "line": n, "row": row, "base": base,
                              "result": result, "key": file_key(result)})
    return items, problems


def _hash_state(row: Dict[str, Any], key: str) -> tuple:
    """登记哈希状态：(state, 展示串)。区分缺失键 / null / 空串 / 格式非法 / 有效哈希（v0.9.37 P2-§2）。

    展示串永远是字符串：构造配套文件冲突集合并排序时不会把 str 与 None 放在一起比较（TypeError）。
    """
    if key not in row:
        return "missing", "缺键"
    value = row.get(key)
    if value is None:
        return "null", "null"
    if not isinstance(value, str):
        return "invalid", f"格式非法（{type(value).__name__}）"
    if value == "":
        return "empty", "空串"
    if not _sha_ok(value):
        return "invalid", f"格式非法（{value[:16]!r}）"
    return "ok", value.lower()


def _asset_registrations(row: Dict[str, Any]) -> Dict[str, tuple]:
    """登记的配套文件：{kind: (规范化路径, 登记哈希)}（只收登记了的）。"""
    out: Dict[str, tuple] = {}
    for kind, pk, sk in (("full_data", "pae_path", "pae_sha256"),
                         ("structure", "structure_path", "structure_sha256")):
        p = _abs_or_none(row.get(pk))
        if p:
            out[kind] = (p, row.get(sk))
    return out


def _scan_cache(paths: List[str], engines: Optional[Dict[str, Dict[str, Any]]] = None, *,
                raise_fatal: bool = False) -> tuple:
    """单趟只读扫描缓存：返回 (可用行按指纹分组, 问题列表)。

    **先按物理文件身份（设备号 + inode，别名路径归并；不可读时退回规范化路径）收集全部来源，再逐条校验，
    最后才决定是否复用**（v0.9.35 P1；v0.9.39 P1-§2）——修复前首条记录通过
    文件核对之前就记下路径归属，同路径同指纹的后续行直接跳过，于是「哪个缓存在前」决定了哪些记录被复用、
    甚至是否中止。相同文件的实际哈希只算一次。
      * 同一物理文件对应多个输入指纹或多个基础指纹 → `fatal`（来源冲突，择优前中止并打印来源行）；
        任一**有效**登记的 summary 哈希与现文件矛盾 → `fatal`
        （内容变化）：两种顺序都按现有规则中止，并报告来源文件与行号；
      * 同一路径的作业名 / seed 不一致，或同一种配套文件登记了不同的路径 / 哈希状态（缺失 / null / 空串 /
        格式非法 / 有效哈希分开记录并格式化为字符串）→ `recoverable`（保守隔离该路径 + 审计记录）；
      * 登记信息相容时，**优先采用已通过核验且配套文件齐全的一条，只计一次**（选择与传入顺序、行顺序无关）；
        不同路径的独立重复测量照常保留。
    问题分两类：`recoverable` 只隔离这一条，其余照常复用；`fatal` 整批中止。raise_fatal=True 时遇到
    fatal 直接抛 ValueError（load_cache 口径）；False 时照实记进问题列表（audit_cache 只读口径，不抛异常）。
    **身份未经核验是默认状态**（v0.9.38 P1）：每条问题记录都带 `identity_verified`——只有按当前布局核实
    作业名与 seed 都一致的记录为 True，调度端只凭它按 seed 精确归属；结构损坏 / 类型异常 / 配套文件冲突
    等提前返回的分支一律 False 并标 `untrusted_identity=True`。同一路径既有已核验登记又有坏副本时按
    `_judge_copies_of_verified` 判定（v0.9.38 P2-§2）。
    """
    items, problems = _read_cache_rows(paths)
    # **按物理文件身份分组**（v0.9.39 P1-§2）：同一文件的软链接目录 / 硬链接路径与真实路径归为一组——
    # 修复前按绝对路径字符串分组，同一物理结果经别名再登记一次就被当成独立读数计两次（10 份算成 15 份，
    # 每 seed 读数 0.05 / 0.90 / 0.90 的中位数由 0.475 变 0.90，DROP → PASS）
    groups: Dict[Tuple[Any, ...], List[Dict[str, Any]]] = {}
    for it in items:
        groups.setdefault(it["key"], []).append(it)
    usable: Dict[str, List[Dict[str, Any]]] = {}
    for result_key in sorted(groups, key=lambda k: (str(k[0]), str(k[1:]))):
        group = groups[result_key]
        paths = sorted({it["result"] for it in group})
        result = paths[0]
        alias = (f"；物理同一文件的别名路径: {'、'.join(paths[1:4])}{'…' if len(paths) > 4 else ''}"
                 if len(paths) > 1 else "")
        srcs = "；".join(f"{it['cache']}:{it['line']}" for it in group) + alias
        fps = sorted({it["row"]["fingerprint"] for it in group})
        if len(fps) > 1:
            msg = (f"同一结果 {result} 被登记给多个输入指纹"
                   f"（{' 与 '.join(fp[:12] + '…' for fp in fps)}），来源冲突，拒绝复用（来源: {srcs}）")
            for it in group:
                problems.append({**it["base"], "kind": "fatal", "reason": msg})
            if raise_fatal:
                raise ValueError(msg)
            continue
        # 两个指纹都要在同一物理结果的全部来源之间核对（v0.9.39 P1-§3 第一道检查）：基础指纹（输入版本）
        # 矛盾同样必须在择优前中止并打印来源行——修复前只比带 seed 指纹，把一条记录的 base_fingerprint
        # 改成另一候选的就能通过择优，随后按基础指纹取历史结果时把别人的结果计入本候选
        bases = sorted({it["row"]["base_fingerprint"] for it in group})
        if len(bases) > 1:
            msg = (f"同一结果 {result} 被登记给多个基础指纹（输入版本）"
                   f"（{' 与 '.join(b[:12] + '…' for b in bases)}），来源冲突，拒绝复用（来源: {srcs}）")
            for it in group:
                problems.append({**it["base"], "kind": "fatal", "reason": msg})
            if raise_fatal:
                raise ValueError(msg)
            continue
        summary_sha = _safe_sha(result) if os.path.isfile(result) else None
        # ① 先核对同路径所有有效登记的 summary 哈希——fatal 优先于一切局部恢复（v0.9.36 P1-2）：
        #    同一次重跑同时改写 summary 与配套文件时，必须整批中止，不能被配套文件冲突降级成局部隔离
        fatal: List[tuple] = []
        for it in group:
            why = _summary_problem(it["row"], result, summary_sha)
            if why is not None and why[0] == "fatal":
                fatal.append((it, why[1]))
        if fatal:
            detail = "；".join(f"{it['cache']}:{it['line']} {why}" for it, why in fatal)
            msg = f"同一结果 {result} 有登记的 summary 哈希与现文件矛盾（{detail}；来源: {srcs}）——必须中止"
            for it, why in fatal:
                problems.append({**it["base"], "kind": "fatal", "reason": f"{why}（来源: {srcs}）"})
            if raise_fatal:
                raise ValueError(msg)
            continue
        # ② 作业名 / seed 不一致 → 保守隔离（seed 不可信，不得用于补跑归属）
        ident = sorted({(str(it["row"]["job_name"]), str(it["row"]["seed"])) for it in group})
        if len(ident) > 1:
            msg = f"同一结果 {result} 的登记作业名 / seed 不一致（{ident}；来源: {srcs}）——保守隔离该路径"
            for it in group:
                problems.append({**it["base"], "kind": "recoverable", "reason": msg,
                                 "untrusted_identity": True, "identity_verified": False})
            continue
        # ③ 配套文件登记冲突 → 保守隔离 + 审计记录（v0.9.37 P2-§2：先区分缺失 / null / 空串 / 格式非法 /
        #    有效哈希，诊断与排序全部用字符串——修复前同一路径「完整登记 + 缺哈希登记」合并时
        #    sorted({(p, "sha"), (p, None)}) 比较 str 与 None 抛 TypeError）
        conflicts = []
        for kind, pk, sk in (("full_data", "pae_path", "pae_sha256"),
                             ("structure", "structure_path", "structure_sha256")):
            # 配套文件也按**物理身份**归并（v0.9.39 P1-§2）：同一文件经别名目录登记的路径字符串不同，按字符串
            # 比较会把「同一配套文件」误判成登记冲突而隔离整条结果。归并后仍逐一核对哈希状态——同一物理
            # 配套文件登记了不同的哈希（缺失 / null / 空串 / 格式非法 / 有效）依旧是冲突
            regs_by_key: Dict[Tuple[Any, ...], Dict[Tuple[str, str], str]] = {}
            for it in group:
                p = _abs_or_none(it["row"].get(pk))
                if p:
                    state, label = _hash_state(it["row"], sk)
                    regs_by_key.setdefault(file_key(p), {}).setdefault((state, label), p)
            if len(regs_by_key) > 1 or any(len(states) > 1 for states in regs_by_key.values()):
                shown = sorted(f"{p}（哈希 {label[:12]}…）" if state == "ok" else f"{p}（哈希{label}）"
                               for states in regs_by_key.values() for (state, label), p in states.items())
                conflicts.append(f"{kind} {shown}")
        if conflicts:
            msg = f"同一 summary 的配套文件登记冲突（{'；'.join(conflicts)}；来源: {srcs}）——保守隔离该路径"
            for it in group:
                # 这组登记没有走过布局核对：身份未经核验（v0.9.38 P1）
                problems.append({**it["base"], "kind": "recoverable", "reason": msg,
                                 "untrusted_identity": True, "identity_verified": False})
            continue
        # ④ 逐行完整核对（iptm / 作业名错配 / 配套文件 / 布局）
        verdicts = [(it, _row_problem(it["row"], result, engines, summary_sha)) for it in group]
        ok = [(it, _asset_registrations(it["row"])) for it, why in verdicts if why is None]
        if not ok:
            for it, why in verdicts:
                if why is not None:
                    problems.append({**it["base"], "kind": why[0], "reason": why[1],
                                     "untrusted_identity": bool(why[2]),
                                     "identity_verified": bool(why[3])})
            continue
        # 相容的多条登记：优先采用已通过核验且配套文件齐全的一条，只计一次（与传入顺序 / 行顺序无关）
        best = max(ok, key=lambda pair: (len(pair[1]),
                                         str(pair[1].get("full_data", ("", ""))[1] or ""),
                                         str(pair[1].get("structure", ("", ""))[1] or "")))
        usable.setdefault(best[0]["row"]["fingerprint"], []).append(
            {**best[0]["row"], "_cache": best[0]["cache"], "_line": best[0]["line"]})
    _judge_copies_of_verified(usable, problems, raise_fatal=raise_fatal)
    return usable, problems


def _judge_copies_of_verified(usable: Dict[str, List[Dict[str, Any]]], problems: List[Dict[str, Any]], *,
                              raise_fatal: bool) -> None:
    """同一规范化路径既有**已核验的完整登记**又有结构损坏的副本时，先对这条路径的所有来源作一次判定
    （v0.9.38 P2-§2）。

    修复前：坏副本（如 `seed=null`）在结构检查处被隔离并按输入指纹写进同 base 新提交行的 `superseded`，
    排除路径集合跨 seed 生效，同一路径上**已核验的复用记录**被打标 / 几何一并跳过——新作业全部收齐后仍 4/5。
      * 坏副本的输入指纹 / 基础指纹 / summary 哈希若**格式有效却与已核验登记不同** → 来源冲突，按现有严重
        冲突规则 `fatal` 中止（结构损坏不得把原本会中止的矛盾降级成局部隔离）；
      * 其余（字段相同、缺失或格式非法——没有相矛盾的有效证据）→ 只隔离这条坏副本
        （`duplicate_of_verified=True`）：路径照常复用，不进 `superseded`、不排除。指纹 / 哈希的**有效格式**
        是 64 位十六进制；截断串等格式非法值不算证据（v0.9.39 P3-§6）。
    """
    verified: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
    for rows in usable.values():
        for row in rows:
            rp = _abs_or_none(row.get("result_path"))
            if rp:
                verified[file_key(rp)] = row
    if not verified:
        return
    for p in problems:
        rp = _abs_or_none(p.get("result_path"))
        if not rp or file_key(rp) not in verified:
            continue
        v = verified[file_key(rp)]
        conflicts = []
        # 只有**有效格式**（64 位十六进制）且不同的指纹 / 哈希才是「相矛盾的有效证据」（v0.9.39 P3-§6）：
        # 截断串等格式非法值与缺失 / null 一样不算证据，只隔离坏副本，不中止整批
        for label, mine, theirs in (("输入指纹", p.get("fingerprint"), v.get("fingerprint")),
                                    ("基础指纹", p.get("base_fingerprint"), v.get("base_fingerprint"))):
            if _sha_ok(mine) and mine.lower() != str(theirs or "").lower():
                conflicts.append(f"{label} {mine[:12]}… ≠ 已核验登记 {str(theirs)[:12]}…")
        sha = p.get("result_sha256")
        if _sha_ok(sha) and sha.lower() != str(v.get("result_sha256")).lower():
            conflicts.append("summary 哈希 ≠ 已核验登记（内容来源冲突）")
        where = f"{p.get('cache')}:{p.get('line')}"
        if conflicts:
            msg = (f"同一结果 {rp} 的损坏登记（{where}：{p.get('reason')}）与已核验的完整登记矛盾"
                   f"（{'；'.join(conflicts)}）——来源冲突，必须中止")
            p.update(kind="fatal", reason=msg, untrusted_identity=True, identity_verified=False)
            if raise_fatal:
                raise ValueError(msg)
            continue
        p["duplicate_of_verified"] = True
        p["reason"] = (f"{p.get('reason')}；该路径另有已核验的完整登记（{where}），只隔离这条坏副本，路径不排除")


def load_cache(paths: List[str], *, problems: Optional[List[Dict[str, Any]]] = None,
               engines: Optional[Dict[str, Dict[str, Any]]] = None) -> Dict[str, List[Dict[str, Any]]]:
    """文件改变拒绝复用；同输入的历史重复读数保留，提交时合并而非丢弃。

    归属：同一份结果文件只能属于一个输入指纹。跨多个缓存文件出现「同一结果、不同指纹」= 至少有一方
    登记错了（典型：--inputs-glob 分两次把同一旧结果绑给两个不同输入），直接拒绝而不是静默取先遇到的一条。
    旧指纹规则（format_version < 当前）的行不会与新计划匹配，直接跳过而不报错。

    v0.9.34 P2：可恢复问题**只隔离这一条**——给 `problems` 时逐条记入（带 cache / line / result_path），
    否则静默跳过；**必须中止**的问题（来源冲突、结果内容变化）照旧抛错。
    v0.9.35 P1：**先按规范化路径收集全部来源、再逐条校验、最后才决定复用**——同一 summary 的多条相容登记
    优先采用已通过核验且配套文件齐全的一条、只计一次；顺序（多个 `--cache` 的传入顺序、单个 JSONL 内的行
    顺序）不再影响体检结论、复用数与是否中止。v0.9.35 P2：空 / 非法哈希不得跳过核验；缓存 iptm 必须与
    已核验的 summary 读数一致；必需字段与类型异常转成带文件名与行号的诊断。engines 给了才做布局核对。
    """
    usable, found = _scan_cache(paths, engines, raise_fatal=True)
    if problems is not None:
        problems.extend(found)
    return usable


def audit_cache(paths: List[str], engines: Optional[Dict[str, Dict[str, Any]]] = None
                ) -> List[Dict[str, Any]]:
    """旧缓存的**只读**体检（v0.9.33 P2；v0.9.34 扩展；v0.9.35 先收集后校验 + 顺序无关）：不修改缓存。

    返回 [{cache, line, job_name, seed, result_path, result_sha256, fingerprint, base_fingerprint, kind, reason}]：
      * `kind=recoverable`——已登记但无法用于本轮评估（结果文件缺失、哈希缺失或格式非法、缓存 iptm 与
        已核验的 summary 不一致、作业名错配、登记的 full_data / 结构缺失 · 哈希变化 · 无效 · 不是当前布局会
        认领的文件、行格式损坏 / 字段类型非法、同一路径的作业名或配套文件登记冲突）：调用方**只隔离这一条
        （或这一条路径）**，正常缓存继续复用——不为升级重跑全部历史批次；
      * `kind=fatal`——必须整批中止（同一物理文件多个输入指纹或多个基础指纹、任一有效登记的 summary 哈希与现文件
        矛盾、缓存文件读不到、同一文件的损坏副本与已核验登记的**有效**指纹 / 哈希矛盾）；
      * `identity_verified`——按当前布局核实过作业名与 seed（调度端只凭它精确归属；v0.9.38 P1）；
        `duplicate_of_verified=True`——坏副本，其路径另有已核验的完整登记，只隔离这一条、路径不排除（v0.9.38 P2-§2）。
    检查项与 `load_cache` 完全同源（同一趟扫描），读不到的行也照实报告，**不抛异常**（类型异常转成诊断）。
    """
    return _scan_cache(paths, engines, raise_fatal=False)[1]


def job_fingerprint_tag(base_fingerprint: str, n: int = 8) -> str:
    """作业名里的输入指纹短标识：不同输入即使候选 id 相同也不会撞名。"""
    return base_fingerprint[:n]
