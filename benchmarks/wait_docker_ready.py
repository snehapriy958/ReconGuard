"""Wait a bounded time for the local Docker Engine to accept requests."""
from __future__ import annotations

import subprocess
import sys
import time


def main() -> int:
    deadline = time.monotonic() + 180
    last_error = "Docker Engine did not respond"
    while time.monotonic() < deadline:
        result = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0:
            print(f"DOCKER_READY server_version={result.stdout.strip()}")
            return 0
        last_error = result.stderr.strip()
        time.sleep(5)
    print(f"DOCKER_NOT_READY error={last_error}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
