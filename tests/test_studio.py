import torch, pytest
from eeg_transfer.session import Session, config
from eeg_transfer.registry import Registry


def small(**kwargs):
    return config(
        1,
        "A0",
        42,
        dict(
            synthetic=True, time=10, dim=8, layers=1, batch_size=1, steps=300, **kwargs
        ),
    )


def test_equivalence(tmp_path):
    db = Registry(tmp_path)

    def start():
        s = Session(db, small(), None)
        s.initialize()
        return s

    a = start()
    events = [a.advance()["event"] for _ in range(300)]
    a.save()
    score = a.score("random25")
    b = start()
    assert b.run["id"] != a.run["id"]
    first = [b.advance()["event"] for _ in range(200)]
    b.save()
    db = Registry(tmp_path)
    d = Session(db, small(), None)
    d.initialize(b.cp["id"], "continue")
    rest = [d.advance()["event"] for _ in range(300 - d.step)]
    d.save()
    assert len(rest) == 100 and first + rest == events
    for x, y in [(a.model, d.model), (a.optimizer, d.optimizer)]:
        torch.testing.assert_close(x.state_dict(), y.state_dict(), rtol=0, atol=0)
    e = d.score("random25")
    assert score["scores"] == e["scores"]
    f = d.score("random25")
    assert f["id"] != e["id"] and f["checkpoint"] == d.cp["id"]
    branch = Session(db, small(), None)
    branch.initialize(b.cp["id"], "branch")
    assert (
        branch.step == 200
        and branch.run["parent"] == d.run["id"]
        and db.get(d.run["id"])["step"] == 300
    )
    assert all(x["reason"] == "命中" for x in branch.cache)
    with pytest.raises(ValueError):
        db.remove(b.cp["id"])


from eeg_transfer.workbench import Workbench
import time


def wait(lab, i):
    for _ in range(1000):
        x = lab.db.get(i)
        if x["status"] not in ("running", "queued"):
            return x
        time.sleep(0.02)
    raise TimeoutError


def workflow():
    return dict(
        subjects=[1],
        groups=["A1"],
        seeds=[42],
        options=dict(time=10, synthetic=True, dim=8, layers=1, steps=8),
        modules=[
            dict(type=t) for t in ["preprocess", "split", "normalize", "plan", "init"]
        ]
        + [
            dict(type="train", target=3),
            dict(type="evaluate", storage="sample"),
            dict(type="train", target=8),
            dict(type="evaluate", method="outside14"),
            dict(type="collect"),
            dict(type="report"),
            dict(type="export"),
        ],
    )


def test_queue(tmp_path):
    lab = Workbench(tmp_path)
    db = lab.db
    w = workflow()
    for _ in range(2):
        x = wait(lab, lab.enqueue(w, False)["id"])
        assert x["status"] == "complete", x.get("error")
    assert len(db.all("run")) == 2
    assert all(a["seconds"] >= 0 for a in db.all("module"))
    assert len(lab.api(dict(op="tasks", id=list(lab.protocols)[1]))) == 54
    assert not any(
        t["run"] for t in lab.api(dict(op="tasks", id=list(lab.protocols)[0]))
    )
    assert lab.preview(w)[0]["preview"][0]["reason"] == "命中"
    w["options"]["time"] = 15
    assert lab.preview(w)[0]["preview"][0]["reason"] != "命中"
    e = db.all("evaluation")[0]
    assert e["step"] == 3 and db.get(e["checkpoint"])["step"] == 3
    assert len(lab.api(dict(op="wave", id=e["wave"]))) == 4
    f = lab.api(dict(op="folder", name="test"))["id"]
    lab.api(dict(op="edit", ids=[e["run"]], spec=dict(folder=f)))
    assert db.get(e["run"])["folder"] == f
    a = db.all("analysis")[0]
    i = db.put("execution", status="running", jobs=[], task=0)["id"]
    lab = Workbench(tmp_path)
    assert lab.db.get(i)["status"] == "interrupted"
    assert lab.api(dict(op="analysis", spec=dict(previous=a["id"])))["version"] == 2
    assert lab.db.get(a["id"]) == a


def test_pause_and_recover(tmp_path):
    lab = Workbench(tmp_path)
    w = workflow()
    w["options"]["steps"] = 300
    w["modules"] = [{"type": "init"}, {"type": "train", "target": 300, "interval": 100}]
    i = lab.enqueue(w, False)["id"]
    for _ in range(1000):
        if lab.db.all("loss"):
            break
        time.sleep(0.005)
    lab.api(dict(op="paused", id=i))
    x = wait(lab, i)
    assert x["status"] == "paused"
    assert 0 < lab.db.get(x["checkpoint"])["step"] < 300
    lab = Workbench(tmp_path)
    lab.api(dict(op="resume", id=i))
    assert wait(lab, i)["status"] == "complete"
    assert len(lab.db.all("loss")) == 300
    assert len(lab.db.all("run")) == 1
    rid = lab.db.all("run")[0]["id"]
    assert lab.api(dict(op="retention", id=rid, keep=2))


def test_protocol_metadata_only(tmp_path):
    # Fixture metadata only. No test-session data or scientific scores.
    from eeg_transfer.session import MANIFEST, ENV, digest, SUITE, LOCK

    lab = Workbench(tmp_path)
    db = lab.db
    c = config(1, "A0", 42, {})
    for step in (300, 500):
        r = db.put(
            "run",
            formal=True,
            config=c,
            step=step,
            env=ENV,
            protocol=digest([SUITE, LOCK]),
            version=MANIFEST["runs"][0]["data_sha256"],
        )
        cp = db.put("checkpoint", [r["id"]], run=r["id"], step=step)
        db.update(r["id"], latest=cp["id"])
    for p in lab.protocols:
        row = lab.api(dict(op="tasks", id=p))[0]
        assert row["status"] == "部分训练完成" and row["step"] == 300
        assert row["workflow"]["modules"][1]["target"] == 1000
        assert row["run"] != r["id"]
    with pytest.raises(ValueError):
        lab.api(
            dict(op="analysis", spec=dict(formal=True, protocol=list(lab.protocols)[0]))
        )


def test_safety(tmp_path):
    lab = Workbench(tmp_path)
    w = workflow()
    w["modules"] = [dict(type="evaluate")]
    with pytest.raises(ValueError):
        lab.preview(w)
    w["modules"] = [
        dict(type="init"),
        dict(type="train", target=8),
        dict(type="evaluate", split="test"),
    ]
    with pytest.raises(ValueError):
        lab.preview(w, True)
    s = Session(lab.db, small(), None)
    s.initialize()
    c = small(lr=0.002)
    with pytest.raises(ValueError):
        Session(lab.db, c, None).initialize(s.cp["id"], "continue")
    b = Session(lab.db, c, None)
    b.initialize(s.cp["id"], "branch")
    assert b.optimizer.param_groups[0]["lr"] == 0.002
    lab.db.file(b.cp).write_bytes(b"bad")
    with pytest.raises(ValueError):
        Session(lab.db, c, None).initialize(b.cp["id"], "continue")
