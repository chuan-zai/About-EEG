"""Authenticated console service, one serial worker per project."""

import itertools, time, threading, shutil
from collections import Counter
import numpy as np
from .registry import Registry, require, encode
from .session import Session, MANIFEST, SUITE, ENV, config, compatible, budget, official
from .evidence import tasks, analysis, report, protocols

STAGES = "download check preprocess split normalize plan init load train save evaluate collect statistics report export".split()


class Workbench:
    def __init__(self, path):
        self.db = db = Registry(path)
        self.busy = False
        self.signals = {}
        for kind in ("execution", "module"):
            for x in db.all(kind):
                if x["status"] in ("queued", "running"):
                    db.update(x["id"], status="interrupted", ended=time.time())
        self.protocols = protocols(db)

    def preview(self, w, confirm=False):
        db = self.db
        steps = [m for m in w["modules"] if m.get("enabled", True)]
        require(steps, "空流程")
        require(
            len(w["subjects"]) * len(w["groups"]) * len(w["seeds"]) <= 1000, "矩阵过大"
        )
        result = []
        for subject, group, seed in itertools.product(
            w["subjects"], w["groups"], w["seeds"]
        ):
            c = config(subject, group, seed, w.get("options", {}))
            s = Session(db, c, None)
            model = False
            step = 0
            readonly = False
            logs = []
            eligible = False
            source = None
            has_data = False
            cold = False
            download = False
            ev = False
            an = False
            for m in steps:
                k = m["type"]
                require(k in STAGES, "未知模块")
                if k == "download":
                    require(not model and not s.assets, "请在处理前下载")
                    require(not c["synthetic"], "模拟模式无需下载")
                    download = True
                if k in STAGES[1:8] and not has_data and not download:
                    source = s.source()
                    has_data = True
                    if isinstance(source, str) and not c["synthetic"]:
                        require(len(source) == 64, "数据校验失败")
                if k in STAGES[2:6]:
                    require(not model, "加载模型后不能更换数据")
                    if m.get("force"):
                        for stage in STAGES[STAGES.index(k) : 6]:
                            s.assets.pop(stage, None)
                    if not download and not cold:
                        for stage in STAGES[2 : STAGES.index(k) + 1]:
                            if stage not in s.assets:
                                log = s.data_stage(
                                    stage, m.get("force", False) and stage == k, True
                                )
                                logs.append(log)
                                if "id" not in log:
                                    cold = True
                                    logs.extend(
                                        dict(stage=down, reason="等待上游资产")
                                        for down in STAGES[STAGES.index(stage) + 1 : 6]
                                    )
                                    break
                if k in ("init", "load"):
                    model = True
                    step = 0
                    readonly = False
                    eligible = official(c, source) if isinstance(source, str) else False
                    if not isinstance(source, str):
                        eligible = any(
                            r["subject"] == subject and official(c, r["data_sha256"])
                            for r in MANIFEST["runs"]
                            if r["seed"] == seed and r["group"] == group
                        )
                    if k == "load":
                        cp = db.get(m["checkpoint"], "checkpoint")
                        r = db.get(cp["run"], "run")
                        require(
                            compatible(r["config"], c, m["mode"]) and r["env"] == ENV,
                            "配置或环境不兼容",
                        )
                        db.file(cp)
                        eligible = eligible and r["formal"] and m["mode"] != "branch"
                        if isinstance(source, str) and not c["synthetic"]:
                            require(source == r["version"], "派生数据版本已更改")
                        step = cp["step"]
                        mode = m["mode"]
                        require(
                            mode in ("branch", "continue", "evaluate")
                            and (mode != "continue" or cp["id"] == r["latest"]),
                            "请选择最新检查点或分支",
                        )
                        readonly = mode == "evaluate"
                    if not download and not cold:
                        for stage in STAGES[2:6]:
                            if stage not in s.assets:
                                log = s.data_stage(stage, False, True)
                                logs.append(log)
                                if "id" not in log:
                                    cold = True
                                    logs.extend(
                                        dict(stage=down, reason="等待上游资产")
                                        for down in STAGES[STAGES.index(stage) + 1 : 6]
                                    )
                                    break
                if k in ("train", "save", "evaluate"):
                    require(model, "需初始化模型或加载检查点")
                if k == "save":
                    require(not readonly, "历史评价模式不可保存")
                if k == "train":
                    require(
                        not readonly
                        and type(m["target"]) == int
                        and step <= m["target"] <= budget(c)
                        and type(m.get("interval", 0)) == int
                        and m.get("interval", 0) >= 0,
                        "累计目标越界或只读检查点",
                    )
                    logs.append(
                        dict(
                            completed=step,
                            additional=m["target"] - step,
                            target=m["target"],
                            reference=budget(c),
                        )
                    )
                    step = m["target"]
                if k == "evaluate":
                    ev = True
                    require(
                        m.get("method", "random25") in ("random25", "outside14")
                        and m.get("storage", "stats") in ("stats", "sample", "full")
                        and m.get("split", "validation") in ("test", "validation"),
                        "评价参数错误",
                    )
                    if m.get("split") == "test":
                        require(
                            confirm and step == budget(c) and eligible,
                            "E 仅限确认后的正式终点",
                        )
                if k in ("collect", "statistics"):
                    require(ev, "需要评价")
                    an = True
                if k == "export":
                    require(ev, "导出需要评价")
                if k == "report":
                    require(an, "需要结果整理或统计")
            result.append(
                dict(
                    config=c,
                    modules=steps,
                    preview=logs,
                    reference=budget(c),
                    newRuns=sum(
                        m["type"] == "init"
                        or m["type"] == "load"
                        and m["mode"] == "branch"
                        for m in steps
                    ),
                )
            )
        require(0 < len(result) <= 1000, "任务数量无效")
        return result

    def enqueue(self, w, confirm):
        jobs = self.preview(w, confirm)
        db = self.db
        flow = self.version("workflow", w, w.get("previous"))
        x = db.put(
            "execution",
            [flow["id"]],
            workflow=flow["id"],
            env=ENV,
            jobs=jobs,
            status="queued",
            task=0,
            cursor=0,
            evaluations=[],
            checkpoint=None,
            readonly=False,
        )
        self.start()
        return x

    def version(self, kind, w, prev):
        refs = [
            m["checkpoint"] for m in w.get("modules", []) if m.get("type") == "load"
        ]
        return self.db.put(
            kind,
            [*refs, prev],
            spec=w,
            previous=prev,
            version=self.db.get(prev, kind)["version"] + 1 if prev else 1,
        )

    def start(self):
        with self.db.lock:
            if not self.busy:
                self.busy = True
                threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        db = self.db
        while True:
            with db.lock:
                x = next(
                    (e for e in db.all("execution") if e["status"] == "queued"), None
                )
                if not x:
                    self.busy = False
                    return
                i = x["id"]
                db.update(
                    i, status="running", started=time.time(), error=None, ended=None
                )
            try:
                self.execute(x)
            except Exception as exc:
                db.update(i, status="failed", error=repr(exc), ended=time.time())
            finally:
                self.signals.pop(i, None)

    def execute(self, x):
        db = self.db
        i = x["id"]
        for j in range(x["task"], len(x["jobs"])):
            job = x["jobs"][j]
            s = Session(db, job["config"], i)
            if x["checkpoint"]:
                cp = db.get(x["checkpoint"], "checkpoint")
                latest = db.get(cp["run"], "run")["latest"]
                if not x["readonly"] and db.get(latest)["execution"] == i:
                    x["checkpoint"] = latest
                s.initialize(
                    x["checkpoint"], "evaluate" if x["readonly"] else "continue"
                )
            for n in range(x["cursor"], len(job["modules"])):
                m = job["modules"][n]
                k = m["type"]
                before = time.time()
                a = db.put(
                    "module",
                    [i],
                    execution=i,
                    task=j,
                    index=n,
                    module=k,
                    status="running",
                    started=before,
                )
                output = None
                changes = {}
                status = "complete"
                try:
                    if k in STAGES[:2]:
                        output = s.data_stage(k)
                    elif k in STAGES[2:6]:
                        for stage in STAGES[2 : STAGES.index(k) + 1]:
                            if stage not in s.assets or stage == k:
                                if stage in s.assets:
                                    for downstream in STAGES[STAGES.index(stage) : 6]:
                                        s.assets.pop(downstream, None)
                                s.data_stage(
                                    stage,
                                    m.get("force", False) if stage == k else False,
                                )
                        output = s.assets[k]
                    elif k in ("init", "load"):
                        s.initialize(
                            m.get("checkpoint") if k == "load" else None,
                            m.get("mode", "fresh"),
                        )
                        changes.update(readonly=m.get("mode") == "evaluate")
                    elif k == "train":
                        row = None
                        total_seconds = 0.0
                        count = 0
                        interval = m.get("interval", 0)
                        while s.step < m["target"]:
                            row = s.advance()
                            count += 1
                            total_seconds += row["seconds"]
                            db.update(
                                a["id"],
                                progress=dict(**row, average=total_seconds / count),
                            )
                            db.put(
                                "loss",
                                [s.run["id"], a["id"]],
                                run=s.run["id"],
                                execution=i,
                                **row,
                            )
                            if (
                                self.signals.get(i)
                                or interval
                                and s.step % interval == 0
                            ):
                                s.save()
                                db.update(i, checkpoint=s.cp["id"])
                                if self.signals.get(i) == "save":
                                    self.signals.pop(i, None)
                                if self.signals.get(i):
                                    break
                        if s.step != s.cp["step"]:
                            s.save()
                    elif k == "save":
                        s.save()
                    elif k == "evaluate":
                        e = s.score(
                            m.get("method", "random25"),
                            m.get("split", "validation"),
                            m.get("storage", "stats"),
                        )
                        output = e["id"]
                        changes["evaluations"] = x["evaluations"] + [output]
                    elif k in ("collect", "statistics"):
                        output = analysis(
                            db,
                            dict(
                                ids=x["evaluations"],
                                name=k,
                                group=m.get("group", "group"),
                                paired=k == "statistics",
                            ),
                        )["id"]
                        changes["analysis"] = output
                    elif k == "report":
                        output = report(
                            db,
                            dict(analysis=x["analysis"], notes=m.get("notes", "")),
                            self.protocols,
                        )["id"]
                    elif k == "export":
                        output = db.blob(
                            "export",
                            lambda p: p.write_text(
                                encode([db.get(e) for e in x["evaluations"]]),
                                encoding="utf8",
                            ),
                            x["evaluations"],
                        )["id"]
                except Exception as exc:
                    status = "failed"
                    output = repr(exc)
                    if k == "train" and s.cp and s.step != s.cp["step"]:
                        # Never serialize an optimizer midway through a failed update.
                        if row and row["step"] == s.step:
                            s.save()
                            db.update(i, checkpoint=s.cp["id"])
                    raise
                finally:
                    end = time.time()
                    rid = s.run and s.run["id"]
                    cp = s.cp and s.cp["id"]
                    db.update(
                        a["id"],
                        [rid, *s.assets.values()],
                        run=rid,
                        checkpoint=cp,
                        ended=end,
                        seconds=end - before,
                        status=(
                            "paused"
                            if status == "complete"
                            and k == "train"
                            and s.step < m["target"]
                            else status
                        ),
                        output=output,
                        cache=s.cache,
                    )
                    s.cache = []
                signal = self.signals.get(i)
                x = db.update(
                    i,
                    [rid],
                    cursor=n if k == "train" and s.step < m["target"] else n + 1,
                    checkpoint=cp,
                    **changes,
                )
                if signal in ("paused", "cancelled"):
                    db.update(i, status=signal, ended=time.time())
                    return
            x = db.update(
                i,
                task=j + 1,
                cursor=0,
                checkpoint=None,
                readonly=False,
                evaluations=[],
                analysis=None,
            )
        db.update(i, status="complete", ended=time.time())

    def state(self):
        db = self.db
        objects = []
        storage = Counter()
        last = {}
        for x in db.overview():
            if x.get("deleted"):
                continue
            kind = x["kind"]
            if kind == "module" and x.get("progress"):
                last[x["execution"]] = x["progress"]
            storage[x.get("stage", kind)] += x.get("size", len(encode(x).encode()))
            if kind == "execution":
                jobs = x.pop("jobs")
                x.update(
                    total=len(jobs),
                    current=jobs[x["task"]] if x["task"] < len(jobs) else None,
                )
            if kind == "evaluation":
                x["overall"] = x.pop("scores")["overall"]
                x.pop("trials")
            if kind == "report":
                x.pop("snapshot", None)
            objects.append(x)
        storage["raw"] = sum(p.stat().st_size for p in (db.path / "raw").glob("*.mat"))
        storage["total_disk_bytes"] = sum(
            p.stat().st_size for p in db.path.rglob("*") if p.is_file()
        )
        hardware = dict(free=shutil.disk_usage(db.path).free)
        try:
            import psutil

            hardware.update(
                cpu=psutil.cpu_percent(), ram=psutil.virtual_memory().percent
            )
        except ImportError:
            pass
        if ENV["device"] == "cuda":
            import torch

            hardware.update(cuda_bytes=torch.cuda.memory_allocated())
            try:
                hardware["gpu"] = torch.cuda.utilization()
            except (RuntimeError, ImportError, AttributeError):
                pass
        return dict(
            objects=objects,
            last=last,
            hardware=hardware,
            storage=storage,
            groups=SUITE["groups"],
            env=ENV,
        )

    def api(self, b):
        db = self.db
        op = b["op"]
        i = b.get("id")
        w = b.get("spec", {})
        if op == "positions":
            import mne
            from .data import CHANNELS

            pos = mne.channels.make_standard_montage("standard_1005").get_positions()[
                "ch_pos"
            ]
            return {k: pos[k][:2].tolist() for k in CHANNELS}
        if op == "state":
            return self.state()
        if op == "detail":
            return db.inspect(i)
        if op == "loss":
            return [x for x in db.all("loss") if x["run"] == i]
        if op == "preview":
            return self.preview(w, b.get("confirm") is True)
        if op == "enqueue":
            return self.enqueue(w, b.get("confirm") is True)
        if op in ("batch_preview", "batch"):
            requested = b["workflows"]
            require(
                0 < len(requested) <= 270 and b.get("confirm") is True,
                "请确认所选正式任务",
            )
            pending = [
                t["workflow"]
                for t in tasks(db, self.protocols[i])
                if t["missing"] and t["status"] != "需要人工确认"
            ]
            for w in requested:
                require(w in pending, "方案进度已变化，请刷新")
                pending.remove(w)
            if op == "batch_preview":
                return [self.preview(w, True)[0] for w in requested]
            for w in requested:
                self.preview(w, True)
            return [self.enqueue(w, True)["id"] for w in requested]
        if op == "template":
            require(
                isinstance(w, dict) and isinstance(w.get("modules"), list), "缺少模块"
            )
            for m in w["modules"]:
                require(m["type"] in STAGES, "未知模块")
                if m["type"] == "load":
                    db.get(m["checkpoint"], "checkpoint")
            return self.version("workflow", w, i)
        if op == "tasks":
            return tasks(db, self.protocols[i])
        if op == "analysis":
            return analysis(db, w)
        if op == "report":
            return report(db, w, self.protocols)
        if op == "folder":
            if i:
                db.get(i, "folder")
            return db.put("folder", [i], name=b["name"], folder=i)
        if op == "edit":
            require(
                set(w) <= {"folder", "name", "tags", "notes", "archived", "purpose"},
                "只可编辑分类信息",
            )
            if w.get("folder"):
                db.get(w["folder"], "folder")
            for target in b["ids"]:
                obj = db.get(target)
                require(obj["kind"] in ("folder", "run", "artifact"), "不可修改")
                require(
                    obj["kind"] != "folder" or "folder" not in w, "目录仅支持重命名"
                )
                db.update(target, [w.get("folder")], **w)
            return {}
        if op == "retention":
            with db.lock:
                require(not self.busy, "请等待队列空闲")
                keep = int(b["keep"])
                require(keep >= 1, "至少保留最近一次")
                r = db.get(i, "run")
                active = {x.get("checkpoint") for x in db.all("execution")}
                old = [
                    x
                    for x in db.all("checkpoint")
                    if x["run"] == i and not x.get("deleted")
                ][:-keep]
                candidates = [
                    x["id"]
                    for x in old
                    if x["id"] not in active
                    and x["id"] != r["latest"]
                    and not db.inspect(x["id"])["usedBy"]
                ]
                if b.get("confirm") is True:
                    require(candidates == b["candidates"], "引用发生变化")
                    for cp in candidates:
                        db.remove(cp)
                    db.update(i, keep=keep)
                return candidates
        if op == "delete":
            with db.lock:
                require(
                    not self.busy and b.get("confirm") is True, "请在空闲时确认删除"
                )
                require(
                    not any(
                        x.get("latest") == i or x.get("checkpoint") == i
                        for x in db.all("run") + db.all("execution")
                    ),
                    "当前恢复点不可删除",
                )
                db.remove(i)
                return {}
        if op == "wave":
            x = db.get(i, "wave")
            with np.load(db.file(x)) as z:
                return z["waves"][
                    int(b.get("sample", 0)), :, int(b.get("channel", 0))
                ].tolist()
        if op in ("paused", "cancelled", "resume", "save"):
            with db.lock:
                x = db.get(i, "execution")
                if op == "resume":
                    require(
                        x["status"] in ("failed", "paused", "interrupted"),
                        "状态不允许恢复",
                    )
                    require(x.get("env") == ENV, "运行环境或代码版本变化，不能直接恢复")
                    db.update(i, status="queued")
                    self.start()
                elif x["status"] == "queued" and op == "cancelled":
                    db.update(i, status=op, ended=time.time())
                else:
                    require(x["status"] == "running", "任务未运行")
                    self.signals[i] = op
                return {}
        raise ValueError("未知操作")
