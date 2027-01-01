"""SwarmFlow for place discovery. Audit the actual proposed schedule after ranking."""

from swarmflow import agent, phase

META = {
    "name": "city-discovery",
    "description": "Rank local places and audit proposed stops",
    "phases": ["plan", "audit"],
}


async def run(args):
    phase("plan")
    ranking = await agent(
        args["plan_prompt"], label="planner", schema=args["plan_schema"]
    )
    phase("audit")
    audit = await agent(
        args["audit_prompt"], label="auditor", schema=args["audit_schema"]
    )
    return {"ranked": ranking["ranked"], "audit": audit["summary"]}
