"""Exercise the same cases by touch including edits, retries, release and a real file download."""

import argparse
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from check_platform_http import ROOT, serve
from check_cities import CASES


def run(folder, rounds):
    folder.mkdir(parents=True, exist_ok=False)
    for n in range(rounds):
        with TemporaryDirectory() as tmp, serve(tmp, web=True) as c:
            for index, (city, query, excluded, expected) in enumerate(CASES[n]):
                width = (390, 375, 430)[(n + index) % 3]
                dest = folder / f"round-{n+1}-{city}-{width}"
                subprocess.run(
                    [
                        "node",
                        "scripts/check_request_times_web.mjs",
                        str(c.base_url).rstrip("/"),
                        str(dest),
                        str(width),
                        "city",
                    ],
                    cwd=ROOT,
                    check=True,
                    env={
                        **os.environ,
                        "TLS_CASE": str(n),
                        "TLS_CITY": city,
                        "TLS_QUERY": query,
                        "TLS_EXCLUDE": excluded,
                        "TLS_EXPECT": expected or "",
                    },
                )
                print("PASS", dest.name, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--rounds", type=int, choices=(1, 2, 3), default=3)
    args = parser.parse_args()
    run(args.folder.resolve(), args.rounds)
