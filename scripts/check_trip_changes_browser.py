"""Run a real two-session H5 flow from a published, synthetic booking."""

from tempfile import TemporaryDirectory
from pathlib import Path
import sys, subprocess, json
from check_platform_http import ROOT, serve
from check_trip_changes import seed

folder = Path(sys.argv[1]).resolve()
folder.mkdir(exist_ok=False)
with TemporaryDirectory() as tmp, serve(tmp, web=True) as c:
    for width, case in [(375, "move"), (390, "cancel"), (430, "day")]:
        out = folder / case
        out.mkdir()

        def log(event, **fields):
            with (out / "seed.jsonl").open("a") as fp:
                print(
                    json.dumps(dict(event=event, **fields), ensure_ascii=False), file=fp
                )

        t = seed(c, log)
        subprocess.run(
            [
                "node",
                "scripts/check_trip_changes_web.mjs",
                str(c.base_url).rstrip("/"),
                t["id"],
                str(out),
                str(width),
                case,
            ],
            cwd=ROOT,
            check=True,
        )
        print("PASS", case, width, flush=True)
