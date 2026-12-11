"""Dispatch a domain command and persist its typed outcome and audit event."""
from hashlib import sha256
from importlib import import_module
import json
import sqlite3

from runtime import auth, storage
from runtime.errors import BusinessError

# 纯读命令不改变业务状态：走只读事务，不占用写锁，也不追加审计事件。
# 逐证验货这类高频读路径因此不会触发逐次提交的磁盘同步开销。
READ_ONLY_COMMANDS = frozenset({
    'inspect-consignment-depot',
    'history-consignment-depot',
    'list-consignment-depot',
    'inspect-consign-agreement',
    'history-consign-agreement',
    'list-consign-agreement',
    'inspect-furniture-lot',
    'history-furniture-lot',
    'list-furniture-lot',
    'inspect-pickup-slot',
    'history-pickup-slot',
    'list-pickup-slot',
    'inspect-lift-check',
    'history-lift-check',
    'list-lift-check',
    'recall-collectable-furniture',
    'verify-furniture-permit',
    'inspect-shuttle-transfer',
    'list-shuttle-transfer',
})


def operations():
    return import_module("domain.commands").OPERATIONS


def canonical(value):
    def convert(item):
        if isinstance(item, sqlite3.Row):
            return dict(item)
        raise TypeError(f"Non-JSON result {type(item).__name__}")
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=convert, allow_nan=False)


def invoke(command, body, role, path=None, request_key=None):
    if not isinstance(body, dict):
        raise BusinessError("Command body must be an object", 400)
    if role not in auth.ROLES:
        raise BusinessError("Unknown service role", 403)
    domain = import_module("domain.commands")
    record = domain.OPERATIONS.get(command)
    if record is None:
        raise BusinessError("Unknown command", 404)
    handler, roles = record
    if role not in roles:
        raise BusinessError("Role cannot perform this command", 403, code="forbidden")
    checksum = sha256(canonical(body).encode()).hexdigest()
    if request_key is not None and (not request_key.isascii() or not 1 <= len(request_key) <= 96):
        raise BusinessError("Invalid idempotency key", 400)
    # Authorization-sensitive reads must see the currently committed policy.
    if command in getattr(domain, "NO_REPLAY", ()):
        request_key = None
    read_only = command in READ_ONLY_COMMANDS
    if read_only:
        with storage.transaction(path, write=False, pooled=True) as conn:
            return json.loads(canonical(handler(conn, body, role)))
    with storage.transaction(path) as conn:
        if request_key:
            old = conn.execute(
                "SELECT request_digest,result FROM service_replies WHERE operation=? AND role=? AND request_key=?",
                (command, role, request_key),
            ).fetchone()
            if old:
                if old["request_digest"] != checksum:
                    raise BusinessError("Idempotency key was used with a different body")
                return json.loads(old["result"])
        outcome = json.loads(canonical(handler(conn, body, role)))
        conn.execute("INSERT INTO service_events(operation,role) VALUES(?,?)", (command, role))
        if request_key:
            conn.execute(
                "INSERT INTO service_replies VALUES(?,?,?,?,?)",
                (command, role, request_key, checksum, canonical(outcome)),
            )
        return outcome


def list_for(role):
    return sorted(name for name, (_, roles) in operations().items() if role in roles)
