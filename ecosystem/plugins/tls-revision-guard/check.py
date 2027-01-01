"""Reproduce all examples and verify tool cards, streaming and input immutability."""

import asyncio
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent


def read(path: Path):
    """Read an embedded UTF-8 test fixture."""
    return json.loads(path.read_text(encoding="utf-8"))


def match(actual, expected) -> None:
    """Compare a partial expected object, with strict scalar and array equality."""
    if isinstance(expected, dict):
        assert isinstance(actual, dict), actual
        for key, value in expected.items():
            assert key in actual, (key, actual)
            match(actual[key], value)
    else:
        assert type(actual) is type(expected) and actual == expected, (actual, expected)


async def main() -> None:
    """Import named tools exactly as declared in the manifest."""
    count = 0
    for item in read(ROOT / "manifest.json")["tools"]:
        spec = importlib.util.spec_from_file_location(
            item["class"], ROOT / item["file"]
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        tool = getattr(module, item["class"])()
        name = tool.card.name
        assert name == tool.card.id
        schema = read(ROOT / "schemas" / (name + ".json"))
        Draft202012Validator.check_schema(schema)
        assert tool.card.input_params == schema
        for case in read(ROOT / "examples" / (name + ".json")):
            x = deepcopy(case["inputs"])
            value = await tool.invoke(x)
            try:
                match(value, case["expect"])
                assert [v async for v in tool.stream(x)] == [value]
                assert x == case["inputs"]
                json.dumps(value, ensure_ascii=False, allow_nan=False)
            except Exception:
                print("FAILED", name, case["case"], value)
                raise
            print("PASS", name, case["case"])
            count += 1
    print("PASSED", count)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    asyncio.run(main())
