"""Start Sensor Check and open it in the browser:  python run.py  or, for one phase:  python run.py --phase 1"""
import argparse
import os
import threading
import webbrowser
from pathlib import Path

import uvicorn


def read_env(path=Path(__file__).with_name(".env")):
    """Settings from the .env file. What is already set on the computer wins."""
    if path.exists():
        for line in path.read_text("utf-8").splitlines():
            key, eq, value = line.partition("=")
            if eq and not key.lstrip().startswith("#"):
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


if __name__ == "__main__":
    read_env()
    say = argparse.ArgumentParser(description="Start Sensor Check.")
    say.add_argument("port", nargs="?", type=int, default=int(os.environ.get("PORT", 8000)))
    say.add_argument("--phase", choices="1234", help="1 files, 2 live, 3 more checks, 4 everything")
    said = say.parse_args()
    port = said.port
    if said.phase:
        os.environ["SENSOR_CHECK_PHASE"] = said.phase
    # 127.0.0.1 means only this computer can open it. Read "Open it to other computers" in the README before you change it.
    host = os.environ.get("HOST", "127.0.0.1")
    if not os.environ.get("NO_BROWSER"):
        threading.Timer(2, webbrowser.open, [f"http://127.0.0.1:{port}"]).start()
    print(f"Sensor Check is running at http://127.0.0.1:{port}  (press Ctrl+C to stop)", flush=True)
    uvicorn.run("app.main:app", host=host, port=port, log_level="warning")
