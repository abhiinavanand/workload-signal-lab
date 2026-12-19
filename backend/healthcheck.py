"""Check readiness using an operator-approved Host header."""
import os
import urllib.request

host = os.getenv("TRUSTED_HOSTS", "localhost").split(",")[0].strip()
request = urllib.request.Request("http://127.0.0.1:8000/ready", headers={"Host": host})
with urllib.request.urlopen(request, timeout=4) as response:
    if response.status != 200:
        raise SystemExit(1)
