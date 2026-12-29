# The four phases

Sensor Check is one project in four phases. Each phase is a working app that adds modules to the phase before it. Finish and try one phase before you start the next.

| Phase | What it adds | Start it |
| --- | --- | --- |
| 1. Check files (MVP) | File upload, setup, time cleaning, machine state, sensor checks, limits, alarm rules, answers, report | `python run.py --phase 1` |
| 2. Go live | Live readings, database, alarm messages, accounts | `python run.py --phase 2` |
| 3. Catch more, with less setup | Many machines, meter balance, expected value, early warning | `python run.py --phase 3` |
| 4. Grow the value | Alarm ranking, repair tickets, savings report, connections | `python run.py --phase 4` |

`python run.py` without a phase starts phase 4, which is everything. All phases use the same `data` folder, so your files, machines and answers stay when you move on. Pages of a later phase stay closed and tell you which phase they belong to.

For Docker, set `SENSOR_CHECK_PHASE` in `.env` to 2, 3 or 4. Phase 1 is only for one computer.

## Test the phases

```
pip install -r requirements-dev.txt
python check_phases.py          # all four, one after the other
python check_phases.py 1        # only phase 1
```

Each run limits the app to that phase, then tests that phase and every phase before it.

## Try each phase yourself

**Phase 1.** Click **See a finished report first**. You should see 8 sensor problems and 3 machine alarms. Mark one alarm as false and approve the new limit. There is no login, so the app only opens on the computer where it runs. If the data folder already has accounts, phase 1 asks for the login too.

**Phase 2.** Make the first account. Add a machine named `Demo compressor`, make its key, and run `python simulate.py YOUR_KEY --machine "Demo compressor"`. After one or two minutes the machine shows a frozen thermometer and a motor that draws too much. Fill in the SMTP lines in `.env` to get the alarm by email.

**Phase 3.** Add a second machine and copy the setup from the first. Open **Setup** on the machine page to choose a main meter and the meters under it, and to switch the expected value check on or off. Early warnings need about a week of readings that move slowly.

**Phase 4.** Open an alarm and make a repair ticket from it. Enter your energy price in **Settings**, then open **Savings**. Repair tickets are under **Repairs**. Make a key in **Connections** for another system. The alarm order starts to learn after 200 answers.

## Before you go to the next phase

| From | To | Check this first |
| --- | --- | --- |
| 1 | 2 | One real factory file, checked with the people who work there: at least 8 of 10 sensor problems are right |
| 2 | 3 | One month beside the existing alarms: 4 or fewer false messages a month |
| 3 | 4 | Customers pay every month |

On readings from one real train compressor (MetroPT-3) the app found 4 of 4 air leaks but sent about 7 other messages a month, so the second goal is not met yet.
