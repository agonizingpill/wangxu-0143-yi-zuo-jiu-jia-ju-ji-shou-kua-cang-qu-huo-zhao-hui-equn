import sys, time
from pathlib import Path
from tempfile import TemporaryDirectory
sys.path.insert(0, "/workspace")
from runtime import storage, dispatch
from domain import consignment_recall as recall
from domain import depots, agreements, lots, calendar_slots, pickups

def build(path):
    with storage.transaction(path) as conn:
        permits = []
        for i in range(12):
            d,a,l,s,p = (f"depot-{i:02d}", f"agree-{i:02d}", f"lot-{i:02d}", f"slot-{i:02d}", f"lift-{i:02d}")
            depots.apply(conn, {"ref": d, "branch": "石湾仓", "street_km": 12, "gate_cm": 210}, "operator")
            agreements.apply(conn, {"ref": a, "client": f"买家{i}", "minimum_price": 1, "sale_allowed": True, "depots": d}, "operator")
            lots.apply(conn, {"ref": l, "category": "desk", "material": "oak", "length_cm": 116, "depth_cm": 58, "ask": 10, "agreements": a}, "operator")
            calendar_slots.apply(conn, {"ref": s, "weekday": 4, "opening": 600, "finish": 840, "slots": 8, "depots": d}, "operator")
            pickups.apply(conn, {"ref": p, "team": "team-x", "safe_cm": 70, "max_weight_kg": 80, "lots": l, "calendar_slots": s}, "operator")
            permits.append(recall.reserve(conn, {"handoff": p, "day": "2026-12-10", "buyer": f"买家{i}", "vehicle_width_cm": 70, "lot_revision": 1}, "operator")["permit"])
    return permits

with TemporaryDirectory() as d:
    path = Path(d) / "c.sqlite3"
    permits = build(path)
    storage.connect(path).close()  # warm
    # individual invoke timings over 30 rounds
    slow = []
    for r in range(30):
        for per in permits:
            t = time.perf_counter()
            dispatch.invoke("verify-furniture-permit", {"permit": per}, "viewer", path)
            ms = (time.perf_counter()-t)*1000
            if ms > 3: slow.append((r, round(ms,2)))
    print("calls over 3ms:", slow)
