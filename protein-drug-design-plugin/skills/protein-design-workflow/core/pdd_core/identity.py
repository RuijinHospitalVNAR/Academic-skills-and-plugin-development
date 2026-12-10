"""预测输入身份与缓存登记。只复用完整输入、引擎和 seed 均匹配的结果。"""
from __future__ import annotations

import copy
import glob
import hashlib
import json
import os
from functools import lru_cache
from typing import Any, Dict, Iterable, List, Optional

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


def fingerprints(scn: Scenario, job: Dict[str, Any], engine_key: str, protocol: str,
                 seed: int) -> Dict[str, str]:
    engine = scn.engine(engine_key)
    p = scn.protocol(protocol)
    base = {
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
    return {"base_fingerprint": _hash(base), "fingerprint": _hash({**base, "seed": int(seed)})}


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


def _pae_matrix_ok(path: str) -> bool:
    """full_data PAE 有效性：JSON 可解析，且 pae / token_pair_pae 是非空、行列一致的**全元素有限数值**方阵。

    登记时只查「文件存在」会把 `{}` / 截断 JSON 当成「带 PAE」放行（v0.9.17 修复），到打标才发现算不了；
    只查每行首元素则会漏掉矩阵内部的字符串 / NaN（v0.9.18 修复）——登记时逐元素核验。
    """
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    mat = data.get("pae")
    if not isinstance(mat, list):
        mat = data.get("token_pair_pae")
    if not isinstance(mat, list) or not mat:
        return False
    n = len(mat)
    for row in mat:
        if not isinstance(row, list) or len(row) != n:
            return False
        for v in row:
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                return False
            if v != v or v in (float("inf"), float("-inf")):
                return False
    return True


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
    # ipSAE 门已启用的引擎 × 体系：登记时把 PAE 与结构一并登记（路径 + sha），复用时逐文件核验
    from .labeling import ipsae_lines
    ipsae_on = any(v is not None for v in ipsae_lines(
        scn, {}, engine_key=engine_key,
        assembly=scn.protocol(protocol).get("assembly", "binary")))
    ipsae_missing: List[str] = []
    requests_in = _input_records(scn, engine_key, protocol, inputs_glob, requests)
    scanned = R.scan_records(results_glob, engine, sample=0)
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
        # PAE 可用性核验（JSON 可解析 + 有效方阵）只在两处政策需要时执行：PAE 政策与 ipSAE 原料登记
        fd = rec.get("full_data") or R.full_data_path(rec["summary_path"], engine, rec.get("sample"))
        if pae_required or ipsae_on:
            fd_ok = fd is not None and _pae_matrix_ok(fd)
        else:
            fd_ok = fd is not None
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


def load_cache(paths: List[str]) -> Dict[str, List[Dict[str, Any]]]:
    """文件改变拒绝复用；同输入的历史重复读数保留，提交时合并而非丢弃。

    归属：同一份结果文件只能属于一个输入指纹。跨多个缓存文件出现「同一结果、不同指纹」= 至少有一方
    登记错了（典型：--inputs-glob 分两次把同一旧结果绑给两个不同输入），直接拒绝而不是静默取先遇到的一条。
    旧指纹规则（format_version < 当前）的行不会与新计划匹配，直接跳过而不报错。
    """
    out: Dict[str, List[Dict[str, Any]]] = {}
    owner: Dict[str, str] = {}  # result_path → fingerprint
    for path in paths:
        with open(path, encoding="utf-8") as fh:
            for n, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                    required = ("fingerprint", "base_fingerprint", "result_path", "result_sha256", "iptm", "seed")
                    if any(k not in row for k in required):
                        raise ValueError("缺少必需字段")
                    finite(row["iptm"], "iptm")
                    if int(row.get("format_version", 1)) != FORMAT_VERSION:
                        continue  # 旧规则指纹：不可能匹配，跳过
                    # 路径先规范化：同一结果以相对/绝对两种形式登记时必须视为同一份文件
                    result = os.path.abspath(os.path.expanduser(row["result_path"]))
                    prev = owner.get(result)
                    if prev is not None:
                        if prev != row["fingerprint"]:
                            raise ValueError(f"同一结果 {result} 被登记给多个输入指纹"
                                             f"（{prev[:12]}… 与 {row['fingerprint'][:12]}…），来源冲突，拒绝复用")
                        continue  # 同一结果同一指纹：重复登记，只算一次读数
                    if not os.path.isfile(result) or file_sha256(result) != row["result_sha256"]:
                        raise ValueError(f"缓存结果缺失或内容已改变: {result}")
                    owner[result] = row["fingerprint"]
                    out.setdefault(row["fingerprint"], []).append(row)
                except (ValueError, TypeError, KeyError) as e:
                    raise ValueError(f"缓存 {path}:{n}: {e}") from e
    return out


def job_fingerprint_tag(base_fingerprint: str, n: int = 8) -> str:
    """作业名里的输入指纹短标识：不同输入即使候选 id 相同也不会撞名。"""
    return base_fingerprint[:n]
