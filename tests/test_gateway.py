"""The gateway: real Modbus and MQTT over the network, and a server that comes and goes."""
import asyncio
import json
import socket
import threading
import time
from datetime import datetime, timezone

import pytest

import gateway as G


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def in_background(start):
    """Run an asyncio server in a thread and wait until it is up."""
    loop, ready = asyncio.new_event_loop(), threading.Event()

    def run():
        asyncio.set_event_loop(loop)
        loop.run_until_complete(start())
        ready.set()
        loop.run_forever()
    threading.Thread(target=run, daemon=True).start()
    assert ready.wait(20)
    return loop


def until(test, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if test():
            return True
        time.sleep(0.05)
    return False


def test_modbus_numbers():
    from pymodbus.client import ModbusTcpClient
    from pymodbus.server import ModbusTcpServer
    from pymodbus.simulator import DataType, SimData, SimDevice
    port = free_port()
    C = ModbusTcpClient
    regs = [0] * 20
    regs[0] = 73
    regs[2:4] = C.convert_to_registers(-12.5, C.DATATYPE.FLOAT32)
    regs[4:6] = C.convert_to_registers(1_234_567, C.DATATYPE.UINT32, word_order="little")
    regs[6:7] = C.convert_to_registers(-40, C.DATATYPE.INT16)

    async def start():
        device = SimDevice(1, simdata=[SimData(100, values=regs, datatype=DataType.REGISTERS)])
        await ModbusTcpServer(device, address=("127.0.0.1", port)).serve_forever(background=True)
    in_background(start)
    dev = {"host": "127.0.0.1", "port": port, "every_s": 0.1, "registers": [
        {"sensor": "a", "address": 100, "scale": 0.1}, {"sensor": "b", "address": 102, "type": "float32"},
        {"sensor": "c", "address": 104, "type": "uint32", "words": "little"}, {"sensor": "d", "address": 106, "type": "int16", "offset": 1},
        {"sensor": "no such register", "address": 900}]}
    got, stop = [], threading.Event()
    threading.Thread(target=G.run_modbus, args=(dev, got.extend, stop), daemon=True).start()
    assert until(lambda: len(got) >= 8)
    stop.set()
    assert {s: round(v, 6) for s, _, v in got} == {"a": 7.3, "b": -12.5, "c": 1_234_567, "d": -39}


def test_mqtt_messages():
    import paho.mqtt.client as mqtt
    from amqtt.broker import Broker
    port = free_port()

    async def start():
        await Broker({"listeners": {"default": {"type": "tcp", "bind": f"127.0.0.1:{port}"}},
                      "plugins": {"amqtt.plugins.authentication.AnonymousAuthPlugin": {"allow_anonymous": True}}}).start()
    in_background(start)
    got = []
    topics = {"plant/+/pressure": {"sensor": "p"}, "plant/1/status": [{"sensor": "oil", "field": "oil.temp", "time_field": "ts"}, {"sensor": "fan", "field": "fan"}]}
    client = G.start_mqtt({"host": "127.0.0.1", "port": port, "topics": topics}, got.extend)
    pub = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    pub.connect("127.0.0.1", port)
    pub.loop_start()

    def send():
        pub.publish("plant/1/pressure", "7,25", qos=1)
        pub.publish("plant/1/pressure", "broken", qos=1)
        pub.publish("plant/1/status", json.dumps({"oil": {"temp": 61.5}, "fan": True, "ts": 1_766_900_000}), qos=1)
        return until(lambda: {"p", "oil", "fan"} <= {x[0] for x in got}, 1)
    assert until(send, 20)
    client.loop_stop()
    pub.loop_stop()
    last = {s: (t, v) for s, t, v in got}
    assert last["p"][1] == 7.25 and last["oil"] == (1_766_900_000_000, 61.5) and last["fan"][1] == 1.0


def test_readings_wait_until_the_server_is_back(tmp_path, monkeypatch):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    up, got = [False], []

    class Take(BaseHTTPRequestHandler):
        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200 if up[0] else 503)
            self.end_headers()
            if up[0]:
                got.extend(data["readings"])
            self.wfile.write(b'{"stored": 1, "refused": {}}')

        def log_message(self, *_):
            pass
    s = HTTPServer(("127.0.0.1", 0), Take)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setenv("SENSOR_CHECK_KEY", "k")
    path = tmp_path / "b.db"
    buf = G.Buffer(path)
    cfg = {"server": f"http://127.0.0.1:{s.server_port}", "machine": "M"}
    sender = G.Sender(cfg, buf)
    buf.add([("p", G.now() - i * 1000, i) for i in range(250)])
    assert not sender.once(100) and sender.wait == 2 and buf.count() == 250
    sender.once(100)
    assert sender.wait == 4
    buf.db.close()                      # the computer is switched off and on again
    buf = G.Buffer(path)
    sender, up[0] = G.Sender(cfg, buf), True
    while sender.once(100):
        pass
    assert buf.count() == 0 and sorted(x["value"] for x in got) == list(range(250))
    s.shutdown()


def test_very_old_readings_do_not_fill_the_disk(tmp_path):
    buf = G.Buffer(tmp_path / "b.db", keep_days=1)
    buf.add([("p", G.now(), 1), ("p", G.now() - 2 * 86_400_000, 1)])
    buf.drop_old()
    assert buf.count() == 1


def test_files_from_an_older_system(tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "a.csv").write_text("time;p;q\n2026-12-01 10:00:00;7,5;1\nbad;1;1\n2026-12-01 10:01:00;;2\n")
    buf = G.Buffer(tmp_path / "b.db")
    cfg = {"path": str(tmp_path / "in"), "time_column": "time", "tz": "Asia/Karachi", "separator": ";", "wait_s": 0}
    G.read_folder(cfg, buf, buf.add)
    G.read_folder(cfg, buf, buf.add)
    rows = [r[1:] for r in buf.next(10)]
    t = int(datetime(2026, 12, 1, 5, tzinfo=timezone.utc).timestamp() * 1000)      # 10:00 in Karachi
    assert rows == [("p", t, 7.5), ("q", t, 1.0), ("q", t + 60_000, 2.0)]


@pytest.mark.parametrize("x", ["nan", "inf", "", None, "abc"])
def test_only_real_numbers_count(x):
    assert G.number(x) is None
