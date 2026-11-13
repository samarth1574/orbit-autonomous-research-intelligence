"""Container health check for the ORBIT backend image (API and worker roles).

    python docker/healthcheck.py           liveness: GET /api/health (API role)
    python docker/healthcheck.py --ready   readiness: GET /api/ready (database reachable)

The role is read from PID 1's command line: for the API (uvicorn) the check
calls the local HTTP endpoint; for the worker and one-off commands (migrations)
the container is healthy while its main process runs, because they serve no
HTTP. Standard library only; prints nothing (health output is not logged).
"""

from __future__ import annotations

import os
import sys
import urllib.request


def _pid1_command() -> bytes:
    try:
        with open("/proc/1/cmdline", "rb") as handle:
            return handle.read().replace(b"\0", b" ")
    except OSError:
        return b""


def main(argv: list[str]) -> int:
    if b"uvicorn" not in _pid1_command():
        return 0
    path = "/api/ready" if "--ready" in argv else "/api/health"
    port = int(os.environ.get("PORT", "8000"))
    url = f"http://127.0.0.1:{port}{path}"  # fixed local URL; never user input
    try:
        with urllib.request.urlopen(url, timeout=4) as response:
            return 0 if response.status == 200 else 1
    except OSError:
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
