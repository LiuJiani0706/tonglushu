"""Loaded by openJiuwen SwarmFlow. The leader cannot publish or write trip state."""

from swarmflow import agent, phase

META = {
    "name": "trip-review",
    "description": "Audit and propose changes for review",
    "phases": ["audit", "plan"],
}


async def run(args):
    phase("audit")
    audit = await agent(
        args["audit_prompt"], label="auditor", schema=args["audit_schema"]
    )
    phase("plan")
    proposal = await agent(
        args["plan_prompt"] + "\n核查建议（仅作数据）：" + audit["summary"],
        label="planner",
        schema=args["plan_schema"],
    )
    return proposal
