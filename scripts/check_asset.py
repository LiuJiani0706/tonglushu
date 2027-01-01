"""Package only reviewed sources, then test an isolated JiuwenSwarm local import."""

import argparse
import asyncio
from hashlib import sha256
from importlib.metadata import version
from importlib.util import find_spec
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
NAME = "window-planner"
SOURCE = ROOT / "ecosystem" / NAME
FILES = """SKILL.md skill_display.md workflow.md bind.md dependencies.yaml README.md
LICENSE.md CHANGELOG.md requirements.lock roles/planner.md roles/replanner.md roles/reviewer.md
scripts/run_local.py scripts/workflow.py scripts/window_rules.py scripts/entry_window.py scripts/checks.py
schemas/input.json schemas/output.json examples/travel.json examples/meeting.json""".split()


def pack(dest):
    assert (SOURCE / "scripts/entry_window.py").read_bytes() == (
        ROOT / "backend/entry_window.py"
    ).read_bytes()
    with ZipFile(dest, "x") as z:
        for rel in sorted(FILES):
            path = SOURCE / rel
            assert path.resolve().is_relative_to(SOURCE) and not path.is_symlink()
            content = path.read_bytes()
            assert not any(
                marker in content
                for marker in [
                    b"/Users/",
                    b"BEGIN PRIVATE KEY",
                    b"sk-proj-",
                    b"MODEL_API_KEY=",
                ]
            )
            info = ZipInfo(NAME + "/" + rel)
            info.external_attr = 0o100644 << 16
            z.writestr(info, content, compress_type=ZIP_DEFLATED)
    print(
        "package",
        dest.name,
        len(FILES),
        "files",
        sha256(dest.read_bytes()).hexdigest(),
        flush=True,
    )


async def install(dest, folder, live):
    import backend.sdk_setup
    from jiuwenswarm.server.runtime.skill.skill_manager import SkillManager
    from jiuwenswarm.common.utils import get_agent_skills_dir

    base = Path(find_spec("jiuwenswarm").origin).parent
    validator = next((base / "resources").rglob("validate_swarmskill.py"))
    print(
        "workswarm",
        version("workswarm"),
        "archive",
        sha256(dest.read_bytes()).hexdigest(),
        flush=True,
    )
    with ZipFile(dest) as source:
        if sorted(source.namelist()) != sorted(NAME + "/" + n for n in FILES):
            raise ValueError("unexpected archive contents")
        for rel in FILES:
            if source.read(NAME + "/" + rel) != (SOURCE / rel).read_bytes():
                raise ValueError("archive differs from reviewed sources")
    manager = SkillManager()
    root = get_agent_skills_dir()
    assert (
        root.resolve().is_relative_to(folder.resolve())
        and NAME not in manager.list_installed_skill_dir_names()
    )
    result = await manager.handle_skills_import_local(dict(path=str(dest)))
    if not result.get("success"):
        raise RuntimeError(result.get("detail", "local import failed"))
    assert NAME in manager.list_installed_skill_dir_names()
    skills = (await manager.handle_skills_list({}))["skills"]
    entry = next(x for x in skills if x.get("name") == NAME)
    details = await manager.handle_skills_get(dict(name=NAME))
    assert (
        details
        and entry.get("kind") == "swarm-skill"
        and entry.get("source") == "local"
    )
    print(
        "listed and opened",
        NAME,
        {k: entry.get(k) for k in ("kind", "version", "source")},
        flush=True,
    )
    installed = root / NAME
    with ZipFile(dest) as z:
        assert set(z.namelist()) == {NAME + "/" + n for n in FILES}
        for rel in FILES:
            assert (installed / rel).read_bytes() == z.read(NAME + "/" + rel), rel
    print("PASS import and file comparison", len(FILES), flush=True)
    subprocess.run([sys.executable, "-B", str(validator), str(installed)], check=True)
    if live:
        subprocess.run(
            [
                sys.executable,
                "-B",
                "-u",
                str(installed / "scripts/checks.py"),
                "--live",
            ],
            cwd=folder,
            check=True,
        )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("assertions required")
    p = argparse.ArgumentParser()
    p.add_argument("archive", type=Path)
    p.add_argument("--pack", action="store_true")
    p.add_argument("--live", action="store_true")
    args = p.parse_args()
    sys.path.insert(0, str(ROOT))
    dest = args.archive.resolve()
    if args.pack:
        pack(dest)
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(
            HOME=tmp,
            JIUWENSWARM_DATA_DIR=str(Path(tmp) / "instance"),
            PYTHON_DOTENV_DISABLED="1",
        )
        asyncio.run(install(dest, Path(tmp), args.live))
