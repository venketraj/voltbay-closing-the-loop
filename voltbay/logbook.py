"""The logbook: one record per event (tool call, chat turn, thumbs up/down, decisions).

Every record is printed as one JSON line, so on Cloud Run it also shows up in Cloud Logging.
Laptop: kept in state/logbook.jsonl. Google Cloud (VB_STORE=gcp): streamed into a BigQuery
table at once, so the night audit can query it seconds later.
"""
import json, os, sys, threading, time

from voltbay.storage import GCP, home

_lock = threading.Lock()
_bq = None
TABLE = os.environ.get("VB_BQ_TABLE", "voltbay.logbook")  # dataset.table


def _bigquery():
    global _bq
    if _bq is None:
        from google.cloud import bigquery
        _bq = bigquery.Client(project=os.environ.get("GOOGLE_CLOUD_PROJECT"))
    return _bq


_try = None


def current_try() -> int:
    """Which practice run ("try") we are on. Every Fresh start begins a new try."""
    global _try
    if _try is None:
        from voltbay import storage
        _try = int((storage.get("setup", "meta") or {}).get("try", 1))
    return _try


def write(event: str, **fields) -> dict:
    rec = {"event": event, "ts": round(time.time(), 3), "try": current_try(), **fields}
    line = json.dumps(rec, ensure_ascii=False)
    # Cloud Logging reads "severity" and "message" from a JSON line on stdout.
    print(json.dumps({"severity": "ERROR" if rec.get("error") else "INFO",
                      "message": f"voltbay {event}", **rec}, ensure_ascii=False), file=sys.stdout, flush=True)
    if GCP:
        errs = _bigquery().insert_rows_json(TABLE, [{"event": event, "ts": rec["ts"], "day": rec.get("day"),
                                                     "turn_id": rec.get("turn_id"), "payload": line}])
        if errs:
            print(json.dumps({"severity": "ERROR", "message": f"logbook insert failed: {errs}"}), flush=True)
    else:
        with _lock, (home() / "logbook.jsonl").open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    return rec


def read(event: str | None = None) -> list[dict]:
    if GCP:
        sql = f"SELECT payload FROM `{_bigquery().project}.{TABLE}` ORDER BY ts"
        rows = [json.loads(r["payload"]) for r in _bigquery().query(sql).result()]
    else:
        p = home() / "logbook.jsonl"
        if not p.exists():
            return []
        rows = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    resets = [r["ts"] for r in rows if r["event"] == "reset"]
    if resets:  # a fresh start: ignore everything before the last reset
        rows = [r for r in rows if r["ts"] > resets[-1]]
    return [r for r in rows if event is None or r["event"] == event]


def chats(day: str | None = None) -> list[dict]:
    """Chat turns, with the customer's thumbs up/down joined in."""
    rows = read()
    votes = {r["turn_id"]: r["vote"] for r in rows if r["event"] == "feedback"}
    return [{**r, "vote": votes.get(r["turn_id"])} for r in rows
            if r["event"] == "chat_turn" and (day is None or r.get("day") == day)]


def new_try() -> int:
    """Start a fresh try. Nothing is deleted: older rows stay as history (each row carries
    its try number); the app only shows rows after the latest "reset" record."""
    global _try
    from voltbay import storage
    _try = current_try() + 1
    storage.put("setup", "meta", {"try": _try})
    time.sleep(0.01)
    write("reset")
    return _try
