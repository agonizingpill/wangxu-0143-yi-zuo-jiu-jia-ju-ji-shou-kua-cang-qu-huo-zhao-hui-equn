import sys, time
from pathlib import Path
from tempfile import TemporaryDirectory
sys.path.insert(0, "/workspace")
from domain import depots, agreements, lots, calendar_slots, pickups
from domain import consignment_recall as recall
from runtime.storage import transaction, connect
from runtime import dispatch

def build(path):
    with transaction(path) as conn:
        permits = []
        for i in range(12):
            d, a, l, s, p = (f"depot-{i}", f"agree-{i}", f"lot-{i:02d}", f"slot-{i:02d}", f"lift-{i:02d}")
            depots.apply(conn, {"ref": d, "branch": "石湾仓", "street_km": 12, "gate_cm": 210}, "operator")
            agreements.apply(conn, {"ref": a, "client": f"buyer-{i}", "minimum_price": 1, "sale_allowed": True, "depots": d}, "operator")
            lots.apply(conn, {"ref": l, "category": "desk", "material": "oak", "length_cm": 116, "depth_cm": 58, "ask": 10, "agreements": a}, "operator")
            calendar_slots.apply(conn, {"ref": s, "weekday": 4, "opening": 600, "finish": 840, "slots": 8, "depots": d}, "operator")
            pickups.apply(conn, {"ref": p, "team": "team-x", "safe_cm": 70, "max_weight_kg": 80, "lots": l, "calendar_slots": s}, "operator")
            out = recall.reserve(conn, {"handoff": p, "day": "2026-12-10", "buyer": "b", "vehicle_width_cm": 70, "lot_revision": 1}, "operator")
            permits.append(out["permit"])
    return permits

with TemporaryDirectory() as d:
    path = Path(d) / "p.sqlite3"
    permits = build(path)
    N = 60
    # 1. full invoke
    t=time.perf_counter()
    for per in permits*5: dispatch.invoke("verify-furniture-permit", {"permit": per}, "viewer", path)
    print("invoke per call: %.2f ms" % ((time.perf_counter()-t)/60*1000))
    # 2. connect + verify only, no event, no BEGIN IMMEDIATE
    t=time.perf_counter()
    for _ in range(N):
        conn = connect(path)
        for per in permits: recall.verify(conn, {"permit": per}, "viewer")
        conn.close()
    print("connect+12 verify per round: %.2f ms" % ((time.perf_counter()-t)/N*1000))
    # 3. persistent conn, verify only
    conn = connect(path)
    t=time.perf_counter()
    for _ in range(N):
        for per in permits: recall.verify(conn, {"permit": per}, "viewer")
    print("persistent conn, 12 verify per round: %.3f ms" % ((time.perf_counter()-t)/N*1000))
    conn.close()
