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

FORMAT_VERSION = 1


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
    """去掉改名和 seed 等非科学身份；MSA 用内容哈希而非路径表示。"""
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
        for key in ("unpairedMsaPath", "pairedMsaPath", "unpairedMsa", "pairedMsa"):
            if body.get(key):
                path = os.path.abspath(os.path.expanduser(body[key]))
                if not os.path.isfile(path):
                    raise FileNotFoundError(f"缓存身份所需 MSA 不存在: {path}")
                body[key] = {"sha256": file_sha256(path)}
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
    jobs: List[Dict[str, Any]] = []
    recorded: Dict[tuple, str] = {}
    if requests:
        for manifest in requests:
            base = os.path.dirname(os.path.abspath(manifest))
            with open(manifest, encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    req = json.loads(line)
                    path = req.get("input")
                    if not os.path.isabs(path):
                        path = os.path.join(base, path)
                    jobs.extend(iter_input_jobs(path))
                    if req.get("fingerprint") and req.get("seed") is not None:
                        recorded[(req.get("job_name"), int(req["seed"]))] = req["fingerprint"]
    else:
        for path in sorted(glob.glob(os.path.expanduser(inputs_glob or ""), recursive=True)):
            if os.path.isfile(path):
                jobs.extend(iter_input_jobs(path))
    out = []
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
            out.append({**ids, "schema_version": 1, "scenario": scn.data["id"],
                        "engine_key": engine_key, "protocol": protocol,
                        "job_name": job["name"], "seed": seed})
    return out


def register(scn: Scenario, out_dir: str, *, engine_key: str, protocol: str,
             results_glob: str, inputs_glob: Optional[str] = None,
             requests: Optional[List[str]] = None) -> Dict[str, Any]:
    """登记输入与结果可一一对应的作业；缺结果/重复结果均不静默猜测。"""
    if bool(inputs_glob) == bool(requests):
        raise ValueError("cache 必须且只能提供 --inputs-glob 或 --requests 之一")
    engine = scn.engine(engine_key)
    requests_in = _input_records(scn, engine_key, protocol, inputs_glob, requests)
    scanned = R.scan_records(results_glob, engine, sample=0)
    by_key: Dict[tuple, Dict[str, Any]] = {}
    for rec in scanned:
        if "iptm" not in rec:
            continue
        key = (rec["job"], int(rec["seed"]))
        if key in by_key and by_key[key]["summary_path"] != rec["summary_path"]:
            raise ValueError(f"同名同 seed 有多个结果，拒绝猜测: {key}")
        by_key[key] = rec
    rows, missing = [], []
    seen = set()
    for req in requests_in:
        key = (req["job_name"], req["seed"])
        rec = by_key.get(key)
        if rec is None:
            missing.append({"job_name": key[0], "seed": key[1]})
            continue
        pair = (req["fingerprint"], rec["summary_path"])
        if pair in seen:
            continue
        seen.add(pair)
        rows.append({**req, "iptm": rec["iptm"], "result_path": rec["summary_path"],
                     "result_sha256": file_sha256(rec["summary_path"])})
    os.makedirs(out_dir, exist_ok=True)
    cache_path = os.path.join(out_dir, "cache.jsonl")
    with open(cache_path, "w", encoding="utf-8") as fh:
        for row in sorted(rows, key=lambda r: r["fingerprint"]):
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    info = {"inputs": len(requests_in), "results": len(scanned), "registered": len(rows),
            "missing": missing, "cache": cache_path}
    with open(os.path.join(out_dir, "cache_report.json"), "w", encoding="utf-8") as fh:
        json.dump(info, fh, indent=2, ensure_ascii=False)
    return info


def load_cache(paths: List[str]) -> Dict[str, List[Dict[str, Any]]]:
    """文件改变拒绝复用；同输入的历史重复读数保留，提交时合并而非丢弃。"""
    out: Dict[str, List[Dict[str, Any]]] = {}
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
                    if isinstance(row["iptm"], bool) or not isinstance(row["iptm"], (int, float)):
                        raise ValueError(f"iptm 不是数值: {row['iptm']!r}")
                    readings = out.setdefault(row["fingerprint"], [])
                    if any(old["result_path"] == row["result_path"] for old in readings):
                        continue
                    result = row["result_path"]
                    if not os.path.isfile(result) or file_sha256(result) != row["result_sha256"]:
                        raise ValueError(f"缓存结果缺失或内容已改变: {result}")
                    readings.append(row)
                except (ValueError, TypeError, KeyError) as e:
                    raise ValueError(f"缓存 {path}:{n}: {e}") from e
    return out
