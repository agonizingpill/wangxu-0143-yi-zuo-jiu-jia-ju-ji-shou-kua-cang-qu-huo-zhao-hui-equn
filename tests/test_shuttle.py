"""石湾仓周四取货：照原数补登、复尺宽桌接驳、并发派车与验货性能。"""
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from domain import lots, pickups
from domain import consignment_recall as recall
from runtime import dispatch
from runtime.errors import BusinessError
from runtime.storage import transaction

THURSDAY = "2026-12-10"
ORIGINAL_DOOR = 70
SHUTTLE_DOOR = 90


class ThursdayPickupTests(unittest.TestCase):
    def setUp(self):
        self.directory = self.enterContext(TemporaryDirectory())
        self.path = Path(self.directory) / "thursday.sqlite3"
        self.permits = []
        self.lot_refs = []
        self._build_twelve_tables()

    def _build_twelve_tables(self):
        """十二辆车、十二张 116x58 的桌子，车门均为 70 厘米。"""
        stations = []
        for i in range(12):
            depot = f"depot-{i:02d}"
            agreement = f"agree-{i:02d}"
            lot = f"lot-{i:02d}"
            slot = f"slot-{i:02d}"
            station = f"lift-{i:02d}"
            dispatch.invoke("consignment-depot", {
                "ref": depot, "branch": "石湾仓", "street_km": 12, "gate_cm": 210,
            }, "operator", self.path)
            dispatch.invoke("consign-agreement", {
                "ref": agreement, "client": f"买家{i:02d}", "minimum_price": 1,
                "sale_allowed": True, "depots": depot,
            }, "operator", self.path)
            dispatch.invoke("furniture-lot", {
                "ref": lot, "category": "desk", "material": "oak",
                "length_cm": 116, "depth_cm": 58, "ask": 10, "agreements": agreement,
            }, "operator", self.path)
            dispatch.invoke("pickup-slot", {
                "ref": slot, "weekday": 4, "opening": 600, "finish": 840,
                "slots": 8, "depots": depot,
            }, "operator", self.path)
            dispatch.invoke("lift-check", {
                "ref": station, "team": "石湾两人组", "safe_cm": ORIGINAL_DOOR,
                "max_weight_kg": 80, "lots": lot, "calendar_slots": slot,
            }, "operator", self.path)
            stations.append(station)
            self.lot_refs.append(lot)
        # 预留单独在一个事务里批量完成。
        with transaction(self.path) as conn:
            for i, station in enumerate(stations):
                reserved = recall.reserve(conn, {
                    "handoff": station, "day": THURSDAY, "buyer": f"买家{i:02d}",
                    "vehicle_width_cm": ORIGINAL_DOOR, "lot_revision": 1,
                }, "operator")
                self.permits.append(reserved["permit"])

    # 第一幕：照原数抄一遍不应使原取货证失效。
    def test_recopying_identical_dimensions_keeps_every_permit_collectable(self):
        with transaction(self.path) as conn:
            for i, lot in enumerate(self.lot_refs):
                row = lots.current(conn, lot)
                recopied = lots.apply(conn, {
                    "ref": lot, "expected_revision": 1, "source": "仓员照抄",
                    "category": row["category"], "material": row["material"],
                    "length_cm": row["length_cm"], "depth_cm": row["depth_cm"],
                    "ask": row["ask"], "agreements": row["agreements_ref"],
                }, "operator")
                self.assertEqual(recopied["revision"], 1, lot)
        with transaction(self.path, write=False) as conn:
            for permit in self.permits:
                verdict = recall.verify(conn, {"permit": permit}, "viewer")
                self.assertEqual(verdict["status"], "collectable", verdict)

    # 第二幕：两张复尺宽桌，接驳车只跑一趟，先到（甲等了一小时）者得车。
    def _remeasure(self, conn, lot, depth_cm):
        row = lots.current(conn, lot)
        return lots.apply(conn, {
            "ref": lot, "expected_revision": row["revision"], "source": "复尺记录",
            "category": row["category"], "material": row["material"],
            "length_cm": row["length_cm"], "depth_cm": depth_cm,
            "ask": row["ask"], "agreements": row["agreements_ref"],
        }, "operator")

    def _repoint_station(self, conn, index, lot_revision):
        station = f"lift-{index:02d}"
        current = pickups.current(conn, station)
        return pickups.apply(conn, {
            "ref": station, "expected_revision": current["revision"], "source": "接驳复核",
            "team": current["team"], "safe_cm": current["safe_cm"],
            "max_weight_kg": current["max_weight_kg"],
            "lots": current["lots_ref"], "calendar_slots": current["calendar_slots_ref"],
        }, "operator")

    def test_wide_tables_compete_for_single_shuttle_trip_by_arrival(self):
        first, second = self.lot_refs[0], self.lot_refs[1]
        with transaction(self.path) as conn:
            self.assertEqual(self._remeasure(conn, first, 78)["transfer_width"], 78)
            self.assertEqual(self._remeasure(conn, second, 78)["transfer_width"], 78)
            self._repoint_station(conn, 0, 2)
            self._repoint_station(conn, 1, 2)

        # 甲（index 0，已等一小时）先提交，乙随后提交。
        jia = dispatch.invoke("shuttle-transfer", {
            "permit": self.permits[0], "day": THURSDAY, "door_width_cm": SHUTTLE_DOOR,
        }, "operator", self.path)
        yi = dispatch.invoke("shuttle-transfer", {
            "permit": self.permits[1], "day": THURSDAY, "door_width_cm": SHUTTLE_DOOR,
        }, "operator", self.path)
        self.assertEqual(jia["outcome"], "shuttle")
        self.assertEqual(yi["outcome"], "stored")

        # 验货接口凭原证查到的去向与实际派车一致。
        jia_view = dispatch.invoke("verify-furniture-permit", {"permit": self.permits[0]}, "viewer", self.path)
        yi_view = dispatch.invoke("verify-furniture-permit", {"permit": self.permits[1]}, "viewer", self.path)
        self.assertEqual((jia_view["status"], jia_view["outcome"], jia_view["door_width"]),
                         ("collectable", "shuttle", SHUTTLE_DOOR))
        self.assertEqual((yi_view["status"], yi_view["outcome"]), ("stored", "stored"))

        # 其余十张原尺寸桌子照常可自提。
        for permit in self.permits[2:]:
            verdict = dispatch.invoke("verify-furniture-permit", {"permit": permit}, "viewer", self.path)
            self.assertEqual(verdict["status"], "collectable", verdict)

    def test_retries_do_not_dispatch_a_second_trip(self):
        with transaction(self.path) as conn:
            self._remeasure(conn, self.lot_refs[0], 78)
            self._repoint_station(conn, 0, 2)
        body = {"permit": self.permits[0], "day": THURSDAY, "door_width_cm": SHUTTLE_DOOR}
        first = dispatch.invoke("shuttle-transfer", body, "operator", self.path, request_key="key-jia")
        replay = dispatch.invoke("shuttle-transfer", body, "operator", self.path, request_key="key-jia")
        bare_retry = dispatch.invoke("shuttle-transfer", body, "operator", self.path)
        self.assertEqual(first, replay)
        self.assertEqual(bare_retry["assignment"], first["assignment"])
        with transaction(self.path, write=False) as conn:
            rows = conn.execute("SELECT count(*) FROM shuttle_assignments").fetchone()[0]
            shuttles = conn.execute(
                "SELECT count(*) FROM shuttle_assignments WHERE outcome='shuttle'"
            ).fetchone()[0]
        self.assertEqual(rows, 1)
        self.assertEqual(shuttles, 1)

    def test_two_clerks_concurrent_requests_assign_exactly_one_table(self):
        with transaction(self.path) as conn:
            self._remeasure(conn, self.lot_refs[0], 78)
            self._remeasure(conn, self.lot_refs[1], 78)
            self._repoint_station(conn, 0, 2)
            self._repoint_station(conn, 1, 2)
        outcomes = {}
        errors = {}
        barrier = threading.Barrier(2)

        def clerk(index):
            barrier.wait()
            try:
                outcomes[index] = dispatch.invoke("shuttle-transfer", {
                    "permit": self.permits[index], "day": THURSDAY, "door_width_cm": SHUTTLE_DOOR,
                }, "operator", self.path)
            except BusinessError as error:
                errors[index] = error.code

        threads = [threading.Thread(target=clerk, args=(i,)) for i in (0, 1)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, {})
        self.assertEqual(sorted(outcomes[i]["outcome"] for i in (0, 1)), ["shuttle", "stored"])
        with transaction(self.path, write=False) as conn:
            self.assertEqual(conn.execute(
                "SELECT count(*) FROM shuttle_assignments WHERE outcome='shuttle' AND run_day=?",
                (THURSDAY,),
            ).fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT count(*) FROM shuttle_assignments").fetchone()[0], 2)
        # 两张原证的验货去向与派车相符。
        for i in (0, 1):
            verdict = dispatch.invoke("verify-furniture-permit", {"permit": self.permits[i]}, "viewer", self.path)
            self.assertEqual(verdict["outcome"], outcomes[i]["outcome"])

    def test_table_wider_than_shuttle_stays_in_warehouse(self):
        with transaction(self.path) as conn:
            self._remeasure(conn, self.lot_refs[0], 95)  # 接驳车 90 厘米也装不下
            self._repoint_station(conn, 0, 2)
        result = dispatch.invoke("shuttle-transfer", {
            "permit": self.permits[0], "day": THURSDAY, "door_width_cm": SHUTTLE_DOOR,
        }, "operator", self.path)
        self.assertEqual(result["outcome"], "stored")
        verdict = dispatch.invoke("verify-furniture-permit", {"permit": self.permits[0]}, "viewer", self.path)
        self.assertEqual(verdict["status"], "stored")
        with transaction(self.path, write=False) as conn:
            # 留仓不占用当天车次，第二张宽桌仍可接驳。
            self._remeasure(conn, self.lot_refs[1], 78)
            self._repoint_station(conn, 1, 2)
        other = dispatch.invoke("shuttle-transfer", {
            "permit": self.permits[1], "day": THURSDAY, "door_width_cm": SHUTTLE_DOOR,
        }, "operator", self.path)
        self.assertEqual(other["outcome"], "shuttle")

    def test_unknown_and_revoked_permits_are_rejected(self):
        with self.assertRaises(BusinessError) as failure:
            dispatch.invoke("shuttle-transfer", {"permit": "x" * 24, "day": THURSDAY},
                            "operator", self.path)
        self.assertEqual(failure.exception.code, "permit_missing_or_revoked")
        with transaction(self.path) as conn:
            recall.block(conn, {"lot": self.lot_refs[2], "notice": "产权待核"}, "admin")
        with self.assertRaises(BusinessError) as failure:
            dispatch.invoke("shuttle-transfer", {"permit": self.permits[2], "day": THURSDAY},
                            "operator", self.path)
        self.assertEqual(failure.exception.code, "permit_missing_or_revoked")

    def test_thirty_verification_rounds_meet_the_latency_budget(self):
        with transaction(self.path) as conn:
            self._remeasure(conn, self.lot_refs[0], 78)
            self._repoint_station(conn, 0, 2)
        dispatch.invoke("shuttle-transfer", {
            "permit": self.permits[0], "day": THURSDAY, "door_width_cm": SHUTTLE_DOOR,
        }, "operator", self.path)
        # 派车定下来后，逐张查完十二张证算一轮，连续 30 轮。
        durations = []
        for _ in range(30):
            started = time.perf_counter()
            for permit in self.permits:
                dispatch.invoke("verify-furniture-permit", {"permit": permit}, "viewer", self.path)
            durations.append((time.perf_counter() - started) * 1000)
        within = sum(duration < 30 for duration in durations)
        self.assertGreaterEqual(within, 29, f"only {within}/30 rounds under 30ms: {[round(d, 1) for d in durations]}")
        # 只读验货不再写审计事件。
        with transaction(self.path, write=False) as conn:
            verify_events = conn.execute(
                "SELECT count(*) FROM service_events WHERE operation='verify-furniture-permit'"
            ).fetchone()[0]
        self.assertEqual(verify_events, 0)


if __name__ == "__main__":
    unittest.main()
