"""A single worker owns the Torch RNG. Plans are immutable, step is the next event."""

import platform, random, time, json, gzip, tempfile
from pathlib import Path
import numpy as np
import torch
from . import bnci
from .registry import require
from .data import synthetic, load_npz, split_sessions, Standardizer
from .plans import digest, training_plans, evaluation_plan, evaluation_coverage
from .train import seed_all, update_schedule
from .models import build_model
from .masking import masked_mse
from .reconstruction import planned_batch, evaluate

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    return json.loads((ROOT / name).read_text())


SUITE = read("configs/rq1-suite.json")
MANIFEST = read("reports/phase3/rq1-manifest.json")
LOCK = read("reports/phase3/protocol-lock.json")
CODE = digest(
    {p.name: bnci.sha256(p) for p in sorted(Path(__file__).parent.glob("*.py"))}
)
ENV = dict(
    format=1,
    code=CODE,
    python=platform.python_version(),
    torch=str(torch.__version__),
    numpy=np.__version__,
    device="cuda" if torch.cuda.is_available() else "cpu",
    cuda=torch.version.cuda,
    gpus=[torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())],
)


def budget(c):
    g = c["group"]
    p = [1, 0.75, 0.5, 0.25][int(g[1])]
    return len(
        update_schedule(
            p,
            c["steps"],
            c["seed"],
            (
                "extra_8"
                if g.endswith("extra")
                else "exposure_matched" if g.endswith("exposure") else "mixed"
            ),
        )
    )


def config(subject, group, seed, options):
    require(
        subject in range(1, 10)
        and group in SUITE["groups"]
        and type(seed) == int
        and 0 <= seed < 2**32,
        "受试者、组或种子无效",
    )
    require(
        set(options)
        <= set(
            "steps dim layers patch_size model_version lr weight_decay split_seed time stride batch_size synthetic".split()
        ),
        "未知训练参数",
    )
    c = dict(
        SUITE["template"], subject=subject, group=group, seed=seed, synthetic=False
    )
    c.update(options)
    for k in "steps dim layers patch_size time stride batch_size".split():
        require(type(c[k]) == int and 0 < c[k] <= 100000, "无效 " + k)
    require(
        c["model_version"] in ("v1", "v2")
        and c["dim"] % 4 == 0
        and c["time"] <= 1000
        and c["lr"] > 0
        and c["weight_decay"] >= 0
        and type(c["synthetic"]) == bool
        and type(c["split_seed"]) == int
        and c["split_seed"] >= 0,
        "模型或训练参数无效",
    )
    require(not c["synthetic"] or subject == 1, "模拟数据仅 S01")
    return c


def key(c):
    return c["subject"], c["seed"], c["group"]


def official(c, data):
    return (
        not c["synthetic"]
        and LOCK["ready_for_formal_run"]
        and SUITE == MANIFEST["suite_config"]
        and all(c[k] == v for k, v in SUITE["template"].items())
        and all(
            c[k] == v
            for k, v in {
                **LOCK["fixed_hyperparameters"],
                **LOCK["architecture"],
            }.items()
        )
        and any(key(r) == key(c) and data == r["data_sha256"] for r in MANIFEST["runs"])
    )


def compatible(old, new, mode):
    return (
        old == new
        or mode == "branch"
        and dict(old, lr=new["lr"], weight_decay=new["weight_decay"]) == new
    )


class Session:
    def __init__(self, db, c, execution):
        self.db = db
        self.c = c
        self.execution = execution
        self.assets = {}
        self.cache = []
        self.run = None
        self.cp = None
        self.step = 0
        self.raw = db.path / "raw"
        self.sub = c["subject"]
        self.local = ROOT / f"data/processed/S{self.sub:02d}.npz"

    def cached(self, name, params, make, write, load, force=False, preview=False):
        start = time.monotonic()
        db = self.db
        h = digest([name, ENV, params])
        reason = "无兼容输入、参数或版本" if not force else "强制重算"
        if not force:
            for x in reversed(db.all("artifact")):
                if x["key"] == h and not x.get("deleted"):
                    try:
                        p = db.file(x)
                    except ValueError:
                        reason = "文件校验失败"
                        continue
                    result = None if preview else load(p)
                    reason = "命中"
                    break
        if reason != "命中":
            if preview:
                return dict(stage=name, reason=reason)
            result = make()
            x = db.blob(
                "artifact",
                lambda p: write(p, result),
                list(self.assets.values()),
                stage=name,
                key=h,
                params=params,
                env=ENV,
            )
        log = dict(
            stage=name, id=x["id"], reason=reason, seconds=time.monotonic() - start
        )
        self.cache.append(log)
        self.assets[name] = x["id"]
        return log if preview else result

    def source(self):
        if self.c["synthetic"]:
            return "synthetic-v1"
        if self.local.exists() and not getattr(self, "use_raw", False):
            return bnci.sha256(self.local)
        if not (self.raw / f"A{self.sub:02d}T.mat").exists():
            self.raw = ROOT / "data/raw"
        files = [self.raw / f"A{self.sub:02d}{s}.mat" for s in "TE"]
        require(
            all(p.exists() and p.stat().st_size > 1000 for p in files),
            "缺少真实数据，请先下载（Git LFS 指针不可用）",
        )
        hashes = [bnci.sha256(p) for p in files]
        require(
            hashes
            == [
                f["sha256"]
                for f in read(f"reports/phase3/data/S{self.sub:02d}.json")["files"]
            ],
            "原始数据校验失败",
        )
        return hashes

    def data_stage(self, stage, force=False, preview=False):
        c = self.c
        if stage == "download":
            self.raw = self.db.path / "raw"
            self.use_raw = True
            files = bnci.download(self.sub, self.raw)
            self.source()
            return files
        if stage == "check":
            return self.source()
        if stage == "preprocess":
            source = self.source()

            def make():
                if c["synthetic"]:
                    return synthetic(time=c["time"])
                if isinstance(source, str):
                    return load_npz(self.local)
                with tempfile.TemporaryDirectory() as d:
                    p = Path(d) / "data.npz"
                    bnci.prepare(self.sub, self.raw, p, Path(d) / "audit.json")
                    return load_npz(p)

            def write(p, data):
                with p.open("wb") as f:
                    bnci.save_trials(f, data)

            result = self.cached(
                stage,
                [source, self.sub, c["time"] if c["synthetic"] else None],
                make,
                write,
                load_npz,
                force,
                preview,
            )
            if not preview:
                self.data = result
                require(set(result.subject) == {f"S{self.sub:02d}"}, "数据受试者不匹配")
                self.version = self.db.get(self.assets[stage])["sha"]
            return result

        def write(p, value):
            with gzip.open(p, "wt") as f:
                json.dump(value, f)

        def load(p):
            with gzip.open(p, "rt") as f:
                return json.load(f)

        if stage == "split":

            def split():
                lookup = {
                    (s, t): i
                    for i, (s, t) in enumerate(zip(self.data.session, self.data.trial))
                }
                return [
                    [lookup[s, t] for s, t in zip(d.session, d.trial)]
                    for d in split_sessions(self.data, seed=c["split_seed"])
                ]

            ids = self.cached(
                stage,
                [self.assets["preprocess"], c["split_seed"]],
                split,
                write,
                load,
                force,
                preview,
            )
            if not preview:
                self.train, self.val, self.test = [
                    self.data.take(np.array(i)) for i in ids
                ]
            return ids
        if stage == "normalize":

            def fit():
                n = Standardizer().fit(self.train)
                return [n.mean.tolist(), n.std.tolist(), str(n.mean.dtype)]

            v = self.cached(
                stage, self.assets["split"], fit, write, load, force, preview
            )
            if not preview:
                self.norm = Standardizer()
                self.norm.mean, self.norm.std = [
                    np.asarray(a, dtype=v[2]) for a in v[:2]
                ]
            return v
        args = [c[k] for k in ("steps", "batch_size", "time", "stride", "seed")]
        plans = self.cached(
            stage,
            [self.assets["split"], args],
            lambda: training_plans(self.train, *args),
            write,
            load,
            force,
            preview,
        )
        if not preview:
            self.events = plans["groups"][c["group"]]
            self.signature = self.signature_for(c)
        return plans

    def prepare(self):
        for stage in ("preprocess", "split", "normalize", "plan"):
            if stage not in self.assets:
                self.data_stage(stage)

    def signature_for(self, c):
        return digest(
            [
                ENV,
                c,
                self.version,
                digest(self.events),
                self.norm.mean.tolist(),
                self.norm.std.tolist(),
            ]
        )

    def initialize(self, checkpoint=None, mode="fresh"):
        self.prepare()
        c = self.c
        db = self.db
        seed_all(c["seed"])
        torch.set_num_threads(1)
        self.model = build_model(c).to(ENV["device"])
        self.optimizer = torch.optim.AdamW(
            self.model.parameters(), lr=c["lr"], weight_decay=c["weight_decay"]
        )
        initial = digest(
            {k: v.detach().cpu().tolist() for k, v in self.model.state_dict().items()}
        )
        parent = None
        self.step = 0
        if checkpoint:
            cp = db.get(checkpoint, "checkpoint")
            parent = db.get(cp["run"], "run")
            require(
                cp["signature"] == self.signature_for(parent["config"])
                and compatible(parent["config"], c, mode),
                "配置、计划、数据或代码不兼容",
            )
            state = torch.load(db.file(cp), map_location="cpu", weights_only=True)
            require(
                state["signature"] == cp["signature"]
                and state["step"] == cp["step"]
                and state["config"] == parent["config"],
                "检查点内容不兼容",
            )
            self.model.load_state_dict(state["model"])
            self.optimizer.load_state_dict(state["optimizer"])
            if mode == "branch":
                for group in self.optimizer.param_groups:
                    group.update(lr=c["lr"], weight_decay=c["weight_decay"])
            random.setstate(state["python"])
            torch.set_rng_state(state["torch"])
            ns = state["numpy"]
            np.random.set_state((ns[0], np.array(ns[1], dtype=np.uint32), *ns[2:]))
            if torch.cuda.is_available():
                torch.cuda.set_rng_state_all(state["cuda"])
            self.step = cp["step"]
            self.cp = cp
            if mode != "branch":
                require(
                    mode == "evaluate" or parent["latest"] == checkpoint,
                    "续训必须使用最新检查点",
                )
                self.run = parent
                return
        self.run = db.put(
            "run",
            [*self.assets.values(), checkpoint, self.execution],
            config=c,
            env=ENV,
            assets=self.assets.copy(),
            version=self.version,
            signature=self.signature,
            initial=initial,
            parent=parent and parent["id"],
            origin=checkpoint,
            step=self.step,
            formal=not parent and official(c, self.version),
            protocol=digest([SUITE, LOCK]),
            name=f"S{self.sub:02d} · {c['group']} · {c['seed']}",
        )
        self.save()

    def save(self):
        ns = np.random.get_state()
        state = dict(
            config=self.c,
            signature=self.signature,
            env=ENV,
            step=self.step,
            assets=self.assets,
            model=self.model.state_dict(),
            optimizer=self.optimizer.state_dict(),
            python=random.getstate(),
            numpy=(ns[0], ns[1].tolist(), *ns[2:]),
            torch=torch.get_rng_state(),
            cuda=torch.cuda.get_rng_state_all() if torch.cuda.is_available() else [],
        )
        rid = self.run["id"]
        self.cp = self.db.blob(
            "checkpoint",
            lambda p: torch.save(state, p),
            [rid, self.execution],
            run=rid,
            step=self.step,
            signature=self.signature,
            execution=self.execution,
        )
        self.run = self.db.update(rid, latest=self.cp["id"], step=self.step)

    def advance(self):
        t = time.monotonic()
        event = self.events[self.step]
        b = planned_batch(
            self.train,
            self.norm,
            event["samples"],
            event["montage"],
            self.c["time"],
            ENV["device"],
        )
        pred = self.model(**{k: v for k, v in b.items() if k != "target"})
        loss = masked_mse(
            pred, b["target"], b["availability_mask"], b["reconstruction_mask"]
        )
        self.optimizer.zero_grad(set_to_none=True)
        loss.backward()
        grad = torch.sqrt(
            sum(
                p.grad.detach().square().sum()
                for p in self.model.parameters()
                if p.grad is not None
            )
        )
        require(torch.isfinite(loss) and torch.isfinite(grad), "非有限损失或梯度")
        self.optimizer.step()
        self.step += 1
        return dict(
            step=self.step,
            event=digest(event),
            loss=loss.item(),
            gradient=grad.item(),
            seconds=time.monotonic() - t,
        )

    def score(self, method, split="validation", storage="stats"):
        start = time.monotonic()
        c = self.c
        require(
            split == "validation"
            or (split == "test" and self.run["formal"] and self.step == budget(c)),
            "E 仅用于正式终点",
        )
        if split == "test":
            first = next(
                r
                for r in self.db.all("run")
                if r["formal"]
                and r["env"] == ENV
                and r["config"] == c
                and r["protocol"] == self.run["protocol"]
            )
            require(first["id"] == self.run["id"], "只允许首次合规实例使用 E")
        data = self.val if split == "validation" else self.test
        seeds = c["evaluation_seeds"] if method == "random25" else [0]
        params = [self.assets["split"], split, method, c["time"], c["stride"], seeds]

        def write(p, v):
            with gzip.open(p, "wt") as f:
                json.dump(v, f)

        def load(p):
            with gzip.open(p, "rt") as f:
                return json.load(f)

        plan = self.cached(
            "mask",
            params,
            lambda: evaluation_plan(data, c["time"], c["stride"], seeds, method),
            write,
            load,
        )
        if self.run["formal"]:
            require(
                digest(plan)
                == MANIFEST["evaluation_hashes"][str(self.sub)][split + "_" + method],
                "评价计划不符合协议",
            )
            if method == "random25":
                evaluation_coverage(plan, c["minimum_evaluation_coverage"][split])
        trials = {}
        waves = []

        def observe(samples, pred, target, mask):
            p = pred.cpu().numpy().astype(float)
            t = target.cpu().numpy().astype(float)
            m = mask.cpu().numpy()
            delta = (p - t) * self.norm.std
            for i, s in enumerate(samples):
                row = trials.setdefault(str(s["trial"]), [0.0, 0])
                row[0] += float((delta[i][m[i]] ** 2).sum())
                row[1] += int(m[i].sum())
                if storage == "full" or storage == "sample" and not waves:
                    waves.append(
                        np.stack(
                            [
                                t[i] * self.norm.std[0] + self.norm.mean[0],
                                p[i] * self.norm.std[0] + self.norm.mean[0],
                                m[i],
                                delta[i],
                            ]
                        )
                    )

        scores = evaluate(
            self.model,
            data,
            self.norm,
            plan,
            c["evaluation_batch_size"],
            ENV["device"],
            observe,
        )
        wave = None
        if waves:

            def dump(p):
                with p.open("wb") as f:
                    np.savez_compressed(f, waves=np.stack(waves))

            wave = self.db.blob("wave", dump, [self.cp["id"]])["id"]
        mask = self.assets["mask"]
        rid = self.run["id"]
        cp = self.cp["id"]
        return self.db.put(
            "evaluation",
            [rid, cp, mask, wave, self.execution],
            run=rid,
            checkpoint=cp,
            step=self.step,
            execution=self.execution,
            version=self.version,
            env=ENV,
            method=method,
            split=split,
            seeds=seeds,
            mask=mask,
            scores=scores,
            trials=trials,
            wave=wave,
            storage=storage,
            seconds=time.monotonic() - start,
            status="complete",
        )
