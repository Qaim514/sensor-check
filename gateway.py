"""The gateway. Runs near the machine, reads MQTT, Modbus TCP or CSV files, and sends the readings to Sensor Check.

    python gateway.py gateway.json          run all day
    python gateway.py gateway.json --test   read everything once, show it, send nothing

Every reading goes into a small file on this computer first. It is only removed after the
server says that it has it, so nothing is lost when the connection drops.
The gateway only reads. It has no code that writes to a PLC or a machine.
"""
from __future__ import annotations

import csv
import json
import logging
import math
import os
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

log = logging.getLogger("gateway")
TYPES = {"int16": 1, "uint16": 1, "int32": 2, "uint32": 2, "float32": 2, "float64": 4}


class Buffer:
    """Readings that still have to be sent, in a file, so they survive a power cut."""

    def __init__(self, path, keep_days=30):
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS waiting (id INTEGER PRIMARY KEY AUTOINCREMENT, sensor TEXT, t INTEGER, value REAL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS files (name TEXT PRIMARY KEY, size INTEGER, changed REAL)")
        self.db.commit()
        self.lock, self.keep = threading.Lock(), keep_days * 86_400_000

    def add(self, items):
        with self.lock, self.db:
            self.db.executemany("INSERT INTO waiting (sensor, t, value) VALUES (?, ?, ?)", items)

    def next(self, n):
        with self.lock:
            return self.db.execute("SELECT id, sensor, t, value FROM waiting ORDER BY id LIMIT ?", (n,)).fetchall()

    def done(self, last_id):
        with self.lock, self.db:
            self.db.execute("DELETE FROM waiting WHERE id <= ?", (last_id,))

    def drop_old(self):
        with self.lock, self.db:
            n = self.db.execute("DELETE FROM waiting WHERE t < ?", (now() - self.keep,)).rowcount
        if n:
            log.error("Deleted %s readings that waited too long to be sent", n)

    def count(self):
        with self.lock:
            return self.db.execute("SELECT count(*) FROM waiting").fetchone()[0]


def now():
    return int(time.time() * 1000)


def number(x):
    if isinstance(x, bool):
        return float(x)
    try:
        v = float(str(x).strip().replace(",", "."))
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def scaled(v, spec):
    return v * spec.get("scale", 1) + spec.get("offset", 0)


def to_ms(x, zone=timezone.utc):
    """A number of seconds or milliseconds, or an ISO date. A date without a zone uses `zone`."""
    if isinstance(x, (int, float)) and not isinstance(x, bool):
        return int(x if x > 1e11 else x * 1000)
    t = datetime.fromisoformat(str(x).strip().replace("Z", "+00:00"))
    return int((t if t.tzinfo else t.replace(tzinfo=zone)).timestamp() * 1000)


# ---------------------------------------------------------------- MQTT

def pick(data, path):
    for part in path.split("."):
        data = data[int(part)] if isinstance(data, list) else data[part]
    return data


def read_message(payload, specs, at):
    """One MQTT message can hold a plain number, or JSON with several sensors."""
    out = []
    text = payload.decode("utf-8", "replace").strip()
    data = None
    for spec in specs if isinstance(specs, list) else [specs]:
        try:
            if spec.get("field"):
                data = json.loads(text) if data is None else data
                v = number(pick(data, spec["field"]))
                t = to_ms(pick(data, spec["time_field"])) if spec.get("time_field") else at
            else:
                v, t = number(text), at
        except (ValueError, KeyError, IndexError, TypeError):
            v = None
        if v is None:
            log.warning("%s: no number in %.80r", spec["sensor"], text)
        else:
            out.append((spec["sensor"], t, scaled(v, spec)))
    return out


def start_mqtt(cfg, add):
    import paho.mqtt.client as mqtt
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cfg.get("client_id", ""))
    if cfg.get("username"):
        c.username_pw_set(cfg["username"], os.environ.get(cfg.get("password_env", "MQTT_PASSWORD"), ""))
    if cfg.get("tls"):
        c.tls_set(ca_certs=cfg.get("ca_file"))

    def joined(client, _u, _f, reason, _p):
        if reason.is_failure:
            log.error("MQTT refused the connection: %s", reason)
            return
        client.subscribe([(topic, 1) for topic in cfg["topics"]])
        log.info("MQTT connected, %s topics", len(cfg["topics"]))

    def message(_c, _u, m):
        if m.retain:
            return          # an old value that the broker kept, not a new reading
        for topic, spec in cfg["topics"].items():
            if mqtt.topic_matches_sub(topic, m.topic):
                add(read_message(m.payload, spec, now()))
    c.on_connect, c.on_message = joined, message
    c.on_disconnect = lambda _c, _u, _f, reason, _p: log.warning("MQTT connection lost: %s", reason)
    c.reconnect_delay_set(1, 60)
    c.connect_async(cfg["host"], cfg.get("port", 8883 if cfg.get("tls") else 1883), keepalive=30)
    c.loop_start()
    return c


# ---------------------------------------------------------------- Modbus

def read_modbus(client, dev):
    """Read every register of one device. One bad register does not stop the others."""
    out, at = [], now()
    for reg in dev["registers"]:
        kind = reg.get("type", "uint16")
        read = client.read_input_registers if reg.get("table") == "input" else client.read_holding_registers
        r = read(reg["address"], count=TYPES[kind], device_id=dev.get("unit", 1))
        if r.isError():
            log.warning("%s: the device answered with an error: %s", reg["sensor"], r)
            continue
        v = client.convert_from_registers(r.registers, getattr(client.DATATYPE, kind.upper()), word_order=reg.get("words", "big"))
        v = number(v)
        if v is not None:
            out.append((reg["sensor"], at, scaled(v, reg)))
    return out


def run_modbus(dev, add, stop):
    from pymodbus.client import ModbusTcpClient
    from pymodbus.exceptions import ModbusException
    every, client, fails = dev.get("every_s", 10), ModbusTcpClient(dev["host"], port=dev.get("port", 502), timeout=5), 0
    due = time.monotonic()
    while not stop.is_set():
        try:
            if not client.connected and not client.connect():
                raise ConnectionError("no connection")
            add(read_modbus(client, dev))
            fails = 0
        except (ModbusException, OSError) as e:
            client.close()
            fails += 1
            if fails in (1, 10) or fails % 100 == 0:
                log.warning("Modbus %s: %s", dev["host"], e)
        due = max(due + every, time.monotonic())
        stop.wait(max(0.0, due - time.monotonic()) if not fails else min(60, every * fails))


# ---------------------------------------------------------------- files from an older system

def read_folder(cfg, buf, add):
    """Send every new CSV file in a folder. A file that is still being written is left for the next round."""
    zone = ZoneInfo(cfg.get("tz", "UTC"))
    for p in sorted(Path(cfg["path"]).glob("*.csv")):
        s = p.stat()
        if time.time() - s.st_mtime < cfg.get("wait_s", 30):
            continue
        with buf.lock:
            if buf.db.execute("SELECT 1 FROM files WHERE name=? AND size=? AND changed=?", (p.name, s.st_size, s.st_mtime)).fetchone():
                continue
        items, bad = [], 0
        with open(p, newline="", encoding="utf-8-sig", errors="replace") as f:
            for row in csv.DictReader(f, delimiter=cfg.get("separator", ",")):
                try:
                    t = to_ms(row[cfg["time_column"]], zone)
                except (ValueError, KeyError):
                    bad += 1
                    continue
                names = cfg.get("sensors") or {k: k for k in row if k and k != cfg["time_column"]}
                items += [(new, t, v) for old, new in names.items() if (v := number(row.get(old))) is not None]
        add(items)
        with buf.lock, buf.db:
            buf.db.execute("INSERT OR REPLACE INTO files VALUES (?, ?, ?)", (p.name, s.st_size, s.st_mtime))
        log.info("%s: %s readings%s", p.name, len(items), f", {bad} rows without a usable time" if bad else "")


# ---------------------------------------------------------------- sending

class Sender:
    def __init__(self, cfg, buf):
        self.url, self.machine, self.buf = cfg["server"].rstrip("/") + "/api/ingest", cfg["machine"], buf
        self.key = os.environ.get(cfg.get("key_env", "SENSOR_CHECK_KEY"), "")
        self.wait = 0

    def once(self, size=5000):
        """Send one batch. True when there may be more to send right away."""
        rows = self.buf.next(size)
        if not rows:
            return False
        body = json.dumps({"machine": self.machine, "readings": [{"sensor": s, "t": t, "value": v} for _, s, t, v in rows]}).encode()
        req = urllib.request.Request(self.url, body, {"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                said = json.load(r)
        except (OSError, ValueError) as e:      # HTTP errors are OSErrors too
            why = e.read(200).decode("utf-8", "replace") if isinstance(e, urllib.error.HTTPError) else ""
            self.wait = min(60, max(2, self.wait * 2))
            log.warning("Not sent, %s readings are waiting. Trying again in %s seconds. %s %s", self.buf.count(), self.wait, e, why)
            return False
        self.buf.done(rows[-1][0])
        self.wait = 0
        if said.get("refused"):
            log.warning("The server refused some readings: %s", said["refused"])
        return len(rows) == size


def main(path, test=False):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    cfg = json.loads(Path(path).read_text("utf-8"))
    if test:
        return try_once(cfg)
    if not os.environ.get(cfg.get("key_env", "SENSOR_CHECK_KEY")):
        sys.exit("Put the key of this machine in the variable SENSOR_CHECK_KEY first.")
    buf = Buffer(cfg.get("buffer", "gateway-buffer.db"), cfg.get("keep_days", 30))
    stop, sender = threading.Event(), Sender(cfg, buf)
    if cfg.get("mqtt"):
        start_mqtt(cfg["mqtt"], buf.add)
    for dev in cfg.get("modbus", []):
        threading.Thread(target=run_modbus, args=(dev, buf.add, stop), daemon=True).start()
    log.info("Running for %s. %s readings were still waiting", cfg["machine"], buf.count())
    last = 0.0
    try:
        while True:
            if time.monotonic() - last > 60 or not last:
                last = time.monotonic()
                buf.drop_old()
                if cfg.get("folder"):
                    try:
                        read_folder(cfg["folder"], buf, buf.add)
                    except OSError as e:
                        log.warning("Folder: %s", e)
            while sender.once():
                pass
            time.sleep(sender.wait or cfg.get("send_every_s", 5))
    except KeyboardInterrupt:
        stop.set()


def try_once(cfg):
    got = []
    if cfg.get("mqtt"):
        client = start_mqtt(cfg["mqtt"], got.extend)
        print("Listening to MQTT for 15 seconds...")
        time.sleep(15)
        client.loop_stop()
    for dev in cfg.get("modbus", []):
        from pymodbus.client import ModbusTcpClient
        c = ModbusTcpClient(dev["host"], port=dev.get("port", 502), timeout=5)
        if c.connect():
            got += read_modbus(c, dev)
            c.close()
        else:
            print(f"No connection to {dev['host']}")
    for s, t, v in got:
        print(f"{datetime.fromtimestamp(t / 1000):%H:%M:%S}  {s} = {v:g}")
    print(f"{len(got)} readings. Nothing was sent.")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1], "--test" in sys.argv)
