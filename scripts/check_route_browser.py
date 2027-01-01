"""Exercise directed routes by real browser actions only."""

from pathlib import Path
import os, subprocess, sys
from tempfile import TemporaryDirectory
from check_platform_http import ROOT, serve
from check_routes import CASES


def run(folder):
    folder.mkdir(exist_ok=False)
    for n, indices in enumerate([[0, 1, 2], [0, 2, 3], [0, 1, 5]]):
        with TemporaryDirectory() as tmp, serve(tmp, web=True) as c:
            for j, index in enumerate(indices):
                city, query, mode, _ = CASES[n][index]
                width = (375, 390, 430)[(j + n) % 3]
                variant = [
                    ["move", "switch", "move"],
                    ["move", "transit", "ferry"],
                    ["clock", "switch", "switch"],
                ][n][j]
                if variant == "switch":
                    mode = "foot"
                dest = folder / f"round-{n+1}-{city}-{width}"
                subprocess.run(
                    [
                        "node",
                        "scripts/check_request_times_web.mjs",
                        str(c.base_url).rstrip("/"),
                        str(dest),
                        str(width),
                        "route",
                    ],
                    cwd=ROOT,
                    check=True,
                    env={
                        **os.environ,
                        "TLS_CITY": city,
                        "TLS_QUERY": query,
                        "TLS_EXPECT": mode,
                        "TLS_VARIANT": variant,
                    },
                )
                print("PASS", dest.name, flush=True)


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve())
