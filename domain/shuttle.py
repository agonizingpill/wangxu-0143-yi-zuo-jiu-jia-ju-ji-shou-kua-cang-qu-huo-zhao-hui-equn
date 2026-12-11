"""接驳车派位 · 合作社每日一趟、只装一张桌的跨仓接驳。

复尺后超出自提车门的家具，可由车门更宽的接驳车接驳。接驳车每天只跑
一趟、只装一张桌，因此同一条 `run_day` 上至多有一条 `outcome='shuttle'`
的派位记录；其余宽桌落为 `stored`（留仓待运）。取货证复核凭原证即可查到
桌的实际去向。
"""
from datetime import date
from hashlib import sha256
import sqlite3

from domain import agreements, calendar_slots, depots, lots, pickups
from domain.contract import require_int, require_text
from runtime.errors import BusinessError

# 合作社接驳车的固定车门宽度（厘米）。
SHUTTLE_DOOR_CM = 90


def _permit(conn, permit_ref):
    return conn.execute(
        "SELECT * FROM collection_permits WHERE permit=?", (permit_ref,),
    ).fetchone()


def live_chain(conn, permit_row):
    """沿取货证的 handoff 工位逐层核对当前生效记录。

    与常规自提核验不同，接驳场景允许工位 `in_door=0`：复尺后的宽桌本就
    无法通过原车门，正是接驳车要承接的对象。
    """
    station = pickups.read_live(conn, permit_row["handoff"])
    if station is None:
        return None
    lot = lots.read_live(conn, station["lots_ref"])
    if lot is None:
        return None
    agreement = agreements.read_live(conn, lot["agreements_ref"])
    if agreement is None or not agreement["sale_allowed"]:
        return None
    depot = depots.read_live(conn, agreement["depots_ref"])
    if depot is None:
        return None
    slot = calendar_slots.read_live(conn, station["calendar_slots_ref"])
    if slot is None or slot["depots_ref"] != depot["ref"]:
        return None
    if conn.execute("SELECT 1 FROM blocked_furniture WHERE lot=?", (lot["ref"],)).fetchone():
        return None
    return {"station": station, "lot": lot, "agreement": agreement, "depot": depot, "slot": slot}


def _assignment_key(permit_ref, run_day, door_width_cm):
    return sha256(f"{permit_ref}\0{run_day}\0{door_width_cm}".encode()).hexdigest()[:24]


def apply(conn, body, role):
    permit_ref = require_text(body, "permit", limit=24)
    door_width_cm = require_int(body, "door_width_cm", 1, 800, default=SHUTTLE_DOOR_CM)
    raw_day = require_text(body, "day", limit=10, default="")
    if raw_day:
        try:
            run_day = date.fromisoformat(raw_day).isoformat()
        except ValueError:
            raise BusinessError("Enter a shuttle calendar day", 400, code="invalid_shuttle_day") from None
    else:
        run_day = date.today().isoformat()

    prior_permit = _permit(conn, permit_ref)
    if prior_permit is None or prior_permit["canceled"]:
        raise BusinessError("Permit is missing or revoked", code="permit_missing_or_revoked")

    # 同一取货证的重复申请直接回放已派结果，重试不重复派车。
    existing = conn.execute(
        "SELECT * FROM shuttle_assignments WHERE permit=?", (permit_ref,),
    ).fetchone()
    if existing is not None:
        return _view(existing)

    chain = live_chain(conn, prior_permit)
    if chain is None:
        raise BusinessError("Permit no longer satisfies collection requirements", code="stale_fulfillment")
    lot = chain["lot"]

    # 接驳车也装不下的桌子直接留仓，不占用当天唯一一趟车次。
    if lot["transfer_width"] > door_width_cm:
        outcome = "stored"
    elif conn.execute(
        "SELECT 1 FROM shuttle_assignments WHERE run_day=? AND outcome='shuttle'", (run_day,),
    ).fetchone():
        # 当天车次已被先到的宽桌占用，后来者留仓待运。
        outcome = "stored"
    else:
        outcome = "shuttle"

    assignment = _assignment_key(permit_ref, run_day, door_width_cm)
    try:
        conn.execute(
            "INSERT INTO shuttle_assignments"
            "(assignment, lot, permit, door_width_cm, outcome, run_day)"
            " VALUES(?,?,?,?,?,?)",
            (assignment, lot["ref"], permit_ref, door_width_cm, outcome, run_day),
        )
    except sqlite3.IntegrityError:
        # 两名仓员并发提交：唯一索引保证一趟车只落一张桌。
        stored = conn.execute(
            "SELECT * FROM shuttle_assignments WHERE permit=?", (permit_ref,),
        ).fetchone()
        if stored is not None:
            # 同证重试，回放既有派位，绝不重复派车。
            return _view(stored)
        # 车次已被先到的宽桌抢走：本证落为留仓待运，去向仍可凭原证查到。
        try:
            conn.execute(
                "INSERT INTO shuttle_assignments"
                "(assignment, lot, permit, door_width_cm, outcome, run_day)"
                " VALUES(?,?,?,?,?,?)",
                (assignment, lot["ref"], permit_ref, door_width_cm, "stored", run_day),
            )
        except sqlite3.IntegrityError:
            stored = conn.execute(
                "SELECT * FROM shuttle_assignments WHERE permit=?", (permit_ref,),
            ).fetchone()
            if stored is not None:
                return _view(stored)
            raise
    return _view(conn.execute(
        "SELECT * FROM shuttle_assignments WHERE assignment=?", (assignment,),
    ).fetchone())


def inspect(conn, body, role):
    permit_ref = require_text(body, "permit", limit=24)
    row = conn.execute(
        "SELECT * FROM shuttle_assignments WHERE permit=?", (permit_ref,),
    ).fetchone()
    if row is None:
        raise BusinessError("No shuttle assignment for this permit", 404, code="not_found")
    return _view(row)


def _view(row):
    return {
        "assignment": row["assignment"],
        "permit": row["permit"],
        "lot": row["lot"],
        "door_width_cm": row["door_width_cm"],
        "outcome": row["outcome"],
        "day": row["run_day"],
    }


def available(conn, body, role):
    cursor = require_text(body, "after", limit=24, default="", allow_empty=True)
    maximum = require_int(body, "limit", 1, 100, default=25)
    rows = conn.execute(
        "SELECT * FROM shuttle_assignments WHERE assignment>? ORDER BY assignment LIMIT ?",
        (cursor, maximum),
    ).fetchall()
    entries = [_view(row) for row in rows]
    return {"entries": entries, "after": entries[-1]["assignment"] if len(entries) == maximum else None}


def assignment_for(conn, permit_ref):
    return conn.execute(
        "SELECT * FROM shuttle_assignments WHERE permit=?", (permit_ref,),
    ).fetchone()
