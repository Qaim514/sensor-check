# Sensor Check

Condition monitoring for compressors, pumps, dryers and fans. Sensor Check tests every sensor before it trusts it, so a frozen thermometer or a drifting pressure gauge is reported as a sensor fault and not as a machine alarm.

It works on old CSV files and on live machines over MQTT, Modbus TCP or a CSV folder.

![Overview of one site, with an open alarm on Compressor 1](docs/overview.png)

> Sensor Check only reads. It cannot write to a PLC, and it does not replace the safety alarms on a machine.

## Features

- **Sensor checks:** missing readings, impossible values, frozen sensors, spikes, and drift against a second sensor
- **Limits for each machine state:** off, idle and loaded have their own limits, learned from the machine's normal readings
- **Alarms with answers:** operators mark an alarm as real or false, and false alarms lead to a better limit
- **Live monitoring:** alarms by email, on-duty contacts, user accounts and roles
- **Several machines:** copy a setup from one machine to the next, compare them on one screen
- **Advanced checks:** meter balance, expected value, early warning, alarm ranking
- **Maintenance:** repair tickets, a savings report, and connections to other systems

![Three sensors of one compressor on a shared time line](docs/machine.png)

## Built with

| Part | Technology |
| --- | --- |
| Backend | Python, FastAPI, pandas, NumPy |
| Frontend | Next.js, React, TypeScript, charts on canvas |
| Database | SQLite on one computer, PostgreSQL with TimescaleDB on a site |
| Machine data | MQTT, Modbus TCP, CSV, HTTP |

## Quick start

Python 3.10 or newer is required. Node.js is not, because the built frontend is included in `app/ui.zip`.

```bash
git clone https://github.com/Qaim514/sensor-check.git
cd sensor-check
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

Open http://127.0.0.1:8000 and create the first account. **See a finished report first** loads a sample week with known faults.

Use another port with `python run.py 8080`. Data is stored in `data/`.

### Try it with a simulated machine

1. Click **Add a machine**, name it `Demo compressor`, and make a key for it.
2. Run the simulator in a second terminal:

```bash
python simulate.py YOUR_KEY --machine "Demo compressor"
```

A frozen thermometer and a high motor current appear after one or two minutes.

## Deployment

Docker Compose starts the app with PostgreSQL and TimescaleDB.

```bash
cp .env.example .env             # set POSTGRES_PASSWORD and the SMTP settings
docker compose up -d --build
docker compose logs app          # prints the setup code for the first account
```

The app listens on localhost only. To open it to a network, put a reverse proxy with HTTPS in front of it (Caddy or nginx) and set `SENSOR_CHECK_URL` and `SENSOR_CHECK_HOSTS` in `.env`.

Back up the `data` folder and the database:

```bash
docker compose exec db pg_dump -U sensor sensor > backup.sql
```

## Connecting a machine

The gateway runs on a computer near the machine and sends its readings to the server.

```bash
pip install -r requirements-gateway.txt
cp gateway.example.json gateway.json     # MQTT topics, Modbus registers or a CSV folder
export SENSOR_CHECK_KEY=...              # Windows: set SENSOR_CHECK_KEY=...
python gateway.py gateway.json --test    # prints the readings, sends nothing
python gateway.py gateway.json
```

Readings are kept in a local file until the server has received them, so a lost connection loses no data. Node-RED or any other client can post the same JSON to `/api/ingest`. The **Connection** page of each machine shows an example request.

Send every sensor at every interval, also when its value has not changed. A sensor that is left out counts as missing.

## Project structure

```
app/              backend
  engine.py         reading files, machine state, sensor checks, limits, alarms
  live.py           live readings
  advanced.py       meter balance, expected value, early warning
  ranking.py        alarm order
  work.py           repair tickets, savings, event search
  notify.py         alarm messages
  accounts.py       users and roles
  db.py             database tables
web/              frontend (Next.js)
  components/       flow diagram, charts, tables
gateway.py        sends machine readings to the server
simulate.py       simulated compressor
check_metropt.py  benchmark on a public data set
tests/
```

The app can also be started in four steps, from checking files to the full version. See [PHASES.md](PHASES.md).

## Development

The frontend needs Node.js 20.9 or newer.

```bash
# terminal 1
SENSOR_CHECK_URL=http://localhost:3000 NO_BROWSER=1 python run.py

# terminal 2
cd web
npm install
npm run dev                      # http://localhost:3000
```

Build the frontend and pack it into the app:

```bash
cd web && npm run build && cd ..
python -m app.web
```

Run the tests:

```bash
pip install -r requirements-dev.txt
python -m pytest -n 4
python check_phases.py           # each phase on its own
```

The tests use SQLite. Set `SENSOR_CHECK_TEST_DB=postgresql://user:password@host/postgres` to run them on PostgreSQL.

## Advanced checks

| Check | How it decides |
| --- | --- |
| Meter balance | The sub-meters differ from the main meter by 5% more or less than in the normal period, for at least 12 hours |
| Expected value | Ridge regression predicts each sensor from the others. The difference has to last 12 hours |
| Early warning | The daily high or low has moved one way for at least 6 days and reaches its limit within 14 days |
| Alarm ranking | A fixed rule until there are 200 answers, then a small model if it does better on the newest answers |

Meter balance and expected value are shown as advice and never hold back an alarm. A live machine learns for 7 days before it raises alarms.

## Benchmark

`check_metropt.py` runs the checks on [MetroPT-3](https://archive.ics.uci.edu/dataset/791/metropt+3+dataset), seven months of readings from the air compressor of a metro train.

| | Result | Goal |
| --- | --- | --- |
| Reported air leaks found | 4 of 4 | 3 of 4 |
| Other messages, before any answers | about 22 a month | |
| Other messages, after one simulated round of answers | about 7 a month | 4 a month |

Three rules were adjusted after looking at this data set, so it is not an independent test. The data set lists only large leaks, so some of the other messages may be real problems.

## Known limits

- Not yet tested on data from a real factory or with a real PLC. The gateway was tested with local Modbus and MQTT servers.
- The default limits and waiting times are starting values and need tuning for each machine.

## Credits

Icons and colours come from [Siemens iX](https://github.com/siemens/ix) (MIT). The font is [Source Sans 3](https://github.com/adobe-fonts/source-sans) (OFL). This project is not connected to Siemens.
