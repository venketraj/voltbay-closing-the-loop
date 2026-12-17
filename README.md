# VoltBay: closing the loop

**An AI support bot that gets a little better every night, with a human in charge.**

VoltBay is a made-up electronics and maker-parts shop in Madurai. Its website has a support bot that
tracks orders, checks stock and prices, and answers delivery, return and warranty questions. Like
every real bot, it makes mistakes. This project shows one simple way to find those mistakes and fix
them safely, in a loop:

> **Log → Audit → Approve → Prove**

It is the demo from the DevFest Madurai talk *"Closing the Loop"*. Built with
[Google ADK](https://google.github.io/adk-docs/) and Gemini. **All shop data is fictional.**

---

## The loop, in plain words

| Step | What happens | Who does it |
| --- | --- | --- |
| **1. Log** | Every chat and every tool call the bot makes (look up an order, check stock, search products...) is written to a **logbook**. | The app, automatically |
| **2. Audit** | At "night", a **rule book** (plain Python, no AI) counts problems: failed look-ups, quiet failures, extra steps, slow steps, hand-offs to staff, costly chats, thumbs down, errors. Then an **audit agent** (Gemini, read-only) reads those chats and suggests fixes. A **third umpire** (a separate Gemini call that sees only the fix and the shop policy) marks each fix PASS or FLAG. | Code, then AI |
| **3. Approve** | Next morning a **human** approves or rejects each fix. Approved data fixes and bot-rule fixes become a **new bot version** (v2, v3...). Code fixes become a **ticket for a developer**: the app never changes its own code. | A person |
| **4. Prove** | Play the same customers again on the new version and compare day 1 with day 2, or ask v1 and the new version the same question side by side. | The app, you check |

Why this shape: counting is cheap and exact, so plain code does it. Explaining *why* needs
language, so the AI does that. Changing the bot is risky, so a person decides.

### Planted mistakes in v1 (so the demo has something to find)

- A typo in the catalog ("Rasberry Pi 5"), and a strict product-name match.
- Order numbers typed with a dash (`VB-1012`) are not found.
- A bot rule that sends every return or warranty question to staff.
- A misleading search-tool description, and a slow warehouse.

---

## Run it on your laptop

You need **Python 3.11+** and a **Gemini API key** (from
[Google AI Studio](https://aistudio.google.com/apikey)). No Google Cloud account and no Node.js needed.

```bash
git clone https://github.com/venketraj/voltbay-closing-the-loop.git
cd voltbay-closing-the-loop

python -m venv .venv
# Windows:      .venv\Scripts\activate
# macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env          # Windows: copy .env.example .env
# open .env and put your key after GEMINI_API_KEY=

uvicorn app:app --port 8080
```

Open <http://localhost:8080>. Never commit your `.env` file (it is in `.gitignore`).

### Try the loop

1. **Shop chat**: ask *"Is Raspberry Pi 5 4GB in stock?"*. Open **Behind the counter** to see
   every step the bot took, including the stock check that failed.
2. **Play a day**: in **Back office → Demo tools**, choose `day1` and press **Play a day**. Forty
   scripted customers chat with the real bot (real Gemini calls, about 1 US cent). Or from a
   terminal: `python run_day.py --day day1`.
3. **Run tonight's audit** in the Back office. Read the rule book counts and the audit agent's
   suggestions.
4. **Approve** the fixes you agree with and watch the bot version go up. For a code fix, the ticket
   shows the change a developer would make; **Developer: mark as applied** turns on that
   already-written change for the demo.
5. **Prove**: play `day2` and look at **Before and after, by day**, or use **Same question, before
   and after** to ask v1 and the new version side by side.

Start again any time: `python run_day.py --reset` (it asks first). Old tries are kept in
`state/history/`.

### Settings (environment variables, all optional)

| Variable | Default | Meaning |
| --- | --- | --- |
| `VB_WORKER_MODEL` | `gemini-3.1-flash-lite` | Model for the shop bot |
| `VB_AUDIT_MODEL` | `gemini-3.1-flash-lite` | Model for the audit agent and umpire |
| `VB_AUDIT_AT` | `23:00` | Automatic night audit time, `off` to disable |
| `VB_HOME` | `state` | Folder for the logbook, bot versions and reports |
| `VB_ADMIN_KEY` | not set | If set, "Play a day" and "Reset" need this key |

### Tests

```bash
python -m pytest -q tests
```

Offline, with fake models: no key and no internet needed.

---

## Project structure

```
app.py              FastAPI server: chat, audit, approvals, versions, demo endpoints
run_day.py          Plays scripted customers through the real bot (day1, day2...)
voltbay/
  agent.py          The shop bot: an ADK agent on Gemini, retries when Gemini is busy
  shop.py           The bot's tools: orders, stock, product search, policy, hand-off to staff
  logbook.py        Writes every chat and tool call (ADK before/after tool hooks)
  rulebook.py       Plain-code checks that count problems in the logbook
  auditor.py        The audit agent (read-only tools) and the third umpire
  setup_store.py    Bot versions: rules and data per version, approve/reject, history
  storage.py        Local files, or Firestore + Cloud Storage in the cloud
data/               Fictional catalog, orders and shop policy
web/                React (Vite) source of the shop and back office
web_dist/           The same app, already built (served by app.py)
tests/              Offline tests with fake models
Dockerfile, deploy.ps1, dashboard.sql   Optional Google Cloud deploy
```

To change the web app: install Node.js 20+, then `cd web`, `npm install`, `npm run dev`
(it talks to the Python server on port 8080). `npm run build` writes `web_dist/`.

---

## Optional: run it on Google Cloud

The laptop version keeps everything in the `state/` folder. The cloud version swaps each part for a
managed service:

| Laptop | Google Cloud |
| --- | --- |
| App on localhost | Cloud Run |
| `state/logbook.jsonl` | BigQuery table `voltbay.logbook` (and Cloud Logging) |
| `state/setup` (bot versions) | Firestore collection `voltbay_setup` |
| `state/reports` (audit reports) | A Cloud Storage bucket |
| Gemini API key | Gemini on Vertex AI |
| Night timer | Press "Run tonight's audit" (production would use Cloud Scheduler) |

To deploy (PowerShell): set `$PROJECT` in `deploy.ps1` to your own project id, run
`gcloud auth login`, then `.\deploy.ps1`. It creates a random admin key in `admin-key.txt`
(git-ignored) for the demo buttons. The service is public, so anyone with its URL can chat and spend
a little credit; `--max-instances 1` limits that. Delete it when you are done:
`gcloud run services delete voltbay --region asia-south1`.

For a Looker Studio dashboard, replace `YOUR_PROJECT_ID` in `dashboard.sql`, create the BigQuery
views once with `bq query --use_legacy_sql=false < dashboard.sql`, then connect
`voltbay.daily_summary` in Looker Studio.

---

## License

MIT, see [LICENSE](LICENSE). The shop, products, customers and orders are all fictional.
