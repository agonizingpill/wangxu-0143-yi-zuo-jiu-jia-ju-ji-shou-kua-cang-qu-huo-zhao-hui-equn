import sys, time, threading
from pathlib import Path
from tempfile import TemporaryDirectory
sys.path.insert(0, "/workspace")
from runtime import storage, dispatch
from domain import consignment_recall as recall
from domain import depots, agreements, lots, calendar_slots, pickups  # noqa: F401

def build(path):
    stations, permits = [], []
    for i in range(12):
        d,a,l,s,p = (f"depot-{i:02d}", f"agree-{i:02d}", f"lot-{i:02d}", f"slot-{i:02d}", f"lift-{i:02d}")
        depots_apply = depots.apply
        with storage.transaction(path) as conn:
            depots.apply(conn, {"ref": d, "branch": "石湾仓", "street_km": 12, "gate_cm": 210}, "operator")
        dispatch.invoke("consign-agreement", {"ref": a, "client": f"买家{i}", "minimum_price": 1, "sale_allowed": True, "depots": d}, "operator", path)
        dispatch.invoke("furniture-lot", {"ref": l, "category": "desk", "material": "oak", "length_cm": 116, "depth_cm": 58, "ask": 10, "agreements": a}, "operator", path)
        dispatch.invoke("pickup-slot", {"ref": s, "weekday": 4, "opening": 600, "finish": 840, "slots": 8, "depots": d}, "operator", path)
        dispatch.invoke("lift-check", {"ref": p, "team": "team-x", "safe_cm": 70, "max_weight_kg": 80, "lots": l, "calendar_slots": s}, "operator", path)
        stations.append(p)
    with storage.transaction(path) as conn:
        for i, st in enumerate(stations):
            permits.append(recall.reserve(conn, {"handoff": st, "day": "2026-12-10", "buyer": f"买家{i}", "vehicle_width_cm": 70, "lot_revision": 1}, "operator")["permit"])
    return permits

with TemporaryDirectory() as d:
    path = Path(d) / "x.sqlite3"
    permits = build(path)
    errors = []
    rounds = []
    lock = threading.Lock()
    def worker():
        try:
            for _ in range(10):
                t0 = time.perf_counter()
                for per in permits:
                    out = dispatch.invoke("verify-furniture-permit", {"permit": per}, "viewer", path)
                    assert out["status"] == "collectable", out
                with lock:
                    rounds.append((time.perf_counter()-t0)*1000)
        except Exception as exc:
            with lock:
                errors.append(exc)
    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads: t.start()
    for t in threads: t.join()
    print("errors:", errors)
    print("rounds:", len(rounds), "max=%.2fms under30=%d/%d" % (max(rounds), sum(r < 30 for r in rounds), len(rounds)))
