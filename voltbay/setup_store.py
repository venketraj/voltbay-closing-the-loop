"""Bot setup versions (v1, v2, ...). Every approved fix makes a new version.

A version holds the bot's rules, its tool descriptions, data corrections and
the developer switches for code changes. Nothing changes without approval.
"""
import copy, json, time

from voltbay import logbook, storage

V1 = {
    "version": 1,
    "note": "Opening day setup",
    "bot_rules": [
        "Reply in 1 to 3 short, friendly sentences. Customers may write in English or Tanglish; reply the same way.",
        "Never invent order details, prices or stock numbers. Use the tools.",
        # Planted weakness: far too cautious, sends easy policy questions to staff.
        "For any question about returns, refunds or warranty, hand the chat to a human.",
    ],
    "tool_descriptions": {
        "find_order": "Look up an order by its order number, like VB1012.",
        "check_stock": "Check live stock and price for one product name or product code.",
        # Planted weakness: claims to give stock, but it does not.
        "search_products": "Search products, prices and stock by words. Use it for any product question.",
        "read_policy": "Read the shop policy: delivery, pickup, returns, refunds, warranty, support hours.",
        "hand_to_human": "Pass the chat to shop staff when you cannot help.",
    },
    "data_fixes": [],  # [{"sku", "field", "value"}]
    "switches": {"stock_memory_minutes": 0, "stock_word_match": False, "order_number_cleanup": False},
}

# Code changes the developer has already written, each behind a switch, one per problem.
# The app never turns these on by itself: the developer marks a code ticket done.
PREPARED = [
    ("check_stock", ("match", "fuzzy", "word", "strict", "partial", "exact", "substring", "spelling"),
     {"stock_word_match": True}, "Match product names word by word (SG90 servo finds SG90 micro servo)"),
    ("check_stock", ("slow", "cache", "memory", "remember", "speed", "fast", "delay", "warehouse", "latency", "wait"),
     {"stock_memory_minutes": 10}, "Remember stock for 10 minutes, so a slow warehouse item is not asked again"),
    ("find_order", (), {"order_number_cleanup": True}, "Accept order numbers typed with spaces or dashes (VB-1012)"),
]


def prepared_for(fix: dict):
    """The prepared change that matches a code fix: same tool, and its words match the problem."""
    words = " ".join(str(fix.get(k, "")) for k in ("title", "what_happened", "likely_cause", "change")).lower()
    options = [p for p in PREPARED if p[0] == fix.get("tool")]
    for p in options:
        if any(w in words for w in p[1]):
            return p
    return options[0] if len(options) == 1 else None


def current_version() -> int:
    cur = storage.get("setup", "current")
    old = storage.home() / "setup" / "current.txt"  # laptop state from before
    if not cur and not storage.GCP and old.exists():
        cur = {"version": int(old.read_text().strip())}
        storage.put("setup", "current", cur)
    if not cur:
        reset()
        return 1
    return int(cur["version"])


def get(version: int | None = None) -> dict:
    v = version or current_version()
    cfg = storage.get("setup", f"v{v}")
    if cfg is None:
        raise FileNotFoundError(f"bot setup v{v} not found")
    return cfg


def _all_versions() -> list[int]:
    return sorted(int(n[1:]) for n in storage.names("setup") if n.startswith("v") and n[1:].isdigit())


def versions() -> list[dict]:
    current_version()
    out = []
    for v in _all_versions():
        c = get(v)
        out.append({"version": c["version"], "note": c["note"], "created": c.get("created")})
    return out


def _save(cfg: dict) -> int:
    v = max([0] + _all_versions()) + 1
    cfg = {**cfg, "version": v, "created": time.time()}
    storage.put("setup", f"v{v}", cfg)
    storage.put("setup", "current", {"version": v})
    logbook.write("setup_changed", version=v, note=cfg["note"])
    return v


def reset() -> None:
    for v in _all_versions():
        storage.delete("setup", f"v{v}")
    storage.put("setup", "v1", {**V1, "created": time.time()})
    storage.put("setup", "current", {"version": 1})


def use(version: int) -> None:
    get(version)  # raises if missing
    storage.put("setup", "current", {"version": version})
    logbook.write("setup_changed", version=version, note=f"Switched back to v{version}")


def apply(fix: dict) -> int:
    """Make a new version from an approved data or bot-rule fix."""
    cfg = copy.deepcopy(get())
    k = fix["kind"]
    if k == "data":
        cfg["data_fixes"].append({"sku": fix["sku"], "field": fix["field"], "value": fix["value"]})
    elif k == "bot_rule":
        if fix.get("replaces") in cfg["bot_rules"]:
            cfg["bot_rules"].remove(fix["replaces"])
        cfg["bot_rules"].append(fix["text"])
    elif k == "tool_description":
        cfg["tool_descriptions"][fix["tool"]] = fix["text"]
    else:
        raise ValueError(f"{k} fixes are not applied by the app")
    cfg["note"] = f"Approved: {fix['title']}"
    return _save(cfg)


def developer_applied(fix: dict) -> int:
    """The developer says the code change for this fix is in. Turn on its prepared switch."""
    p = prepared_for(fix)
    if not p:
        raise ValueError(f"no prepared code change for {fix.get('tool')}")
    cfg = copy.deepcopy(get())
    cfg["switches"].update(p[2])
    cfg["note"] = f"Developer applied code: {fix['title']}"
    return _save(cfg)
