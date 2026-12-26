"""Bounded model-facing views of a local checklist."""

from collections import Counter


def progress(current):
    tasks = current["tasks"]
    counts = Counter(t["status"] for t in tasks)
    active = next((t for t in tasks if t["status"] == "active"), None)
    return {
        "revision": current["revision"],
        "paused": current["paused"],
        "done": counts["done"],
        "total": len(tasks) - counts["skipped"],
        "blocked": counts["blocked"],
        "skipped": counts["skipped"],
        "focus": {"id": active["id"], "title": active["title"]} if active else None,
    }


def overview(current):
    """Enough information for continuation, conflict recovery and session hooks."""
    result = progress(current)
    result["goal"] = current["goal"]
    result["blockers"] = []
    for task in current["tasks"]:
        if task["status"] == "blocked":
            result["blockers"].append({
                "id": task["id"], "title": task["title"][:100], "reason": task["note"][:140],
            })
            if len(result["blockers"]) == 3:
                break
    return result


def acknowledgement(current, changed):
    result = progress(current)
    result["changed"] = [{"id": t["id"], "status": t["status"]} for t in changed[:5]]
    if len(changed) > 5:
        result["more_changed"] = len(changed) - 5
    return result
