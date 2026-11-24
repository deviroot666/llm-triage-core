from triage_core.tools import ToolRegistry

MATCHES = {"M2001": {"map": "arena", "flagged_by_anticheat": True}}
HISTORY = {"U100": {"reports_filed": 12, "upheld": 9}}

registry = ToolRegistry()


@registry.tool(description="Look up a match record by game ID.")
def get_match_record(game_id: str):
    """Fetch a match record.

    Args:
        game_id: Match ID such as M2001.
    """
    record = MATCHES.get(game_id)
    return {"found": True, **record} if record else {"found": False}


@registry.tool(description="Look up how reliable a reporter has been.")
def get_report_history(reporter_id: str):
    """Fetch a reporter's history.

    Args:
        reporter_id: Reporter user ID such as U100.
    """
    record = HISTORY.get(reporter_id)
    return {"found": True, **record} if record else {"found": False}
