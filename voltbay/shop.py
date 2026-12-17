"""The shop's data and the support bot's tools (things it can do, like a shop
assistant opening the order register). The model decides which to call."""
import asyncio, json, os, pathlib, random, re, time, uuid

DATA = pathlib.Path(__file__).resolve().parent.parent / "data"
BASE_CATALOG = json.loads((DATA / "catalog.json").read_text(encoding="utf-8"))
ORDERS = {o["order_id"]: o for o in json.loads((DATA / "orders.json").read_text(encoding="utf-8"))}
POLICY = (DATA / "policy.md").read_text(encoding="utf-8")
SLOW = float(os.environ.get("VB_SLOW_FACTOR", "1"))  # 0 in tests

_stock_memory: dict[str, tuple[float, dict]] = {}


def catalog(cfg: dict) -> list[dict]:
    """The catalog with this version's approved data corrections applied."""
    items = [dict(p) for p in BASE_CATALOG]
    for fx in cfg.get("data_fixes", []):
        for p in items:
            if p["sku"] == fx["sku"] and fx["field"] in ("name", "notes", "category"):
                p[fx["field"]] = fx["value"]
    return items


def policy_section(topic: str) -> str:
    parts = re.split(r"\n(?=## )", POLICY)
    words = [w for w in re.findall(r"[a-z]+", topic.lower()) if len(w) > 3]
    hits = [s for s in parts[1:] if any(w[:5] in s.lower() for w in words)]
    return "\n\n".join(hits) if hits else POLICY


async def ask_warehouse(item: dict) -> dict:
    """Ask the warehouse system for live stock. Warehouse B runs an old system that answers
    slowly (2.5 to 5 s); warehouse A is quick. (Demo: the delay is simulated.)"""
    slow = random.uniform(2.5, 5.0) if item["warehouse"] == "B" else random.uniform(0.1, 0.3)
    await asyncio.sleep(SLOW * slow)
    return {k: item[k] for k in ("sku", "name", "price_inr", "stock")}


def _plain(s: str) -> str:
    """Letters and digits only, so "4GB" matches "(4 GB)". A misspelled name still does not match."""
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _words_match(q: str, items: list[dict]):
    """Developer's prepared change: every word the customer typed appears in the product name."""
    ws = [w for w in re.findall(r"[a-z0-9]+", q) if w not in ("the", "and", "gb")]
    hits = [p for p in items if ws and all(w in p["name"].lower().replace(" ", "") or w in p["name"].lower() for w in ws)]
    return hits[0] if len(hits) == 1 else None


def make_tools(cfg: dict):
    items = catalog(cfg)
    sw = cfg.get("switches", {})
    desc = cfg["tool_descriptions"]

    def find_order(order_number: str) -> dict:
        oid = order_number.strip().upper()
        if sw.get("order_number_cleanup"):
            oid = re.sub(r"[^A-Z0-9]", "", oid)
        o = ORDERS.get(oid)
        return dict(o) if o else {"error": f"order {order_number} not found"}

    async def check_stock(product: str) -> dict:
        q = product.lower().strip()
        nq = _plain(q)
        item = next((p for p in items if (nq and nq in _plain(p["name"])) or q == p["sku"].lower()), None)
        if not item and sw.get("stock_word_match"):
            item = _words_match(q, items)
        if not item:
            return {"error": f"product '{product}' not found"}
        mins = sw.get("stock_memory_minutes", 0)
        hit = _stock_memory.get(item["sku"])
        if mins and hit and time.time() - hit[0] < mins * 60:
            return {**hit[1], "from_memory": True}
        res = await ask_warehouse(item)
        if mins:
            _stock_memory[item["sku"]] = (time.time(), res)
        return res

    def search_products(words: str) -> dict:
        ws = [w for w in re.findall(r"[a-z0-9]+", words.lower()) if len(w) > 2]
        hits = [p for p in items if any(w in json.dumps(p).lower() for w in ws)][:5]
        if not hits:
            return {"error": "no matching products"}
        return {"products": [{k: p[k] for k in ("sku", "name", "price_inr", "notes")} for p in hits]}

    def read_policy(topic: str) -> dict:
        return {"policy": policy_section(topic)}

    def hand_to_human(reason: str) -> dict:
        return {"ticket": "T" + uuid.uuid4().hex[:6], "message": "Shop staff will reply between 10 am and 6 pm."}

    tools = [find_order, check_stock, search_products, read_policy, hand_to_human]
    for t in tools:
        t.__doc__ = desc[t.__name__]
    return tools
