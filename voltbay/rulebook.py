"""The rule book: fixed checks over the logbook. Plain code, no AI.
Same chats in, same flags out, every time. This is the evidence."""
import re
from statistics import mean

SLOW_MS = 2000
# Words that show the bot told the customer it could not find something.
SORRY = re.compile(r"couldn.?t find|could not find|can.?t find|cannot find|unable to find|not able to find|"
                   r"no record|not found|no order|couldn.?t locate|double.?check|check the (order )?number", re.I)

RULES = {
    "extra_steps": ("🔁", "Extra steps", "More than 2 tools, the same tool twice, or a search and then a stock check for one question"),
    "quiet_failure": ("🤫", "Quiet failure", "A tool failed, but the bot answered as if all was fine"),
    "failed_lookup": ("🔍", "Failed look-up", "A tool could not find what the customer asked for"),
    "slow_step": ("🐢", "Slow step", f"A tool took more than {SLOW_MS // 1000} seconds"),
    "handed_to_human": ("🙋", "Handed to a human", "The bot gave up and passed the chat to staff"),
    "costly_chat": ("💸", "Costly chat", "Cost more than twice the average chat"),
    "unhappy": ("👎", "Unhappy customer", "The customer pressed thumbs down"),
    "error": ("💥", "Bot error", "The bot crashed or the model call failed"),
    "gemini_busy": ("⏳", "Gemini busy", "Gemini was overloaded (429) even after retries: not the bot's fault"),
}


def _busy(chat: dict) -> bool:
    e = chat.get("error") or ""
    return bool(chat.get("gemini_busy")) or "ResourceExhausted" in e or "429" in e


def _extra_calls(steps) -> int:
    tools = [s["tool"] for s in steps]
    extra = len(tools) - len(set(tools)) + max(0, len(set(tools)) - 2)
    for a, b in zip(tools, tools[1:]):
        if a == "search_products" and b == "check_stock":
            extra += 1
    return extra


def flags_for(chat: dict, avg_cost: float) -> dict:
    steps = chat.get("steps", [])
    f = {}
    if _extra_calls(steps):
        f["extra_steps"] = _extra_calls(steps)
    failed = [s for s in steps if not s["ok"]]
    if failed:
        f["failed_lookup"] = len(failed)
    if failed and not chat.get("handed_to_human") and not SORRY.search(chat.get("answer") or ""):
        f["quiet_failure"] = 1
    slow = [s for s in steps if s["ms"] > SLOW_MS]
    if slow:
        f["slow_step"] = len(slow)
    if chat.get("handed_to_human"):
        f["handed_to_human"] = 1
    if avg_cost and chat.get("cost_usd", 0) > 2 * avg_cost:
        f["costly_chat"] = 1
    if chat.get("vote") == "down":
        f["unhappy"] = 1
    if chat.get("error"):
        f["gemini_busy" if _busy(chat) else "error"] = 1
    return f


def stats(chats: list[dict]) -> dict:
    """Plain numbers for one group of chats (one day, or one bot version)."""
    if not chats:
        return {"chats": 0}
    avg_cost = mean(c.get("cost_usd", 0) for c in chats)
    fl = [flags_for(c, avg_cost) for c in chats]
    stock_ms = sorted(s["ms"] for c in chats for s in c.get("steps", []) if s["tool"] == "check_stock" and s["ok"])
    n = len(chats)
    return {
        "chats": n,
        "steps_per_chat": round(mean(len(c.get("steps", [])) for c in chats), 2),
        "extra_steps": sum(f.get("extra_steps", 0) for f in fl),
        "failed_lookups": sum(f.get("failed_lookup", 0) for f in fl),
        "quiet_failures": sum("quiet_failure" in f for f in fl),
        "slow_steps": sum(f.get("slow_step", 0) for f in fl),
        "handed_to_human_pct": round(100 * sum("handed_to_human" in f for f in fl) / n, 1),
        "avg_reply_s": round(mean(c.get("ms", 0) for c in chats) / 1000, 2),
        "stock_check_typical_s": round(stock_ms[len(stock_ms) // 2] / 1000, 2) if stock_ms else None,
        "cost_per_chat_usd": round(avg_cost, 6),
        "thumbs_down": sum("unhappy" in f for f in fl),
        "errors": sum("error" in f for f in fl),
        "gemini_busy": sum("gemini_busy" in f for f in fl),
    }


def check(chats: list[dict]) -> dict:
    """Run every rule. Returns, per rule: count, the chats it hit, and time and money lost."""
    avg_cost = mean(c.get("cost_usd", 0) for c in chats) if chats else 0
    out = {k: {"icon": i, "name": n, "meaning": m, "chats": 0, "turn_ids": [], "time_lost_s": 0.0,
               "cost_lost_usd": 0.0} for k, (i, n, m) in RULES.items()}
    for c in chats:
        for k, v in flags_for(c, avg_cost).items():
            r = out[k]
            r["chats"] += 1
            r["turn_ids"].append(c["turn_id"])
            steps = c.get("steps", [])
            if k == "extra_steps" and steps:
                per = c.get("cost_usd", 0) / max(1, len(steps))
                r["cost_lost_usd"] += per * v
                r["time_lost_s"] += sum(sorted(s["ms"] for s in steps)[:v]) / 1000
            if k == "slow_step":
                r["time_lost_s"] += sum(s["ms"] - SLOW_MS for s in steps if s["ms"] > SLOW_MS) / 1000
            if k == "costly_chat":
                r["cost_lost_usd"] += c.get("cost_usd", 0) - avg_cost
    for r in out.values():
        r["time_lost_s"] = round(r["time_lost_s"], 1)
        r["cost_lost_usd"] = round(r["cost_lost_usd"], 6)
    return {"totals": stats(chats), "rules": out}
