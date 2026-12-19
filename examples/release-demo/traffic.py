"""Send bounded local requests through the port-forwarded demo gateway."""
import argparse
import time
import urllib.error
import urllib.request

parser = argparse.ArgumentParser()
parser.add_argument("--seconds", type=int, default=60, choices=range(1, 181), metavar="1-180")
parser.add_argument("--port", type=int, default=18088)
args = parser.parse_args()
if not 1024 <= args.port <= 65535:
    parser.error("port must be between 1024 and 65535")
success = failures = 0
start = time.monotonic()
for i in range(args.seconds):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{args.port}/", timeout=3) as response:
            response.read()
        success += 1
    except (OSError, urllib.error.URLError):
        failures += 1
    time.sleep(max(0, start + i + 1 - time.monotonic()))
print(f"success={success} failed={failures} elapsed_seconds={time.monotonic()-start:.1f}")
