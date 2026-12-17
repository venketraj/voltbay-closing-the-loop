"""Offline tests: fake models stand in for Gemini, everything else is real."""
import asyncio, json, re

import pytest
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.genai import types

from voltbay import agent, auditor, logbook, rulebook, setup_store, shop, storage

U = types.GenerateContentResponseUsageMetadata(prompt_token_count=100, candidates_token_count=20)


def call(name, **args):
    return LlmResponse(content=types.Content(role="model", parts=[types.Part(
        function_call=types.FunctionCall(name=name, args=args))]), usage_metadata=U)


def say(text):
    return LlmResponse(content=types.Content(role="model", parts=[types.Part(text=text)]), usage_metadata=U)


class FakeShopLlm(BaseLlm):
    """Acts like v1's habits: searches before checking stock, hands warranty to a human."""
    model: str = "fake-shop"

    async def generate_content_async(self, llm_request, stream=False):
        last = llm_request.contents[-1].parts[0]
        users = [c for c in llm_request.contents if c.role == "user" and c.parts[0].text]
        q = users[-1].parts[0].text.lower()
        done = [p.function_response.name for c in llm_request.contents for p in c.parts if p.function_response]
        if "order" in q:
            if not done:
                yield call("find_order", order_number=re.search(r"vb[\s-]?\d+", q).group(0))
            else:
                yield say("Your order is on the way.")
        elif "stock" in q:
            if not done:
                yield call("search_products", words=q)
            elif done == ["search_products"]:
                yield call("check_stock", product="Raspberry Pi 5")
            else:
                yield say("It is in stock.")
        elif "warranty" in q:
            yield call("hand_to_human", reason="warranty") if not done else say("Staff will reply.")
        else:
            yield say("Hello from VoltBay!")


class FakeAuditLlm(BaseLlm):
    model: str = "fake-audit"

    async def generate_content_async(self, llm_request, stream=False):
        last = llm_request.contents[-1].parts[0]
        if not last.function_response:
            yield call("list_flags")
        elif last.function_response.name == "list_flags":
            yield call("read_tool_code", tool="check_stock")
        else:
            yield say("Here you go:\n```json\n" + json.dumps([
                {"title": "Fix Pi 5 spelling", "rule": "quiet_failure", "kind": "data", "sku": "VB-PI5-4G",
                 "field": "name", "value": "Raspberry Pi 5 (4 GB)"},
                {"title": "Answer warranty from policy", "rule": "handed_to_human", "kind": "bot_rule",
                 "text": "Use read_policy for returns, refunds and warranty.",
                 "replaces": "For any question about returns, refunds or warranty, hand the chat to a human."},
                {"title": "broken", "kind": "delete_everything"},
                {"title": "Remember stock", "kind": "code", "tool": "check_stock", "change": "cache it, the warehouse is slow"},
                {"title": "Clear search description", "kind": "tool_description", "tool": "search_products",
                 "text": "Find products by words. Does not give stock."},  # 4th valid fix: cut by the top-3 cap
            ]) + "\n```")


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("VB_HOME", str(tmp_path))
    shop._stock_memory.clear()
    logbook._try = None
    setup_store.reset()
    yield tmp_path


def ask(bot, q, **kw):
    return asyncio.run(bot.answer(q, **kw))


def test_every_tool_call_is_logged_by_hooks():
    bot = agent.SupportBot(model=FakeShopLlm())
    t = ask(bot, "Is the Pi in stock?", day="d1")
    assert [s["tool"] for s in t["steps"]] == ["search_products", "check_stock"]
    assert t["steps"][1]["ok"] is False  # typo in the catalog: Rasberry
    lines = logbook.read("tool_call")
    assert [l["tool"] for l in lines] == ["search_products", "check_stock"]
    assert t["tokens_in"] == 300 and t["version"] == 1


def test_conversation_is_remembered_in_one_chat():
    bot = agent.SupportBot(model=FakeShopLlm())
    a = ask(bot, "hi", chat_id="c1")
    b = ask(bot, "hello again", chat_id="c1")
    assert a["chat_id"] == b["chat_id"] == "c1"
    sess = asyncio.run(agent.SESSIONS.get_session(app_name="voltbay", user_id="cust", session_id="c1"))
    assert len([e for e in sess.events if e.author == "user"]) == 2


def test_rulebook_flags_are_deterministic():
    bot = agent.SupportBot(model=FakeShopLlm())
    for q in ["Is the Pi in stock?", "warranty please", "Where is order VB-1012?"]:
        ask(bot, q, day="d1")
    r1 = rulebook.check(logbook.chats("d1"))
    r2 = rulebook.check(logbook.chats("d1"))
    assert r1 == r2
    assert r1["rules"]["extra_steps"]["chats"] == 1
    assert r1["rules"]["handed_to_human"]["chats"] == 1
    # "VB-1012" fails in v1 (no clean-up) and the fake bot says it is on the way: quiet failure
    assert r1["rules"]["quiet_failure"]["chats"] == 2
    assert r1["totals"]["chats"] == 3


def test_feedback_joins_chat():
    bot = agent.SupportBot(model=FakeShopLlm())
    t = ask(bot, "hi", day="d1")
    logbook.write("feedback", turn_id=t["turn_id"], vote="down")
    assert rulebook.check(logbook.chats("d1"))["rules"]["unhappy"]["chats"] == 1


def run_fake_audit():
    bot = agent.SupportBot(model=FakeShopLlm())
    for q in ["Is the Pi in stock?", "warranty please"]:
        ask(bot, q, day="d1")
    return asyncio.run(auditor.run_audit("d1", model=FakeAuditLlm(),
                                         umpire_fn=lambda f: {"verdict": "PASS", "reason": "ok"}))


def test_audit_suggests_but_changes_nothing():
    r = run_fake_audit()
    assert [f["kind"] for f in r["fixes"]] == ["data", "bot_rule", "code"]  # top 3 only, broken one dropped
    assert all(f["status"] == "waiting" and f["umpire"]["verdict"] == "PASS" for f in r["fixes"])
    assert setup_store.current_version() == 1
    assert r["fixes"][2]["prepared_change"].startswith("Remember stock")
    assert auditor.latest_report()["id"] == r["id"]
    assert "Clear search description" in r["raw_answer"]  # raw answer kept, even what the top-3 cap cut


def test_description_fix_for_failed_lookup_is_dropped():
    cfg = setup_store.get()
    wrong = {"title": "Order formats", "rule": "failed_lookup", "kind": "tool_description", "tool": "find_order",
             "text": "Look up an order including the hyphen, like VB-1012."}
    assert auditor.clean_fix(wrong, cfg) is None
    code = {"title": "Order formats", "rule": "failed_lookup", "kind": "code", "tool": "find_order",
            "change": "strip dashes and spaces"}
    assert auditor.clean_fix(code, cfg)["prepared_change"].startswith("Accept order numbers")


def test_approvals_make_new_versions():
    r = run_fake_audit()
    data, rule, code = r["fixes"]
    desc = {"title": "Clear search description", "kind": "tool_description", "tool": "search_products",
            "text": "Find products by words. Does not give stock."}
    assert setup_store.apply(data) == 2
    assert any(p["name"] == "Raspberry Pi 5 (4 GB)" for p in shop.catalog(setup_store.get()))
    setup_store.apply(rule)
    cfg = setup_store.get()
    assert rule["text"] in cfg["bot_rules"] and rule["replaces"] not in cfg["bot_rules"]
    setup_store.apply(desc)
    assert setup_store.get()["tool_descriptions"]["search_products"].startswith("Find products")
    with pytest.raises(ValueError):
        setup_store.apply(code)
    assert setup_store.developer_applied(code) == 5
    assert setup_store.get()["switches"]["stock_memory_minutes"] == 10
    assert not setup_store.get()["switches"]["stock_word_match"]
    assert setup_store.prepared_for({"tool": "check_stock", "title": "Too strict name match"})[2] == {"stock_word_match": True}
    setup_store.use(1)
    assert setup_store.current_version() == 1 and setup_store.get()["switches"]["stock_memory_minutes"] == 0


def test_fixed_bot_answers_better():
    bot = agent.SupportBot(model=FakeShopLlm())
    assert ask(bot, "Is the Pi in stock?")["steps"][1]["ok"] is False
    run = run_fake_audit()
    setup_store.apply(run["fixes"][0])
    assert ask(bot, "Is the Pi in stock?")["steps"][1]["ok"] is True


def test_stock_name_ignores_spaces_but_typo_still_fails():
    check = lambda cfg, q: asyncio.run(shop.make_tools(cfg)[1](q))
    v1 = setup_store.get()
    assert "error" in check(v1, "Raspberry Pi 5 4GB")  # planted typo "Rasberry" still fails on v1
    fixed = {**v1, "data_fixes": [{"sku": "VB-PI5-4G", "field": "name", "value": "Raspberry Pi 5 (4 GB)"}]}
    assert check(fixed, "Raspberry Pi 5 4GB")["sku"] == "VB-PI5-4G"  # "4GB" now matches "(4 GB)"
    assert check(fixed, "raspberry pi 5 (4gb)")["sku"] == "VB-PI5-4G"
    assert "error" in check(v1, "SG90 servo")  # word-by-word match stays a developer switch


def test_gemini_busy_is_not_a_bot_error():
    chats = [{"turn_id": "a", "steps": [], "error": "Gemini busy (429) after retries: _ResourceExhaustedError: x"},
             {"turn_id": "b", "steps": [], "error": "ValueError: boom"}]
    r = rulebook.check(chats)
    assert r["rules"]["gemini_busy"]["chats"] == 1 and r["rules"]["error"]["chats"] == 1
    assert r["totals"]["errors"] == 1 and r["totals"]["gemini_busy"] == 1
    assert agent.is_busy("ClientError: 429 RESOURCE_EXHAUSTED") and not agent.is_busy("ValueError: boom")
    assert agent.gemini("gemini-3.1-flash-lite").retry_options.attempts == 5


def test_day_sets():
    import run_day
    assert len(run_day.DAY1) == 12 and len(run_day.DAY2) == 12 and len(run_day.UNSEEN) == 6
    assert not {m for c in run_day.DAY1 for m in c} & {m for c in run_day.DAY2 for m in c}  # day 2 is new customers
    assert run_day.customers_for("day2") == run_day.DAY2 and run_day.customers_for("anything") == run_day.DAY1
    assert len(run_day.customers_for("x", "full")) == 40


def test_switches_order_cleanup_and_stock_memory():
    cfg = setup_store.get()
    find_order = shop.make_tools(cfg)[0]
    assert "error" in find_order("VB-1012")
    assert "error" in asyncio.run(shop.make_tools(cfg)[1]("SG90 servo"))
    cfg["switches"] = {"order_number_cleanup": True, "stock_memory_minutes": 10, "stock_word_match": True}
    tools = shop.make_tools(cfg)
    assert asyncio.run(tools[1]("SG90 servo"))["sku"] == "VB-SG90"
    assert asyncio.run(tools[1]("18650 cell"))["stock"] == 0
    assert tools[0]("vb-1012")["order_id"] == "VB1012"
    first = asyncio.run(tools[1]("BME280"))
    again = asyncio.run(tools[1]("BME280"))
    assert "from_memory" not in first and again["from_memory"] is True


def test_tool_descriptions_come_from_setup():
    tools = shop.make_tools(setup_store.get())
    assert tools[2].__doc__.startswith("Search products, prices and stock")


def test_audit_tool_reads_code():
    tools = auditor.make_audit_tools([], {"totals": {}, "rules": {}})
    code = [t for t in tools if t.__name__ == "read_tool_code"][0]
    assert "async def check_stock" in code("check_stock")["code"]
    assert "stock_memory" not in code("check_stock")["code"]  # prepared change stays hidden
    assert "ask_warehouse" in code("check_stock")["code"]


def test_api_flow(monkeypatch):
    from fastapi.testclient import TestClient
    import app as appmod
    monkeypatch.setattr(appmod, "bot", agent.SupportBot(model=FakeShopLlm()))
    c = TestClient(appmod.app)
    r = c.post("/api/chat", json={"message": "Is the Pi in stock?"}).json()
    assert len(r["steps"]) == 2 and r["version"] == 1
    assert c.post("/api/feedback", json={"turn_id": r["turn_id"], "vote": "down"}).json()["ok"]
    rb = c.get("/api/rulebook").json()
    assert rb["day"] == "live" and rb["rules"]["unhappy"]["chats"] == 1
    rep = run_fake_audit()
    fx = rep["fixes"]
    assert c.post(f"/api/fixes/{rep['id']}/{fx[0]['id']}/approve", json={"note": "yes"}).json()["new_version"] == 2
    assert c.post(f"/api/fixes/{rep['id']}/{fx[1]['id']}/reject", json={}).json()["status"] == "rejected"
    assert c.post(f"/api/fixes/{rep['id']}/{fx[0]['id']}/approve", json={}).status_code == 409
    code = c.post(f"/api/fixes/{rep['id']}/{fx[2]['id']}/approve", json={}).json()
    assert code["status"] == "ticket" and c.get("/api/versions").json()["current"] == 2
    assert c.post(f"/api/fixes/{rep['id']}/{fx[2]['id']}/developer-applied").json()["status"] == "applied"
    assert c.get("/api/versions").json()["current"] == 3
    cmp = c.post("/api/compare", json={"question": "Is the Pi in stock?"}).json()
    assert cmp["before"]["version"] == 1 and cmp["after"]["version"] == 3
    assert cmp["before"]["steps"][1]["ok"] is False and cmp["after"]["steps"][1]["ok"] is True
    ba = c.get("/api/before-after").json()
    assert ba["by_version"][0]["version"] == 1  # compare chats are not counted
    assert sum(v["chats"] for v in ba["by_version"]) == 3


def test_reset_and_play_day(monkeypatch):
    from fastapi.testclient import TestClient
    import app as appmod
    monkeypatch.setattr(appmod, "bot", agent.SupportBot(model=FakeShopLlm()))
    monkeypatch.setenv("VB_ADMIN_KEY", "k")
    c = TestClient(appmod.app)
    assert c.post("/api/demo/play-day", json={"n": 3}).status_code == 403
    monkeypatch.setitem(appmod.PLAY, "running", True)  # a day is playing: no second run, no Fresh start
    assert c.post("/api/demo/play-day", json={"n": 3}, headers={"x-admin-key": "k"}).status_code == 409
    assert c.post("/api/demo/reset", headers={"x-admin-key": "k"}).status_code == 409
    appmod.PLAY["running"] = False
    with c:
        assert c.post("/api/demo/play-day", json={"n": 3}, headers={"x-admin-key": "k"}).json()["total"] == 3
        for _ in range(50):
            if not c.get("/api/demo/play-day").json()["running"]:
                break
            import time; time.sleep(0.05)
    assert len(logbook.chats("day1")) >= 3
    run_fake_audit()
    setup_store.apply(auditor.latest_report()["fixes"][0])
    r = c.post("/api/demo/reset", headers={"x-admin-key": "k"}).json()
    assert r["version"] == 1 and r["try"] == 2 and r["kept_try"] == 1
    assert logbook.chats() == [] and auditor.latest_report() is None and setup_store.current_version() == 1
    # history is kept: old rows (try 1), old reports and old bot versions
    import json
    raw = [json.loads(l) for l in (storage.home() / "logbook.jsonl").read_text(encoding="utf-8").splitlines()]
    assert any(x["event"] == "chat_turn" and x["try"] == 1 for x in raw)
    assert len(storage.names("history/try-1/reports")) == 1 and sorted(storage.names("history/try-1/setup")) == ["v1", "v2"]
    assert logbook.write("x")["try"] == 2
