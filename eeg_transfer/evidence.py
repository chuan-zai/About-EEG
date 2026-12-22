"""Freeze selections before inference. Formal matches use creation order, never scores."""

import time
from collections import defaultdict
import numpy as np
from .session import MANIFEST, SUITE, LOCK, ENV, budget, digest, key, official, read
from .registry import require
from .summarize import summarize_loaded


def protocols(db):
    school_config = read("configs/school.json")
    school = read("reports/console/school/rq1-manifest.json")
    require(school_config == school["suite_config"], "校内方案清单与配置不符")
    result = {}
    for name, manifest in [("RQ1", MANIFEST), ("校内展示版", school)]:
        rows = manifest["runs"]
        signature = digest([manifest, LOCK])
        p = next((p for p in db.all("protocol") if p["signature"] == signature), None)
        if not p:
            p = db.put(
                "protocol",
                name=name,
                signature=signature,
                version=1,
                config=manifest["suite_config"],
                lock=LOCK,
                runs=rows,
                evaluation_hashes=manifest["evaluation_hashes"],
            )
        result[p["id"]] = p
    return result


def tasks(db, p):
    runs = defaultdict(list)
    scores = defaultdict(list)
    out = []
    for r in db.all("run"):
        runs[key(r["config"])].append(r)
    for e in db.all("evaluation"):
        scores[e["run"]].append(e)
    failed = {x.get("run") for x in db.all("module") if x["status"] == "failed"}
    existing = {tuple(x["selection"]) for x in db.all("recognition")}
    for descriptor in p["runs"]:
        subject, seed, group = key(descriptor)
        candidates = runs[subject, seed, group]
        valid = [
            r
            for r in candidates
            if r["formal"]
            and r["env"] == ENV
            and r["protocol"] == digest([SUITE, LOCK])
            and r["version"] == descriptor["data_sha256"]
            and official(r["config"], r["version"])
        ]
        target = budget(dict(group=group, steps=1000, seed=seed))
        r = valid[0] if valid else None
        done = {}
        required = [
            a + "_" + b
            for a in (("test",) if p["config"]["status"] == "school_v1" else ("validation", "test"))
            for b in ("random25", "outside14")
        ]
        step = 0
        rid = None
        cp = None
        modules = [dict(type="init")]
        status = "配置不符合协议" if candidates else "未开始"
        if r:
            rid = r["id"]
            step = r["step"]
            cp = r.get("latest")
            if not cp:
                status = "需要人工确认"
            else:
                for e in scores[rid]:
                    name = e["split"] + "_" + e["method"]
                    if (
                        name in required
                        and e["step"] == target
                        and e["version"] == r["version"]
                        and e["env"] == ENV
                        and e["scores"]["plan_sha256"]
                        == p["evaluation_hashes"][str(subject)][name]
                    ):
                        done.setdefault(name, e["id"])
                status = (
                    "已完成"
                    if len(done) == len(required)
                    else (
                        "训练完成，等待评价"
                        if step == target
                        else "执行失败" if rid in failed else "部分训练完成"
                    )
                )
                modules = [dict(type="load", checkpoint=cp, mode="continue")]
                refs = [p["id"], rid, cp, *done.values()]
                if tuple(refs) not in existing:
                    db.put("recognition", refs, selection=refs)
        missing = [n for n in required if n not in done]
        if step < target:
            modules.append(dict(type="train", target=target))
        for n in missing:
            split, method = n.split("_")
            modules.append(dict(type="evaluate", split=split, method=method))
        workflow = dict(
            name=p["name"],
            subjects=[subject],
            groups=[group],
            seeds=[seed],
            options={},
            modules=modules,
        )
        out.append(
            dict(
                subject=subject,
                group=group,
                seed=seed,
                step=step,
                target=target,
                status=status,
                run=rid,
                checkpoint=cp,
                done=done,
                missing=missing,
                candidates=[x["id"] for x in candidates],
                workflow=workflow,
            )
        )
    return out


def analysis(db, w):
    prev = w.get("previous")
    rows = []
    refs = []
    loaded = {}
    stats = None
    protocol = w.get("protocol")
    spec = db.get(protocol, "protocol") if protocol else None
    items = tasks(db, spec) if spec else []
    recognized = {i for t in items for i in t["done"].values()}
    formal = w.get("formal", False)
    if formal:
        require(
            spec and items and all(t["status"] == "已完成" for t in items),
            "正式推断要求所选方案的所有任务均已完成",
        )
    runs = {r["id"]: r for r in db.all("run")}
    seconds = defaultdict(float)
    for a in db.all("module"):
        if a["module"] == "train":
            seconds[a.get("run")] += a.get("seconds", 0)
    for e in db.all("evaluation"):
        if protocol and e["id"] not in recognized:
            continue
        r = runs[e["run"]]
        m = e["scores"]["overall"]
        row = dict(
            **r["config"],
            run=r["id"],
            folder=r.get("folder"),
            tags=r.get("tags", ""),
            evaluation=e["id"],
            checkpoint=e["checkpoint"],
            step=e["step"],
            method=e["method"],
            split=e["split"],
            version=e["version"],
            created=e["created"],
            rmse_V=m["rmse_V"],
            inside8=m["regions"]["inside8"]["rmse_V"],
            outside14=m["regions"]["outside14"]["rmse_V"],
            seconds=e["seconds"],
            training_seconds=seconds[r["id"]],
            formal=r["formal"]
            and r["env"] == ENV
            and e["step"] == budget(r["config"])
            and r["id"]
            == next(
                (
                    q["id"]
                    for q in runs.values()
                    if q["config"] == r["config"] and q["formal"] and q["env"] == ENV
                ),
                None,
            ),
            mask=e["scores"]["plan_sha256"],
            sse=m["squared_error_sum_V2"],
            count=m["target_elements"],
        )
        row.update({k: v["rmse_V"] for k, v in m["electrodes"].items()})
        if not formal:
            if w.get("ids") and e["id"] not in w["ids"]:
                continue
            if any(
                row[k] not in (v if isinstance(v, list) else [v])
                for k, v in w.get("filter", {}).items()
            ):
                continue
            if not w.get("from", 0) <= e["created"] <= w.get("until", time.time()):
                continue
        rows.append(row)
        refs.append(e["id"])
        if formal:
            pair = loaded.setdefault(
                key(r["config"]), ({"initial_weights_sha256": r["initial"]}, {})
            )
            pair[1][e["split"] + "_" + e["method"]] = e["scores"]
    require(rows, "没有匹配的评价")
    sort = w.get("sort", "created")
    rows.sort(key=lambda r: (r[sort] is None, r[sort]))
    if formal:
        stats = summarize_loaded({"suite_config": spec["config"], "runs": spec["runs"], **{k: spec["config"][k] for k in ("subjects", "seeds", "groups")}}, loaded, [])
    groups = defaultdict(list)
    pairs = {}
    for r in rows:
        groups[
            str(
                (
                    r[w.get("group", "group")],
                    r["method"],
                    r["split"],
                    r["synthetic"],
                    r["step"],
                    r["subject"],
                    r["version"],
                    r["mask"],
                )
            )
        ].append(r)
    pooled = {
        k: dict(
            n_records=len(v),
            rmse_V=float(
                np.sqrt(sum(r["sse"] for r in v) / sum(r["count"] for r in v))
            ),
        )
        for k, v in groups.items()
    }
    if w.get("paired") and not formal:
        bucket = defaultdict(dict)
        for r in rows:
            k = (
                r["subject"],
                r["seed"],
                r["step"],
                r["version"],
                r["mask"],
                r["method"],
                r["split"],
            )
            require(r["group"] not in bucket[k], "同一配对单元有重复记录，请显式选择")
            bucket[k][r["group"]] = r["rmse_V"]
        for k, v in bucket.items():
            if "A0" in v:
                pairs[str(k)] = {g: x - v["A0"] for g, x in v.items() if g != "A0"}
    return db.put(
        "analysis",
        [*refs, prev, protocol],
        spec=w,
        version=db.get(prev, "analysis")["version"] + 1 if prev else 1,
        env=ENV,
        ids=refs,
        rows=rows,
        pooled=pooled,
        pairs=pairs,
        statistics=stats,
    )


def report(db, w, protocols):
    a = db.get(w["analysis"], "analysis")
    prev = w.get("previous")
    p = a["spec"].get("protocol")
    progress = tasks(db, protocols[p]) if p else []
    ids = set(a["ids"])
    executions = {e["execution"] for e in db.all("evaluation") if e["id"] in ids}
    runs = {r["run"] for r in a["rows"]}
    executions.update(m["execution"] for m in db.all("module") if m.get("run") in runs)

    return db.put(
        "report",
        [a["id"], p, prev, *executions],
        spec=w,
        version=db.get(prev, "report")["version"] + 1 if prev else 1,
        snapshot=dict(
            analysis=a,
            protocol=p,
            progress=progress,
            executions=list(executions),
            exceptions=[
                x["id"]
                for x in db.all("execution")
                if x["id"] in executions and x["status"] in ("failed", "interrupted")
            ],
        ),
        interpretation=w.get("notes", ""),
        env=ENV,
    )
