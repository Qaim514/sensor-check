"""The database. PostgreSQL with TimescaleDB for a real site, or one SQLite file to try it out.

Readings, alarms, answers, limits and tickets live here. All times are whole milliseconds
since 1970, in UTC, so both databases treat them the same way.
"""
from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import sqlalchemy as sa

URL = os.environ.get("SENSOR_CHECK_DB") or ""
meta = sa.MetaData()
JSON = sa.JSON
_engine: sa.Engine | None = None
timescale = False


def T(name, *cols, **kw):
    return sa.Table(name, meta, *cols, **kw)


def pk():
    return sa.Column("id", sa.Integer, primary_key=True, autoincrement=True)


C, S, I, F, B, Big = sa.Column, sa.Text, sa.Integer, sa.Float, sa.Boolean, sa.BigInteger

users = T("users", pk(), C("email", S, unique=True, nullable=False), C("name", S, nullable=False), C("role", S, nullable=False),
          C("password", S, nullable=False), C("active", B, nullable=False, default=True), C("created", Big), C("fails", I, default=0),
          C("locked_until", Big, default=0))
sessions = T("sessions", C("token", S, primary_key=True), C("user_id", I, sa.ForeignKey("users.id"), nullable=False), C("expires", Big, nullable=False))
audit = T("audit", pk(), C("at", Big, index=True), C("who", S), C("action", S), C("object", S), C("detail", S))
settings = T("settings", C("key", S, primary_key=True), C("value", JSON))
machines = T("machines", pk(), C("name", S, unique=True, nullable=False), C("type", S, nullable=False, default=""), C("config", JSON),
             C("confirmed", B, default=False), C("learn_days", F, default=7.0), C("normal_from", Big), C("normal_to", Big),
             C("created", Big), C("active", B, default=True), C("first_t", Big), C("last_t", Big), C("last_live", Big), C("recheck_from", Big),
             C("checked", Big), C("slow_checked", Big), C("status", S), C("summary", JSON), C("version", I, nullable=False, default=0))
sensors = T("sensors", pk(), C("machine_id", I, sa.ForeignKey("machines.id"), nullable=False), C("name", S, nullable=False),
            sa.UniqueConstraint("machine_id", "name"))
readings = T("readings", C("sensor_id", I, primary_key=True, autoincrement=False), C("t", Big, primary_key=True, autoincrement=False),
             C("value", sa.Double, nullable=False))
hours = T("hours", C("machine_id", I, primary_key=True), C("hour", I, primary_key=True), C("known_s", F), C("loaded_s", F), C("off_s", F),
          C("kwh", F), C("share", F))
days = T("days", C("machine_id", I, primary_key=True), C("sensor", S, primary_key=True), C("state", S, primary_key=True),
         C("day", I, primary_key=True), C("low", F), C("high", F), C("hours", F))
faults = T("faults", pk(), C("machine_id", I, sa.ForeignKey("machines.id"), index=True), C("sensor", S), C("type", S), C("start", Big, index=True),
           C("end", Big), C("rows", I), C("text", S))
warnings = T("warnings", pk(), C("machine_id", I, sa.ForeignKey("machines.id"), index=True), C("sensor", S), C("state", S), C("side", S),
             C("start", Big), C("end", Big), C("text", S))
alarms = T("alarms", pk(), C("machine_id", I, sa.ForeignKey("machines.id"), index=True), C("start", Big, index=True), C("end", Big),
           C("reasons", JSON), C("causes", JSON), C("parts", JSON), C("facts", JSON), C("answer", S), C("note", S), C("answered_by", S), C("answered_at", Big),
           C("ack_by", S), C("ack_at", Big), C("created", Big), C("imported", B, default=False), C("page", S))
# page: none, waiting, answered or nobody. It says how far the message to the person on duty has got
messages = T("messages", pk(), C("alarm_id", I, sa.ForeignKey("alarms.id"), index=True), C("user_id", I), C("to", S), C("step", I), C("at", Big),
             C("ok", B), C("error", S))
duty = T("duty", pk(), C("user_id", I, sa.ForeignKey("users.id"), nullable=False), C("step", I, nullable=False), C("days", S, nullable=False),
         C("from_min", I, nullable=False), C("to_min", I, nullable=False))
limit_changes = T("limit_changes", pk(), C("machine_id", I, sa.ForeignKey("machines.id"), index=True), C("sensor", S), C("state", S), C("side", S),
                  C("old", F), C("new", F), C("unit", S), C("who", S), C("why", S), C("at", Big))
tickets = T("tickets", pk(), C("machine_id", I, sa.ForeignKey("machines.id")), C("alarm_id", I, sa.ForeignKey("alarms.id")), C("title", S, nullable=False),
            C("owner_id", I, sa.ForeignKey("users.id")), C("due", S), C("status", S, nullable=False), C("result", S), C("stop_hours", F),
            C("created", Big), C("created_by", S), C("closed", Big))
keys = T("keys", pk(), C("name", S, nullable=False), C("hash", S, unique=True, nullable=False), C("hint", S), C("scope", S, nullable=False),
         C("machine_id", I, sa.ForeignKey("machines.id")), C("created", Big), C("used", Big), C("active", B, default=True))
hooks = T("hooks", pk(), C("name", S), C("url", S, nullable=False), C("secret", S, nullable=False), C("events", S, nullable=False), C("active", B, default=True))
outbox = T("outbox", pk(), C("hook_id", I, sa.ForeignKey("hooks.id")), C("event", S), C("body", S), C("tries", I, default=0), C("next", Big),
           C("done", B, default=False), C("error", S), C("at", Big))


def now():
    return int(time.time() * 1000)


def start(url=None, folder: Path | None = None):
    """Connect and make the tables that are missing."""
    global _engine, timescale
    if _engine is not None:
        _engine.dispose()
    url = url or URL
    if not url:
        folder = Path(folder or "data")
        folder.mkdir(parents=True, exist_ok=True)
        url = f"sqlite:///{folder / 'sensor-check.db'}"
    url = url.replace("postgres://", "postgresql+psycopg://", 1).replace("postgresql://", "postgresql+psycopg://", 1)
    if url.startswith("sqlite"):
        _engine = sa.create_engine(url, connect_args={"timeout": 30})

        @sa.event.listens_for(_engine, "connect")
        def _speed(con, _):
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA synchronous=NORMAL")
            con.execute("PRAGMA foreign_keys=ON")
    else:
        _engine = sa.create_engine(url, pool_pre_ping=True, pool_size=8)
    meta.create_all(_engine)
    timescale = _timescale() if _engine.dialect.name == "postgresql" else False
    return _engine


def _timescale():
    """Split the readings into one part a week and pack parts older than a month."""
    try:
        with _engine.begin() as c:
            c.execute(sa.text("CREATE EXTENSION IF NOT EXISTS timescaledb"))
    except sa.exc.DBAPIError:
        return False            # plain PostgreSQL works too, it only needs more disk space
    with _engine.begin() as c:
        c.execute(sa.text("SELECT create_hypertable('readings', by_range('t', 604800000), if_not_exists => TRUE, migrate_data => TRUE)"))
        c.execute(sa.text("CREATE OR REPLACE FUNCTION sensor_check_now() RETURNS BIGINT LANGUAGE SQL STABLE AS "
                          "$$ SELECT (extract(epoch from now()) * 1000)::bigint $$"))
        c.execute(sa.text("SELECT set_integer_now_func('readings', 'sensor_check_now', replace_if_exists => TRUE)"))
        c.execute(sa.text("ALTER TABLE readings SET (timescaledb.compress, timescaledb.compress_segmentby = 'sensor_id', timescaledb.compress_orderby = 't')"))
        c.execute(sa.text("SELECT add_compression_policy('readings', BIGINT '2592000000', if_not_exists => TRUE)"))
    return True


@contextmanager
def tx():
    with _engine.begin() as c:
        yield c


def rows(q, c=None):
    if c is not None:
        return [dict(r._mapping) for r in c.execute(q)]
    with _engine.connect() as c:
        return [dict(r._mapping) for r in c.execute(q)]


def one(q, c=None):
    return next(iter(rows(q, c)), None)


def upsert(c, table, values, update=True):
    """Insert rows. A row that is already there is changed, or left alone when update is False."""
    if not values:
        return 0
    if c.dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    q = insert(table)
    key = [k.name for k in table.primary_key]
    if update:
        q = q.on_conflict_do_update(index_elements=key, set_={k.name: q.excluded[k.name] for k in table.columns if k.name not in key})
    else:
        q = q.on_conflict_do_nothing(index_elements=key)
    c.execute(q, values)
    return len(values)


def add_readings(c, sensor_id, t, v):
    """Store many readings of one sensor. Sending the same reading twice does no harm."""
    t, v = np.asarray(t, dtype="int64"), np.asarray(v, dtype=float)
    ok = np.isfinite(v)
    t, v = t[ok].tolist(), v[ok].tolist()
    for i in range(0, len(t), 20000):
        a, b = t[i:i + 20000], v[i:i + 20000]
        if c.dialect.name == "postgresql":      # whole lists at once, many times faster than row by row
            c.exec_driver_sql("INSERT INTO readings (sensor_id, t, value) SELECT %s, * FROM unnest(%s::bigint[], %s::float8[]) ON CONFLICT DO NOTHING", (sensor_id, a, b))
        else:
            upsert(c, readings, [{"sensor_id": sensor_id, "t": x, "value": y} for x, y in zip(a, b)], update=False)
    return len(t)


def get_setting(key, default=None):
    r = one(sa.select(settings.c.value).where(settings.c.key == key))
    return default if r is None else r["value"]


def set_setting(key, value):
    with tx() as c:
        upsert(c, settings, [{"key": key, "value": value}])


def log(who, action, obj="", detail="", c=None):
    """The record of who changed what."""
    row = {"at": now(), "who": who, "action": action, "object": str(obj)[:200],
           "detail": (detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False))[:2000]}
    if c is not None:
        c.execute(audit.insert(), row)
    else:
        with tx() as c2:
            c2.execute(audit.insert(), row)
