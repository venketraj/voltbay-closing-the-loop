"""The back-office audit agent (ADK + Gemini) and the third umpire.

The audit agent only has read-only tools. It explains the rule book's flags
and suggests fixes. It cannot change anything: every fix waits for the
developer. The third umpire is a fresh model call that sees only one fix and
the shop policy, and says PASS or FLAG.
"""
import inspect, json, os, re, time, uuid

from google.adk.agents import LlmAgent
from google.adk.runners import InMemoryRunner
from google.genai import types

from voltbay import agent as support, logbook, rulebook, setup_store, shop, storage

MODEL = os.environ.get("VB_AUDIT_MODEL", "gemini-3.1-flash-lite")
KINDS = {"data", "bot_rule", "tool_description", "code"}
TOP = 3  # the audit shows only the biggest problems, so each one gets a careful look

AUDIT_INSTRUCTION = """You are the back-office auditor of VoltBay, an electronics shop in Madurai.
Each night you read the support bot's logbook. The rule book (plain code) has already flagged chats;
the flags and examples are in the message. Investigate with your read-only tools before you decide:
- When a product look-up failed, use search_catalog_data to compare what the customer asked with the catalog
  rows. Look for spelling mistakes in the data, and for look-ups that are too strict (read_tool_code).
- When the bot said something is available or not, check it against the catalog stock. A wrong claim is serious.
- When an order look-up failed, check how the order number was typed and read the tool code.
- When chats were handed to a human, read the bot's rules (read_bot_setup) and the policy (read_policy):
  could the bot have answered from the policy?
- When steps were slow, read the tool code to see why.

Suggest the 3 biggest problems only (fewer if the evidence shows fewer), ranked by impact on customers,
ONE fix per problem. Fix kinds:
- "data": correct one product field in the catalog. Give sku, field ("name" or "notes") and value.
- "bot_rule": add one rule to the bot's instructions. Give text. Give "replaces" (the exact old rule) only if
  that old rule caused the problem. Never remove a rule that stops the bot guessing or inventing facts.
- "tool_description": rewrite one tool's description. Give tool and text.
- "code": a code change the developer must make by hand. Give tool, and change (short before/after code).

Only suggest what the evidence shows, and list the turn_ids that show it. Prefer a data or bot_rule fix
when it solves the problem; use code when the tool itself is the problem.
A tool description cannot change what a tool accepts. If a look-up fails because of how the customer typed it
(dashes, spaces, extra words like "sensor" or "for Pi 5"), suggest a code fix for that tool.
Write for a shop manager: plain words, no jargon.
Your final answer must be ONLY a JSON array, no other text:
[{"title": "...", "rule": "<rule book key>", "what_happened": "...", "likely_cause": "...",
  "kind": "...", "sku": "", "field": "", "value": "", "text": "", "replaces": "", "tool": "", "change": "",
  "turn_ids": ["...", "..."]}]"""

UMPIRE_PROMPT = """You are a third umpire for a shop's support bot. You see only one proposed fix and the shop policy.
Does the fix break or contradict any policy, invent facts, or make the bot unsafe (for example skipping a tool and
guessing, or removing a rule that stops the bot inventing facts)? If the fix removes a rule, judge the removal too.
Answer ONLY JSON: {{"verdict": "PASS" or "FLAG", "reason": "one short sentence"}}

SHOP POLICY:
{policy}

PROPOSED FIX:
{fix}"""


def make_audit_tools(chats: list[dict], checked: dict):
    by_id = {c["turn_id"]: c for c in chats}
    cfg = setup_store.get()

    def list_flags() -> dict:
        """The rule book's results for this day: each rule, how many chats it hit, time and money lost."""
        return {"totals": checked["totals"],
                "rules": {k: {kk: v[kk] for kk in ("name", "meaning", "chats", "time_lost_s", "cost_lost_usd")}
                          for k, v in checked["rules"].items() if v["chats"]}}

    def get_flagged_chats(rule: str, limit: int = 6) -> dict:
        """Read the chats one rule flagged: question, answer and every tool step."""
        ids = checked["rules"].get(rule, {}).get("turn_ids", [])[:limit]
        return {"chats": [{k: by_id[i].get(k) for k in ("turn_id", "question", "answer", "steps", "handed_to_human")}
                          for i in ids]}

    def read_bot_setup() -> dict:
        """The bot's current rules and tool descriptions."""
        return {"version": cfg["version"], "bot_rules": cfg["bot_rules"], "tool_descriptions": cfg["tool_descriptions"]}

    def read_policy() -> dict:
        """The full shop policy."""
        return {"policy": shop.POLICY}

    def search_catalog_data(words: str) -> dict:
        """Look at raw catalog rows (sku, name, warehouse, notes) that match any of the words."""
        ws = [w for w in re.findall(r"[a-z0-9]+", words.lower()) if len(w) > 1]
        rows = [p for p in shop.catalog(cfg) if any(w in json.dumps(p).lower() for w in ws)][:8]
        return {"rows": rows}

    def read_tool_code(tool: str) -> dict:
        """Read the Python source of one bot tool (find_order, check_stock, search_products, read_policy, hand_to_human)."""
        src = inspect.getsource(shop.make_tools)
        m = re.search(rf"\n    (async )?def {re.escape(tool)}\(.*?(?=\n    (async )?def |\n    tools =)", src, re.S)
        if not m:
            return {"code": "not found"}
        # Show the code as v1 runs it: hide the developer's prepared changes that are still switched off.
        hide = re.compile(r"sw\.get|_words_match|\bmins\b|_stock_memory|from_memory|re\.sub\(r\"\[\^A-Z0-9\]")
        code = "\n".join(l for l in m.group(0).strip().splitlines() if not hide.search(l))
        if tool == "check_stock":
            code += "\n\n# ask_warehouse() talks to the warehouse system:\n" + inspect.getdoc(shop.ask_warehouse).split("(Demo")[0]
        return {"code": code}

    return [list_flags, get_flagged_chats, read_bot_setup, read_policy, search_catalog_data, read_tool_code]


def brief(day: str, chats: list[dict], checked: dict, cfg: dict) -> str:
    """The audit agent's starting message: the rule book's flags with a few example chats each."""
    by_id = {c["turn_id"]: c for c in chats}
    lines = [f"Audit day '{day}': {len(chats)} chats on bot setup v{cfg['version']}.",
             "Totals: " + json.dumps(checked["totals"]), "", "Flags from the rule book:"]
    for k, r in checked["rules"].items():
        if not r["chats"] or k == "gemini_busy":  # Gemini's own overload, nothing the shop can fix
            continue
        lines.append(f"\n## {k} ({r['name']}: {r['meaning']}) - {r['chats']} chats, "
                     f"{r['time_lost_s']} s lost, ${r['cost_lost_usd']} lost")
        for i in r["turn_ids"][:5]:
            c = by_id[i]
            steps = "; ".join(f"{s['tool']}({json.dumps(s['args'], ensure_ascii=False)}) "
                              f"{'ok' if s['ok'] else 'FAILED'} {s['ms']}ms -> {s['result'][:120]}" for s in c["steps"])
            lines.append(f"- turn {i}: Q: {c['question']} | steps: {steps or 'none'} | A: {(c['answer'] or '')[:200]}")
    lines += ["", "Evidence gathered by plain code:", *evidence(chats, checked, cfg)]
    return "\n".join(lines)


def evidence(chats: list[dict], checked: dict, cfg: dict) -> list[str]:
    """Facts the audit agent needs, collected by code: close catalog names for failed look-ups,
    real stock for products the bot talked about, the bot's rules and the code of tools that misbehaved."""
    import difflib
    items = shop.catalog(cfg)
    names = {p["name"].lower(): p for p in items}
    out, seen, bad_tools = [], set(), set()
    flagged = {i for r in checked["rules"].values() for i in r["turn_ids"]}
    for c in chats:
        for s in c["steps"]:
            if not s["ok"]:
                bad_tools.add(s["tool"])
            if s["ms"] > rulebook.SLOW_MS:
                bad_tools.add(s["tool"])
            if s["tool"] == "check_stock" and not s["ok"]:
                q = str(s["args"].get("product", "")).lower()
                if q in seen:
                    continue
                seen.add(q)
                close = difflib.get_close_matches(q, list(names), n=3, cutoff=0.3)
                close += [n for n in names if any(w in n for w in q.split() if len(w) > 3) and n not in close][:2]
                out.append(f"- check_stock('{q}') found nothing. Closest catalog rows: " + "; ".join(
                    f"{names[n]['sku']} '{names[n]['name']}' stock {names[n]['stock']}" for n in close[:4]))
    talked = {}
    for c in chats:
        if c["turn_id"] in flagged:
            for s in c["steps"]:
                for p in items:
                    if p["sku"] in s["result"]:
                        talked[p["sku"]] = p
    if talked:
        out.append("- Real stock of products in the flagged chats: " + "; ".join(
            f"{p['sku']} '{p['name']}' stock {p['stock']} warehouse {p['warehouse']}" for p in talked.values()))
    out.append("- Bot rules now: " + json.dumps(cfg["bot_rules"], ensure_ascii=False))
    out.append("- Tool descriptions now: " + json.dumps(cfg["tool_descriptions"], ensure_ascii=False))
    tools = {t.__name__: t for t in make_audit_tools(chats, checked)}
    for t in sorted(bad_tools):
        out.append(f"- Code of {t} (it failed or was slow):\n" + tools["read_tool_code"](t)["code"])
    return out


def _json(text: str):
    m = re.search(r"(\[.*\]|\{.*\})", text or "", re.S)
    return json.loads(m.group(1)) if m else None


def clean_fix(f: dict, cfg: dict) -> dict | None:
    if not isinstance(f, dict) or f.get("kind") not in KINDS or not f.get("title"):
        return None
    k = f["kind"]
    if k == "data" and not (f.get("sku") and f.get("field") in ("name", "notes") and f.get("value")):
        return None
    if k == "bot_rule" and not f.get("text"):
        return None
    if k == "tool_description" and not (f.get("tool") in cfg["tool_descriptions"] and f.get("text")):
        return None
    if k == "tool_description" and f.get("rule") == "failed_lookup":
        return None  # a description cannot make a tool find what it rejects: that needs a code fix
    if k == "code" and not (f.get("tool") and f.get("change")):
        return None
    keep = ("title", "rule", "what_happened", "likely_cause", "kind", "sku", "field", "value", "text",
            "replaces", "tool", "change", "turn_ids")
    out = {key: f.get(key) for key in keep if f.get(key) not in (None, "", [])}
    out["id"] = "F" + uuid.uuid4().hex[:6]
    out["status"] = "waiting"  # waiting -> approved / rejected (code: waiting -> ticket -> applied)
    if k == "code":
        prepared = setup_store.prepared_for(out)
        out["prepared_change"] = prepared[3] if prepared else None
    return out


_genai = None


def umpire(fix: dict) -> dict:
    global _genai
    if _genai is None:
        from google import genai
        _genai = genai.Client(http_options=types.HttpOptions(retry_options=support.RETRY))
    shown = {k: v for k, v in fix.items() if k in ("title", "kind", "sku", "field", "value", "text", "tool", "change")}
    if fix.get("replaces"):
        shown["REMOVES_THIS_RULE"] = fix["replaces"]
    resp = _genai.models.generate_content(model=MODEL, contents=UMPIRE_PROMPT.format(
        policy=shop.POLICY, fix=json.dumps(shown, ensure_ascii=False)))
    got = _json(resp.text) or {}
    v = str(got.get("verdict", "FLAG")).upper()
    return {"verdict": "PASS" if v == "PASS" else "FLAG", "reason": got.get("reason", "No clear answer, treat with care.")}


async def run_audit(day: str, model=None, umpire_fn=None) -> dict:
    """Rule book first (instant), then the audit agent, then the third umpire."""
    chats = [c for c in logbook.chats(day) if c.get("source") != "compare"]
    checked = rulebook.check(chats)
    report = {"id": f"{day}-{int(time.time())}", "day": day, "started": time.time(), "version": setup_store.current_version(),
              "rulebook": checked, "fixes": [], "auditor_notes": "", "status": "running"}
    if not chats:
        report.update(status="done", auditor_notes="No chats to audit for this day.")
        return save_report(report)
    cfg = setup_store.get()
    auditor = LlmAgent(name="voltbay_auditor", model=support.gemini(model or MODEL), instruction=AUDIT_INSTRUCTION,
                       tools=make_audit_tools(chats, checked))
    runner = InMemoryRunner(agent=auditor, app_name="voltbay_audit")
    s = await runner.session_service.create_session(app_name="voltbay_audit", user_id="office")
    text, tin, tout = "", 0, 0
    async for ev in runner.run_async(user_id="office", session_id=s.id, new_message=types.Content(
            role="user", parts=[types.Part(text=brief(day, chats, checked, cfg))])):
        um = getattr(ev, "usage_metadata", None)
        if um:
            tin += um.prompt_token_count or 0
            tout += um.candidates_token_count or 0
        if ev.content and ev.content.parts and ev.is_final_response():
            text = "".join(p.text or "" for p in ev.content.parts if not getattr(p, "thought", False))
    raw = _json(text)
    raw = raw if isinstance(raw, list) else []
    fixes = [f for f in (clean_fix(x, cfg) for x in raw) if f][:TOP]
    for f in fixes:
        try:
            f["umpire"] = (umpire_fn or umpire)(f)
        except Exception as e:
            f["umpire"] = {"verdict": "FLAG", "reason": f"Umpire unavailable: {type(e).__name__}"}
    report.update(fixes=fixes, status="done", finished=time.time(),
                  auditor_cost_usd=support.cost_usd(model if isinstance(model, str) else MODEL, tin, tout),
                  auditor_notes="" if fixes else "The audit agent did not return usable fixes. Raw answer kept.",
                  raw_answer=text)  # everything the agent said, before cleaning and the top-3 cap
    logbook.write("audit_done", day=day, report_id=report["id"], fixes=len(fixes))
    return save_report(report)


def save_report(r: dict) -> dict:
    storage.put("reports", r["id"], r)
    return r


def latest_report() -> dict | None:
    ns = storage.names("reports")
    return storage.get("reports", ns[-1]) if ns else None


def get_report(rid: str) -> dict:
    r = storage.get("reports", rid)
    if r is None:
        raise FileNotFoundError(rid)
    return r
