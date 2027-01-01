"""Run the real Beijing web flows on new loopback services, retaining each download."""

import argparse
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from check_platform_http import ROOT, serve


def run(folder, rounds):
    folder.mkdir(parents=True, exist_ok=False)
    for n in range(rounds):
        for width in (390, 375, 430):
            dest = folder / f"round-{n+1}-{width}"
            with TemporaryDirectory() as tmp, serve(tmp, web=True, preview=True) as c:
                subprocess.run(
                    [
                        "node",
                        "scripts/check_request_times_web.mjs",
                        str(c.base_url).rstrip("/"),
                        str(dest),
                        str(width),
                        "beijing",
                    ],
                    cwd=ROOT,
                    check=True,
                    env={**os.environ, "TLS_CASE": str(n % 3)},
                )
            print("PASS", dest.name, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--rounds", type=int, choices=(1, 2, 3), default=3)
    args = parser.parse_args()
    run(args.folder.resolve(), args.rounds)
