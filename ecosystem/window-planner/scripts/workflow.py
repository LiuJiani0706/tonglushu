"""Run via the supplied host with scripts/ on its module path."""

import json
from swarmflow import agent, human, phase, log
from window_rules import (
    verify_input,
    inspect_slot,
    choices,
    verdict,
    outcome,
    review_answer,
)

META = {
    "name": "window-planner",
    "description": "Review one time slot while preserving reservations and availability.",
    "phases": [
        {
            "title": "Audit",
            "detail": "Validate the requested slot against read-only evidence.",
        },
        {"title": "Repair", "detail": "Replace a conflicting slot only, then recheck."},
        {
            "title": "Confirm",
            "detail": "Report the decision without writing to a calendar.",
        },
    ],
}


def parse_args(args):
    data = json.loads(args) if isinstance(args, str) else args
    verify_input(data)
    return data


async def run(args):
    args = parse_args(args)
    phase("Audit")
    first = inspect_slot(args, args["arrival"])
    log("Initial window: " + verdict(first))
    audits = [first]
    if first["unknown"]:
        return outcome(args, audits, "unknown")
    report = await agent(
        "Call check_window with slot=0 to inspect the requested time. Copy the entire tool result as JSON with exactly three keys: verdict, hard_count, unknown_count.",
        label="planner",
        phase="Audit",
        schema={
            "type": "object",
            "properties": {
                "verdict": {"type": "string"},
                "hard_count": {"type": "integer"},
                "unknown_count": {"type": "integer"},
            },
        },
    )
    if (
        report
        != {
            "verdict": verdict(first),
            "hard_count": len(first["hard"]),
            "unknown_count": len(first["unknown"]),
        }
        or type(report["hard_count"]) is not int
        or type(report["unknown_count"]) is not int
    ):
        raise ValueError("audit disagrees with tool")
    phase("Repair")
    if first["hard"]:
        options = choices(args)
        if options is None:
            return outcome(args, audits, "unknown")
        if not options:
            return outcome(args, audits, "infeasible")
        best = options[0]["at"]
        # Show the original candidate order. Independently verify the model's ranking.
        options.sort(key=lambda row: args["candidates"].index(row["at"]))
        slots = [
            {"index": i, "time": row["at"], "soft_conflicts": len(row["soft"])}
            for i, row in enumerate(options)
        ]
        for _ in range(2):
            pick = await agent(
                "Select a feasible index. Minimize soft_conflicts first, then choose the "
                + args["goal"]
                + " time. Return only a JSON object with integer key index. Options: "
                + json.dumps(slots),
                label="replanner",
                phase="Repair",
                schema={"type": "object", "properties": {"index": {"type": "integer"}}},
            )
            if (
                type(pick) is not dict
                or set(pick) != {"index"}
                or type(pick["index"]) is not int
            ):
                continue
            index = pick["index"]
            if index not in range(len(options)):
                continue
            verified = inspect_slot(args, options[index]["at"])
            audits.append(verified)
            if verified["unknown"]:
                return outcome(args, audits, "unknown")
            if not verified["hard"] and verified["at"] == best:
                break
        else:
            return outcome(args, audits, "invalid_choice")
    phase("Confirm")
    row = audits[-1]
    answer = await human(
        "Review "
        + args["item_id"]
        + " "
        + args["arrival"]
        + " -> "
        + row["at"]
        + ". Soft conflicts: "
        + str(len(row["soft"]))
        + ". Reply accept or reject. No publication.",
        label="reviewer",
        phase="Confirm",
    )
    return review_answer(args, audits, answer)
