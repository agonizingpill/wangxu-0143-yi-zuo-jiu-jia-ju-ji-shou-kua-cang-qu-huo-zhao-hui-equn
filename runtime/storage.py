"""Open the small SQLite store and apply local migrations atomically."""
from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import threading

from runtime.errors import BusinessError

BASE = Path(__file__).resolve().parents[1]
DOMAIN = BASE / "domain"

_INIT_LOCK = threading.Lock()
_INITIALIZED_DATABASES = set()
_STATEMENT_CACHE = {}


def location():
    return Path(os.environ.get("SERVICE_DATABASE", "./data/service.sqlite3"))


def statements(path):
    cached = _STATEMENT_CACHE.get(path)
    if cached is not None:
        return cached
    buffer = []
    parsed = []
    for line in path.read_text(encoding="utf-8").splitlines(keepends=True):
        buffer.append(line)
        value = "".join(buffer)
        if sqlite3.complete_statement(value):
            parsed.append(value.strip())
            buffer.clear()
    if any(line.strip() and not line.lstrip().startswith("--") for line in buffer):
        raise RuntimeError(f"Incomplete SQL in {path.name}")
    _STATEMENT_CACHE[path] = parsed
    return parsed


def _database_key(conn):
    return conn.execute("PRAGMA database_list").fetchone()[2]


def _mark_initialized(conn):
    # :memory: 数据库随连接销毁，不能跨连接复用初始化标记。
    key = _database_key(conn)
    if key:
        _INITIALIZED_DATABASES.add(key)


def initialize(conn):
    schema = DOMAIN / "schema.sql"
    migrations = sorted((DOMAIN / "migrations").glob("*.sql"))
    database_key = _database_key(conn)
    if database_key in _INITIALIZED_DATABASES:
        return
    known = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='service_metadata'"
    ).fetchone()
    if known and not migrations and conn.execute(
        "SELECT 1 FROM service_metadata WHERE name='schema:domain'"
    ).fetchone():
        _mark_initialized(conn)
        return
    with _INIT_LOCK:
        if database_key in _INITIALIZED_DATABASES:
            return
        conn.execute("BEGIN IMMEDIATE")
        try:
            for sql in statements(BASE / "runtime" / "schema.sql"):
                conn.execute(sql)
            for key, path in [("schema:domain", schema), *((f"schema:{p.name}", p) for p in migrations)]:
                if not path.is_file() or conn.execute(
                    "SELECT 1 FROM service_metadata WHERE name=?", (key,),
                ).fetchone():
                    continue
                for sql in statements(path):
                    conn.execute(sql)
                conn.execute("INSERT INTO service_metadata VALUES (?, 'applied')", (key,))
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    _mark_initialized(conn)


def connect(path=None, *, check_same_thread=True):
    path = Path(path) if path is not None else location()
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=8, check_same_thread=check_same_thread)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout=8000")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")
        initialize(conn)
    except BaseException:
        conn.close()
        raise
    return conn


class _ConnectionPool:
    """按数据库路径复用长连接。

    验货接口一轮要连查十几张证，逐次开关连接会把 WAL 打开、文件系统
    flush 等固定开销放大十几倍。SQLite 以 threadsafety=3 编译，池中连接
    可跨线程串行复用；每个连接自带互斥锁，绝不并发使用同一连接。
    """

    def __init__(self):
        self._guards = {}
        self._locks = {}
        self._registry = threading.Lock()

    def _key(self, path):
        return str(Path(path).resolve())

    def lease(self, path):
        key = self._key(path)
        with self._registry:
            guard = self._guards.get(key)
            lock = self._locks.get(key)
            if guard is None:
                guard = {"conn": None}
                lock = threading.Lock()
                self._guards[key] = guard
                self._locks[key] = lock
        lock.acquire()
        conn = guard["conn"]
        if conn is None:
            # 池化连接跨线程复用：SQLite 以 threadsafety=3 编译，
            # 且每个连接由本池的互斥锁串行化，不会被并发使用。
            conn = connect(path, check_same_thread=False)
            guard["conn"] = conn
        return conn, guard, lock


POOL = _ConnectionPool()


@contextmanager
def transaction(path=None, *, write=True, pooled=False):
    if pooled:
        conn, guard, lock = POOL.lease(path if path is not None else location())
        try:
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn
            conn.commit()
        except sqlite3.IntegrityError as error:
            conn.rollback()
            raise BusinessError("This record conflicts with persistent constraints", code="constraint") from error
        except sqlite3.Error:
            # 连接本身已失效（如文件被替换）：弃用池中连接，下次租用重连。
            conn.rollback()
            guard["conn"] = None
            conn.close()
            raise
        except BaseException:
            conn.rollback()
            raise
        finally:
            lock.release()
        return
    conn = connect(path)
    try:
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn
        conn.commit()
    except sqlite3.IntegrityError as error:
        conn.rollback()
        raise BusinessError("This record conflicts with persistent constraints", code="constraint") from error
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()
