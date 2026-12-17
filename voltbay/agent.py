"""The front-counter support agent: a real ADK agent on Gemini.

Every tool call is caught by ADK's before/after tool hooks and written to the
logbook, so the bot cannot skip the record.
"""
import contextvars, json, os, time, uuid

from google.adk.agents import LlmAgent
from google.adk.models import Gemini
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from voltbay import logbook, setup_store
from voltbay.shop import make_tools

MODEL = os.environ.get("VB_WORKER_MODEL", "gemini-3.1-flash-lite")
# USD per 1M tokens (input, output), Gemini API paid tier, checked 2026-12-16.
PRICES = {"gemini-3.1-flash-lite": (0.25, 1.50), "gemini-3.8-flash": (0.75, 3.75)}

# Gemini sometimes says "busy" (429) for a few seconds: wait and try again (2, 4, 8, 16 s) before giving up.
RETRY = types.HttpRetryOptions(attempts=5, initial_delay=2, exp_base=2, max_delay=16,
                               http_status_codes=[429, 500, 502, 503, 504])


def gemini(model):
    """A model name becomes a Gemini model that retries when busy; a fake model (tests) stays as it is."""
    return Gemini(model=model, retry_options=RETRY) if isinstance(model, str) else model


def is_busy(error: str | None) -> bool:
    return bool(error) and ("ResourceExhausted" in error or "429" in error or "RESOURCE_EXHAUSTED" in error)


_turn = contextvars.ContextVar("turn")
SESSIONS = InMemorySessionService()  # one shared memory, so a chat survives a version change


def cost_usd(model: str, tin: int, tout: int) -> float:
    pin, pout = PRICES.get(model, (0, 0))
    return round((tin * pin + tout * pout) / 1e6, 6)


def _short(x, n=300):
    s = json.dumps(x, ensure_ascii=False) if not isinstance(x, str) else x
    return s if len(s) <= n else s[:n] + "..."


def _key(tool, args):
    return f"{tool.name}:{json.dumps(args, sort_keys=True, default=str)}"


def before_tool(tool, args, tool_context):
    t = _turn.get(None)
    if t is not None:
        t["started"].setdefault(_key(tool, args), []).append(time.time())


def after_tool(tool, args, tool_context, tool_response):
    t = _turn.get(None)
    if t is None:
        return None
    starts = t["started"].get(_key(tool, args)) or [time.time()]
    t0 = starts.pop(0)
    resp = tool_response if isinstance(tool_response, dict) else {"result": tool_response}
    step = {"tool": tool.name, "args": args, "ok": "error" not in resp,
            "ms": round((time.time() - t0) * 1000), "result": _short(resp)}
    t["steps"].append(step)
    logbook.write("tool_call", turn_id=t["turn_id"], chat_id=t["chat_id"], day=t["day"],
                  version=t["version"], **step)
    return None


def after_model(callback_context, llm_response):
    t = _turn.get(None)
    um = getattr(llm_response, "usage_metadata", None)
    if t is not None and um:
        t["tin"] += um.prompt_token_count or 0
        t["tout"] += um.candidates_token_count or 0
    return None


def instruction(cfg: dict) -> str:
    return "\n".join([
        "You are VoltBay Helper, the support assistant of VoltBay, an electronics and maker-parts shop in Madurai.",
        "Rules:",
        *[f"- {r}" for r in cfg["bot_rules"]],
    ])


class SupportBot:
    def __init__(self, model=None):
        self.model = model or MODEL  # a model name, or a fake model in tests
        self._runners: dict[int, Runner] = {}

    def runner(self, version: int) -> Runner:
        if version not in self._runners:
            cfg = setup_store.get(version)
            agent = LlmAgent(name="voltbay_helper", model=gemini(self.model), instruction=instruction(cfg),
                             tools=make_tools(cfg), before_tool_callback=before_tool,
                             after_tool_callback=after_tool, after_model_callback=after_model)
            self._runners[version] = Runner(app_name="voltbay", agent=agent, session_service=SESSIONS)
        return self._runners[version]

    def forget_versions(self):
        self._runners.clear()

    async def answer(self, message: str, chat_id: str | None = None, day: str = "live",
                     version: int | None = None, source: str = "customer") -> dict:
        version = version or setup_store.current_version()
        chat_id = chat_id or uuid.uuid4().hex[:8]
        runner = self.runner(version)
        if not await SESSIONS.get_session(app_name="voltbay", user_id="cust", session_id=chat_id):
            await SESSIONS.create_session(app_name="voltbay", user_id="cust", session_id=chat_id)
        t = {"turn_id": uuid.uuid4().hex[:10], "chat_id": chat_id, "day": day, "version": version,
             "steps": [], "started": {}, "tin": 0, "tout": 0}
        _turn.set(t)
        t0, text, error = time.time(), "", None
        try:
            async for ev in runner.run_async(user_id="cust", session_id=chat_id, new_message=types.Content(
                    role="user", parts=[types.Part(text=message)])):
                if ev.content and ev.content.parts and ev.is_final_response():
                    text = "".join(p.text or "" for p in ev.content.parts if not getattr(p, "thought", False))
        except Exception as e:  # recorded, never hidden: errors are something the audit looks at
            error = f"{type(e).__name__}: {e}"[:300]
            if is_busy(error) or is_busy(str(e.__cause__ or "")):
                error = "Gemini busy (429) after retries: " + error
        model = self.model if isinstance(self.model, str) else "fake"
        return logbook.write(
            "chat_turn", turn_id=t["turn_id"], chat_id=chat_id, day=day, version=version, source=source,
            question=message, answer=text, error=error, gemini_busy=is_busy(error), ms=round((time.time() - t0) * 1000),
            steps=t["steps"], handed_to_human=any(s["tool"] == "hand_to_human" for s in t["steps"]),
            tokens_in=t["tin"], tokens_out=t["tout"], cost_usd=cost_usd(model, t["tin"], t["tout"]), model=model)
