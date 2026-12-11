"""Per-round verify latency with the 12-table Thursday dataset."""
import sys, time, statistics
from pathlib import Path
from tempfile import TemporaryDirectory
sys.path.insert(0, "/workspace")
from domain import lots, pickups
from domain import consignment_recall as recall
from runtime import dispatch, storage

DOOR = 70
DAY = "2026-12-10"

def build(path):
    stations, permits = [], []
    for i in range(12):
        d,a,l,s,p = (f"depot-{i:02d}", f"agree-{i:02d}", f"lot-{i:02d}", f"slot-{i:02d}", f"lift-{i:02d}")
        dispatch.invoke("consignment-depot", {"ref": d, "branch": "石湾仓", "street_km": 12, "gate_cm": 210}, "operator", path)
        dispatch.invoke("consign-agreement", {"ref": a, "client": f"买家{i}", "minimum_price": 1, "sale_allowed": True, "depots": d}, "operator", path)
        dispatch.invoke("furniture-lot", {"ref": l, "category": "desk", "material": "oak", "length_cm": 116, "depth_cm": 58, "ask": 10, "agreements": a}, "operator", path)
        dispatch.invoke("pickup-slot", {"ref": s, "weekday": 4, "opening": 600, "finish": 840, "slots": 8, "depots": d}, "operator", path)
        dispatch.invoke("lift-check", {"ref": p, "team": "石湾两人组", "safe_cm": DOOR, "max_weight_kg": 80, "lots": l, "calendar_slots": s}, "operator", path)
        stations.append(p)
    with storage.transaction(path) as conn:
        for i, st in enumerate(stations):
            permits.append(recall.reserve(conn, {"handoff": st, "day": DAY, "buyer": f"买家{i}", "vehicle_width_cm": DOOR, "lot_revision": 1}, "operator")["permit"])
    return permits

with TemporaryDirectory() as d:
    path = Path(d) / "v.sqlite3"
    permits = build(path)
    rounds = []
    for r in range(30):
        t0 = time.perf_counter()
        for per in permits:
            dispatch.invoke("verify-furniture-permit", {"permit": per}, "viewer", path)
        rounds.append((time.perf_counter() - t0) * 1000)
    for r, ms in enumerate(rounds):
        print(f"round {r:2d}: {ms:6.2f} ms")
    print("median=%.2f max=%.2f under30=%d/30" % (statistics.median(rounds), max(rounds), sum(x < 30 for x in rounds)))
