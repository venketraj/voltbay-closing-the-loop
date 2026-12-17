"""VoltBay: shop chat (front counter) + back office (night audit and approvals).

Run:  uvicorn app:app --port 8080   then open http://localhost:8080
"""
import asyncio, contextlib, datetime, os, pathlib, time, uuid

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from voltbay import auditor, logbook, rulebook, setup_store, storage
from voltbay.agent import SupportBot

@contextlib.asynccontextmanager
async def lifespan(_app):
    setup_store.current_version()
    task = asyncio.create_task(nightly()) if os.environ.get("VB_AUDIT_AT", "23:00").lower() != "off" else None
    yield
    if task:
        task.cancel()


app = FastAPI(title="VoltBay", lifespan=lifespan)
bot = SupportBot()
AUDIT = {"running": False, "day": None, "error": None, "started": None}
WEB = pathlib.Path(__file__).resolve().parent / "web_dist"


class ChatIn(BaseModel):
    message: str
    chat_id: str | None = None


class VoteIn(BaseModel):
    turn_id: str
    vote: str  # "up" or "down"


class AuditIn(BaseModel):
    day: str | None = None


class NoteIn(BaseModel):
    note: str = ""


class CompareIn(BaseModel):
    question: str
    before: int = 1
    after: int | None = None


def days() -> list[dict]:
    seen: dict[str, dict] = {}
    for c in logbook.chats():
        if c.get("source") == "compare":
            continue
        d = seen.setdefault(c["day"], {"day": c["day"], "chats": 0, "versions": set()})
        d["chats"] += 1
        d["versions"].add(c["version"])
    return [{**d, "versions": sorted(d["versions"])} for d in seen.values()]


def default_day() -> str | None:
    ds = [d["day"] for d in days() if d["day"] != "live"]
    return ds[-1] if ds else ("live" if days() else None)


@app.get("/api/shop")
def shop_info():
    cfg = setup_store.get()
    return {"version": cfg["version"], "note": cfg["note"], "try": logbook.current_try(), "days": days(), "default_day": default_day(),
            "audit_time": os.environ.get("VB_AUDIT_AT", "23:00")}


@app.post("/api/chat")
async def chat(body: ChatIn):
    if not body.message.strip():
        raise HTTPException(400, "empty message")
    t = await bot.answer(body.message.strip()[:1000], chat_id=body.chat_id, day="live")
    return {k: t[k] for k in ("turn_id", "chat_id", "answer", "steps", "ms", "version", "handed_to_human", "error", "cost_usd")}


@app.post("/api/feedback")
def feedback(body: VoteIn):
    if body.vote not in ("up", "down"):
        raise HTTPException(400, "vote must be up or down")
    logbook.write("feedback", turn_id=body.turn_id, vote=body.vote)
    return {"ok": True}


@app.get("/api/chat/{turn_id}")
def chat_detail(turn_id: str):
    for c in logbook.chats():
        if c["turn_id"] == turn_id:
            return c
    raise HTTPException(404, "not found")


async def _audit(day: str):
    AUDIT.update(running=True, day=day, error=None, started=time.time())
    try:
        await auditor.run_audit(day)
    except Exception as e:
        AUDIT["error"] = f"{type(e).__name__}: {e}"[:300]
    finally:
        AUDIT["running"] = False


@app.post("/api/audit/run")
async def audit_run(body: AuditIn):
    if AUDIT["running"]:
        return {"started": False, **AUDIT}
    day = body.day or default_day()
    if not day:
        raise HTTPException(400, "no chats in the logbook yet")
    asyncio.create_task(_audit(day))
    return {"started": True, "day": day}


@app.get("/api/audit/status")
def audit_status():
    return {**AUDIT, "report": auditor.latest_report()}


@app.get("/api/rulebook")
def rulebook_now(day: str | None = None):
    day = day or default_day()
    chats = [c for c in logbook.chats(day) if c.get("source") != "compare"]
    return {"day": day, **rulebook.check(chats)}


def _find_fix(report_id: str, fix_id: str):
    try:
        r = auditor.get_report(report_id)
    except FileNotFoundError:
        raise HTTPException(404, "report not found")
    for f in r["fixes"]:
        if f["id"] == fix_id:
            return r, f
    raise HTTPException(404, "fix not found")


@app.post("/api/fixes/{report_id}/{fix_id}/approve")
def approve(report_id: str, fix_id: str, body: NoteIn):
    r, f = _find_fix(report_id, fix_id)
    if f["status"] != "waiting":
        raise HTTPException(409, f"already {f['status']}")
    if f["kind"] == "code":
        f["status"] = "ticket"  # the developer changes the code by hand
    else:
        f["new_version"] = setup_store.apply(f)
        f["status"] = "approved"
    f.update(note=body.note, decided=time.time())
    logbook.write("fix_decision", report_id=report_id, fix_id=fix_id, decision=f["status"], note=body.note)
    auditor.save_report(r)
    return f


@app.post("/api/fixes/{report_id}/{fix_id}/reject")
def reject(report_id: str, fix_id: str, body: NoteIn):
    r, f = _find_fix(report_id, fix_id)
    if f["status"] != "waiting":
        raise HTTPException(409, f"already {f['status']}")
    f.update(status="rejected", note=body.note, decided=time.time())
    logbook.write("fix_decision", report_id=report_id, fix_id=fix_id, decision="rejected", note=body.note)
    auditor.save_report(r)
    return f


@app.post("/api/fixes/{report_id}/{fix_id}/developer-applied")
def developer_applied(report_id: str, fix_id: str):
    r, f = _find_fix(report_id, fix_id)
    if f["kind"] != "code" or f["status"] != "ticket":
        raise HTTPException(409, "only an approved code ticket can be marked applied")
    try:
        f["new_version"] = setup_store.developer_applied(f)
    except ValueError as e:
        raise HTTPException(409, str(e))
    f["status"] = "applied"
    logbook.write("fix_decision", report_id=report_id, fix_id=fix_id, decision="applied")
    auditor.save_report(r)
    return f


@app.get("/api/versions")
def versions():
    return {"current": setup_store.current_version(), "versions": setup_store.versions()}


@app.post("/api/versions/{v}/use")
def use_version(v: int):
    try:
        setup_store.use(v)
    except FileNotFoundError:
        raise HTTPException(404, "no such version")
    return {"current": v}


@app.get("/api/before-after")
def before_after():
    chats = [c for c in logbook.chats() if c.get("source") != "compare"]
    by_v: dict[int, list] = {}
    for c in chats:
        by_v.setdefault(c["version"], []).append(c)
    return {"by_version": [{"version": v, **rulebook.stats(cs)} for v, cs in sorted(by_v.items())],
            "by_day": [{"day": d["day"], **rulebook.stats([c for c in chats if c["day"] == d["day"]])} for d in days()]}


@app.post("/api/compare")
async def compare(body: CompareIn):
    after = body.after or setup_store.current_version()
    a, b = await asyncio.gather(bot.answer(body.question, version=body.before, day="compare", source="compare"),
                                bot.answer(body.question, version=after, day="compare", source="compare"))
    pick = lambda t: {k: t[k] for k in ("version", "answer", "steps", "ms", "handed_to_human", "cost_usd")}
    return {"before": pick(a), "after": pick(b)}


class PlayIn(BaseModel):
    day: str = "day1"
    set: str = "auto"  # "auto" (the set named like the day), "day1", "day2", "unseen", "full", "unseen_full"
    n: int = 0
    concurrency: int = 1  # one customer at a time keeps Gemini from saying "busy"


PLAY = {"running": False, "done": 0, "total": 0, "day": None}


def _admin(key: str | None):
    want = os.environ.get("VB_ADMIN_KEY")
    if want and key != want:
        raise HTTPException(403, "admin key needed")


@app.post("/api/demo/play-day")
async def play_day(body: PlayIn, x_admin_key: str | None = Header(default=None)):
    """Play scripted customers through the real bot, on the server (used in the cloud)."""
    _admin(x_admin_key)
    import run_day
    if PLAY["running"]:
        raise HTTPException(409, "A day is already playing. Wait for it to finish.")
    cs = run_day.customers_for(body.day, body.set)[: body.n or None]
    PLAY.update(running=True, done=0, total=len(cs), day=body.day)

    async def go():
        sem = asyncio.Semaphore(body.concurrency)

        async def one(msgs):
            async with sem:
                chat = uuid.uuid4().hex[:8]
                for m in msgs:
                    await bot.answer(m, chat_id=chat, day=body.day, source="script")
                PLAY["done"] += 1
        try:
            await asyncio.gather(*(one(c) for c in cs))
        finally:
            PLAY["running"] = False
    asyncio.create_task(go())
    return PLAY


@app.get("/api/demo/play-day")
def play_status():
    return PLAY


@app.post("/api/demo/reset")
def demo_reset(x_admin_key: str | None = Header(default=None)):
    """Fresh start: a new try with an empty logbook view, no reports, bot setup back to v1.
    The finished try is kept as history: its reports and bot versions are copied to
    history/try-N/, and its logbook rows stay (in BigQuery) with their try number."""
    _admin(x_admin_key)
    if PLAY["running"] or AUDIT["running"]:
        raise HTTPException(409, "Wait: a day is playing or the audit is running.")
    old = logbook.current_try()
    for n in storage.names("reports"):
        storage.put(f"history/try-{old}/reports", n, storage.get("reports", n))
        storage.delete("reports", n)
    for v in setup_store.versions():
        storage.put(f"history/try-{old}/setup", f"v{v['version']}", setup_store.get(v["version"]))
    new = logbook.new_try()
    setup_store.reset()
    bot.forget_versions()
    return {"ok": True, "version": 1, "try": new, "kept_try": old}


async def nightly():
    """The alarm clock: run the audit once a day at VB_AUDIT_AT (laptop time)."""
    at = os.environ.get("VB_AUDIT_AT", "23:00")
    done_on = None
    while True:
        now = datetime.datetime.now()
        if now.strftime("%H:%M") == at and done_on != now.date() and not AUDIT["running"] and default_day():
            done_on = now.date()
            await _audit(default_day())
        await asyncio.sleep(20)


if WEB.exists():
    app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = WEB / path
        return FileResponse(f if path and f.is_file() else WEB / "index.html")
