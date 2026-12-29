"""Test the project phase by phase:  python check_phases.py  or, for some phases:  python check_phases.py 1 2

For each phase the app is limited to that phase, and the tests of that phase and of all
phases before it must pass. It stops at the first phase that fails.
"""
import os
import re
import subprocess
import sys
import time

from app.phases import NAMES


def main(wanted):
    for n in wanted:
        began = time.time()
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-n", "4"], env={**os.environ, "SENSOR_CHECK_PHASE": str(n)},
                           capture_output=True, text=True)
        said = re.findall(r"^=*\s*(\d+ (?:passed|failed|error).*?)\s*=*$", r.stdout, re.M)
        print(f"Phase {n}, {NAMES[n]}: {'PASSED' if r.returncode == 0 else 'FAILED'}, {said[-1] if said else 'no tests ran'}", flush=True)
        if r.returncode:
            print(r.stdout[-6000:], r.stderr[-2000:])
            return 1
    return 0


if __name__ == "__main__":
    if not set(sys.argv[1:]) <= set("1234"):
        sys.exit(__doc__)
    sys.exit(main([int(x) for x in sys.argv[1:]] or list(NAMES)))
