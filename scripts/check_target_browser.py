"""Exercise browser-side and direct service-side rejections before a successful correction."""

from tempfile import TemporaryDirectory
from pathlib import Path
import sys, subprocess, json

from check_platform_http import ROOT, serve
from check_trip_changes import seed
from check_dynamic_targets import CASES


def run(folder):
    folder.mkdir(exist_ok=False)
    with TemporaryDirectory() as tmp, serve(tmp, web=True) as c:
        for width, query in [
            (375, CASES[-1]),
            (390, "第二站推迟半小时"),
            (430, "推迟半小时，晚餐别动"),
        ]:
            out = folder / str(width)
            out.mkdir()

            def log(event, **fields):
                with (out / "seed.jsonl").open("a") as fp:
                    print(
                        json.dumps(dict(event=event, **fields), ensure_ascii=False),
                        file=fp,
                    )

            t = seed(c, log)
            subprocess.run(
                [
                    "node",
                    "scripts/check_target_browser.mjs",
                    str(c.base_url).rstrip("/"),
                    t["id"],
                    str(out),
                    str(width),
                    query,
                    *CASES[:5],
                ],
                cwd=ROOT,
                check=True,
            )
            print("PASS", width, query, flush=True)


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve())
