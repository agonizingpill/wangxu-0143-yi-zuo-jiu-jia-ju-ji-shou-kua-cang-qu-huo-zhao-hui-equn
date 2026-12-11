"""Baseline via dispatch.invoke (fresh connection per call, like CLI/HTTP)."""
import sys, time, statistics
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, "/workspace")
from domain import depots, agreements, lots, calendar_slots, pickups
from domain import consignment_recall as recall
from runtime.storage import transaction
from runtime import dispatch

def build(path):
    with transaction(path) as conn:
        permits = []
        for i in range(12):
            d, a, l, s, p = (f"depot-{i}", f"agree-{i}", f"lot-{i:02d}", f"slot-{i:02d}", f"lift-{i:02d}")
            depots.apply(conn, {"ref": d, "branch": "石湾仓", "street_km": 12, "gate_cm": 210}, "operator")
            agreements.apply(conn, {"ref": a, "client": f"buyer-{i}", "minimum_price": 1,
                                    "sale_allowed": True, "depots": d}, "operator")
            lots.apply(conn, {"ref": l, "category": "desk", "material": "oak",
                              "length_cm": 116, "depth_cm": 58, "ask": 10, "agreements": a}, "operator")
            calendar_slots.apply(conn, {"ref": s, "weekday": 4, "opening": 600, "finish": 840,
                                        "slots": 8, "depots": d}, "operator")
            pickups.apply(conn, {"ref": p, "team": "石湾两人组", "safe_cm": 70, "max_weight_kg": 80,
                                 "lots": l, "calendar_slots": s}, "operator")
            out = recall.reserve(conn, {"handoff": p, "day": "2026-12-10", "buyer": f"buyer-{i}",
                                        "vehicle_width_cm": 70, "lot_revision": 1}, "operator")
            permits.append(out["permit"])
    return permits

def main():
    with TemporaryDirectory() as d:
        path = Path(d) / "bench.sqlite3"
        permits = build(path)
        rounds = []
        for _ in range(30):
            t0 = time.perf_counter()
            for permit in permits:
                dispatch.invoke("verify-furniture-permit", {"permit": permit}, "viewer", path)
            rounds.append((time.perf_counter() - t0) * 1000)
        print("round ms: min=%.2f med=%.2f max=%.2f" % (min(rounds), statistics.median(rounds), max(rounds)))
        print("rounds under 30ms:", sum(1 for r in rounds if r < 30), "/ 30")
        print("service_events rows:", end=" ")
        with transaction(path, write=False) as conn:
            print(conn.execute("SELECT count(*) FROM service_events").fetchone()[0])

if __name__ == "__main__":
    main()
