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
            d,a,l,s,p = (f"depot-{i}", f"agree-{i}", f"lot-{i:02d}", f"slot-{i:02d}", f"lift-{i:02d}")
            depots.apply(conn, {"ref": d, "branch": "石湾仓", "street_km": 12, "gate_cm": 210}, "operator")
            agreements.apply(conn, {"ref": a, "client": f"buyer-{i}", "minimum_price": 1, "sale_allowed": True, "depots": d}, "operator")
            lots.apply(conn, {"ref": l, "category": "desk", "material": "oak", "length_cm": 116, "depth_cm": 58, "ask": 10, "agreements": a}, "operator")
            calendar_slots.apply(conn, {"ref": s, "weekday": 4, "opening": 600, "finish": 840, "slots": 8, "depots": d}, "operator")
            pickups.apply(conn, {"ref": p, "team": "team-x", "safe_cm": 70, "max_weight_kg": 80, "lots": l, "calendar_slots": s}, "operator")
            permits.append(recall.reserve(conn, {"handoff": p, "day": "2026-12-10", "buyer": f"buyer-{i}", "vehicle_width_cm": 70, "lot_revision": 1}, "operator")["permit"])
    return permits

with TemporaryDirectory() as d:
    path = Path(d) / "p.sqlite3"
    permits = build(path)
    N = 100
    def timeit(fn):
        t=time.perf_counter()
        for _ in range(N): fn()
        return (time.perf_counter()-t)/N*1000
    print("connect() only:                 %.3f ms" % timeit(lambda: storage.connect(path).close()))
    print("transaction(write) empty:       %.3f ms" % timeit(lambda: (lambda c: (c.execute('BEGIN IMMEDIATE'), c.commit(), c.close()))(storage.connect(path))))
    print("transaction(write=False) empty: %.3f ms" % timeit(lambda: (lambda c: (c.execute('BEGIN'), c.commit(), c.close()))(storage.connect(path))))
    def one_verify():
        with storage.transaction(path) as conn:
            recall.verify(conn, {"permit": permits[0]}, "viewer")
    print("1 verify in own write txn:      %.3f ms" % timeit(one_verify))
    def one_verify_read():
        with storage.transaction(path, write=False) as conn:
            recall.verify(conn, {"permit": permits[0]}, "viewer")
    print("1 verify in own read txn:       %.3f ms" % timeit(one_verify_read))
    def one_verify_event():
        with storage.transaction(path) as conn:
            recall.verify(conn, {"permit": permits[0]}, "viewer")
            conn.execute("INSERT INTO service_events(operation,role) VALUES('verify-furniture-permit','viewer')")
    print("1 verify + event insert:        %.3f ms" % timeit(one_verify_event))
    print("full invoke:                    %.3f ms" % timeit(lambda: dispatch.invoke("verify-furniture-permit", {"permit": permits[0]}, "viewer", path)))
