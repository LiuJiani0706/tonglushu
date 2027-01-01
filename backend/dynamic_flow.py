"""Replan from a selected stop, then inspect the actual bounded proposal."""

from swarmflow import agent, phase

META = {
    "name": "trip-adjustment",
    "description": "Interpret a same-day change and audit the revised schedule",
    "phases": ["plan", "audit"],
}


async def run(args):
    phase("plan")
    plan = await agent(args["plan_prompt"], label="planner", schema=args["plan_schema"])
    phase("audit")
    audit = await agent(
        args["audit_prompt"], label="auditor", schema=args["audit_schema"]
    )
    return {"intent": plan["intent"], "audit": audit["summary"]}
