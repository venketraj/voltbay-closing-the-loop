import React, { useEffect, useRef, useState } from "react";
import { get, post, stepLabel, secs, usd } from "./api.js";

const KIND = {
  data: ["📋", "Data fix", "Correct the shop data"],
  bot_rule: ["📝", "Bot rule fix", "Change the bot's instructions"],
  tool_description: ["🧰", "Tool description fix", "Make a tool's description clearer"],
  code: ["🛠️", "Code fix", "Developer changes the code by hand"],
};
const ORDER = ["failed_lookup", "quiet_failure", "extra_steps", "slow_step", "handed_to_human", "costly_chat", "unhappy", "error"];

function RuleCards({ rb }) {
  if (!rb) return null;
  const t = rb.totals || {};
  return (
    <>
      <div className="totals">
        <span>💬 <b>{t.chats || 0}</b> chats</span>
        <span>🧰 <b>{t.steps_per_chat ?? "–"}</b> steps per chat</span>
        <span>🙋 <b>{t.handed_to_human_pct ?? "–"}%</b> handed to staff</span>
        <span>⏱️ <b>{t.avg_reply_s ?? "–"} s</b> average reply</span>
        <span>💸 <b>{usd(t.cost_per_chat_usd)}</b> per chat</span>
      </div>
      <div className="rules">
        {[...ORDER, ...(rb.rules.gemini_busy?.chats ? ["gemini_busy"] : [])].map((k) => {
          const r = rb.rules[k];
          if (!r) return null;
          return (
            <div key={k} className={`rule ${r.chats ? "hit" : ""}`} title={r.meaning}>
              <div className="ri">{r.icon}</div>
              <div className="rn">{r.name}</div>
              <div className="rc">{r.chats}</div>
              <div className="rm">{r.meaning}</div>
              {(r.time_lost_s > 0 || r.cost_lost_usd > 0) && (
                <div className="rl">
                  {r.time_lost_s > 0 && <>⏱️ {r.time_lost_s} s lost </>}
                  {r.cost_lost_usd > 0 && <>💸 {usd(r.cost_lost_usd)}</>}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </>
  );
}

function Evidence({ ids }) {
  const [rows, setRows] = useState(null);
  useEffect(() => {
    Promise.all((ids || []).slice(0, 3).map((i) => get(`/api/chat/${i}`).catch(() => null))).then((r) => setRows(r.filter(Boolean)));
  }, [ids]);
  if (!rows) return <p className="muted small">Loading chats…</p>;
  if (!rows.length) return <p className="muted small">No chats linked.</p>;
  return rows.map((c) => (
    <div key={c.turn_id} className="evidence">
      <p>🧑 <b>{c.question}</b></p>
      <ol className="steps mini">
        {c.steps.map((s, i) => (
          <li key={i} className={s.ok ? "" : "bad"}>{stepLabel(s)} · {s.ok ? "✅" : "❌"} {secs(s.ms)}</li>
        ))}
      </ol>
      <p>⚡ {c.answer}</p>
    </div>
  ));
}

// A ready-to-paste bug report for one fix: what, evidence, change, and how to tell tomorrow that it worked.
function ticketText(fix, rule) {
  const change = {
    data: `Product ${fix.sku}: set ${fix.field} to "${fix.value}"`,
    bot_rule: `${fix.replaces ? `Remove rule: ${fix.replaces}\n` : ""}Add rule: ${fix.text}`,
    tool_description: `Tool ${fix.tool}: new description "${fix.text}"`,
    code: `In ${fix.tool}:\n${fix.change}`,
  }[fix.kind];
  return [
    `[VoltBay] ${fix.title}`,
    `Kind: ${KIND[fix.kind][1]}`,
    "",
    `What happened: ${fix.what_happened || "-"}`,
    `Likely cause: ${fix.likely_cause || "-"}`,
    `Evidence: ${(fix.turn_ids || []).length} chats (turn ids: ${(fix.turn_ids || []).join(", ") || "-"})`,
    "",
    "Proposed change:",
    change,
    "",
    `Third umpire: ${fix.umpire?.verdict || "-"}. ${fix.umpire?.reason || ""}`,
    `Acceptance check: after the change, tomorrow's rule book "${rule?.name || fix.rule || "flag"}" count goes down` +
      (rule ? ` (today: ${rule.chats}).` : "."),
  ].join("\n");
}

function FixCard({ fix, reportId, onDone, rules }) {
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [err, setErr] = useState("");
  const [copied, setCopied] = useState(false);
  const copy = () => navigator.clipboard.writeText(ticketText(fix, rules?.[fix.rule]))
    .then(() => { setCopied(true); setTimeout(() => setCopied(false), 2000); })
    .catch(() => setErr("Could not copy. Select the card text instead."));
  const [k1, k2, k3] = KIND[fix.kind];
  const act = (what) =>
    post(`/api/fixes/${reportId}/${fix.id}/${what}`, what === "developer-applied" ? {} : { note })
      .then(onDone)
      .catch((e) => setErr(e.message));
  const u = fix.umpire || {};
  return (
    <div className={`fix card status-${fix.status}`}>
      <div className="fixhead">
        <span className={`kind k-${fix.kind}`} title={k3}>{k1} {k2}</span>
        <span className={`ump ${u.verdict === "PASS" ? "pass" : "flag"}`} title="Third umpire: a fresh check against shop policy">
          📺 {u.verdict === "PASS" ? "✅ PASS" : "⚠️ FLAG"}
        </span>
        <span className="grow" />
        <span className="status">{{ waiting: "⏳ Waiting for you", approved: `✅ Approved → v${fix.new_version}`, rejected: "❌ Rejected", ticket: "🛠️ Ticket for developer", applied: `✅ Developer applied → v${fix.new_version}` }[fix.status]}</span>
      </div>
      <h4>{fix.title}</h4>
      {fix.what_happened && <p><b>What happened:</b> {fix.what_happened}</p>}
      {fix.likely_cause && <p><b>Likely cause:</b> {fix.likely_cause}</p>}
      <div className="change">
        {fix.kind === "data" && <p>📋 Product <code>{fix.sku}</code>: set <b>{fix.field}</b> to “{fix.value}”</p>}
        {fix.kind === "bot_rule" && (
          <>
            {fix.replaces && <p className="old">➖ {fix.replaces}</p>}
            <p className="new">➕ {fix.text}</p>
          </>
        )}
        {fix.kind === "tool_description" && <p>🧰 <code>{fix.tool}</code>: “{fix.text}”</p>}
        {fix.kind === "code" && (
          <>
            <p>🛠️ In <code>{fix.tool}</code>:</p>
            <pre>{fix.change}</pre>
            <p className="muted small">The app never changes code. The developer makes this change by hand.
              {fix.prepared_change && <> Prepared for the demo: “{fix.prepared_change}”.</>}</p>
          </>
        )}
      </div>
      <p className="umpire"><b>📺 Third umpire:</b> {u.reason}</p>
      <div className="fixactions">
        <button className="ghost" onClick={() => setOpen(!open)}>{open ? "Hide" : "🔎 See the chats"} ({(fix.turn_ids || []).length})</button>
        <button className="ghost" onClick={copy}>{copied ? "✅ Copied" : "📋 Copy as ticket"}</button>
        <span className="grow" />
        {fix.status === "waiting" && (
          <>
            <input placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
            <button className="no" onClick={() => act("reject")}>❌ Reject</button>
            <button className="yes" onClick={() => act("approve")}>✅ Approve</button>
          </>
        )}
        {fix.status === "ticket" && fix.prepared_change && (
          <button className="yes" onClick={() => act("developer-applied")}>👩‍💻 Developer: mark as applied</button>
        )}
      </div>
      {err && <p className="err">{err}</p>}
      {open && <Evidence ids={fix.turn_ids} />}
    </div>
  );
}

function BeforeAfter({ tick }) {
  const [ba, setBa] = useState(null);
  useEffect(() => { get("/api/before-after").then(setBa).catch(() => {}); }, [tick]);
  if (!ba || !ba.by_day.length) return <p className="muted">No chats yet.</p>;
  const rows = [
    ["💬 Chats", "chats"], ["🧰 Steps per chat", "steps_per_chat"], ["🔍 Failed look-ups", "failed_lookups"], ["🔁 Extra steps", "extra_steps"],
    ["🤫 Quiet failures", "quiet_failures"], ["🐢 Slow steps", "slow_steps"], ["🙋 Handed to staff %", "handed_to_human_pct"],
    ["⏱️ Average reply (s)", "avg_reply_s"], ["🔌 Typical stock check (s)", "stock_check_typical_s"],
    ["💸 Cost per chat ($)", "cost_per_chat_usd"], ["👎 Thumbs down", "thumbs_down"], ["💥 Errors", "errors"],
    ...(ba.by_day.some((c) => c.gemini_busy) ? [["⏳ Gemini busy (429)", "gemini_busy"]] : []),
  ];
  const cols = ba.by_day;
  return (
    <div className="tablewrap">
      <table>
        <thead><tr><th>Day</th>{cols.map((c) => <th key={c.day}>{c.day}</th>)}</tr></thead>
        <tbody>{rows.map(([l, k]) => <tr key={k}><td>{l}</td>{cols.map((c) => <td key={c.day}>{c[k] ?? "–"}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

function Compare({ current }) {
  const [q, setQ] = useState("Is Raspberry Pi 5 4GB in stock?");
  const [res, setRes] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const run = () => {
    setBusy(true); setErr("");
    post("/api/compare", { question: q, before: 1 }).then(setRes).catch((e) => setErr(e.message)).finally(() => setBusy(false));
  };
  const Side = ({ t, label }) => (
    <div className="side">
      <h4>{label} · v{t.version}</h4>
      <ol className="steps mini">
        {t.steps.map((s, i) => <li key={i} className={s.ok ? "" : "bad"}>{stepLabel(s)} · {s.ok ? "✅" : "❌"} {secs(s.ms)}</li>)}
      </ol>
      <p className="ans">⚡ {t.answer}</p>
      <p className="facts"><span>🧰 {t.steps.length} steps</span><span>⏱️ {secs(t.ms)}</span><span>💸 {usd(t.cost_usd)}</span></p>
    </div>
  );
  return (
    <div>
      <form className="row" onSubmit={(e) => { e.preventDefault(); run(); }}>
        <input value={q} onChange={(e) => setQ(e.target.value)} />
        <button className="yes" disabled={busy || current === 1}>{busy ? "Asking both…" : `Ask v1 and v${current}`}</button>
      </form>
      {current === 1 && <p className="muted small">Approve a fix first, then compare v1 with the new version.</p>}
      {err && <p className="err">{err}</p>}
      {res && <div className="sides"><Side t={res.before} label="⬅️ Before" /><Side t={res.after} label="➡️ After" /></div>}
    </div>
  );
}

function DemoTools({ onChange }) {
  const [open, setOpen] = useState(false);
  const [key, setKey] = useState(localStorage.getItem("vb-admin") || "");
  const [editKey, setEditKey] = useState(!localStorage.getItem("vb-admin"));
  const [day, setDay] = useState("day1");
  const [set, setSet] = useState("auto");
  const [play, setPlay] = useState(null);
  const [msg, setMsg] = useState("");
  const t = useRef(null);
  const saveKey = (k) => { setKey(k); localStorage.setItem("vb-admin", k); };
  const poll = (quiet) => get("/api/demo/play-day").then((p) => {
    setPlay(p);
    if (p.running) t.current = setTimeout(poll, 1500); else if (!quiet) onChange?.();
  });
  useEffect(() => { poll(true); return () => clearTimeout(t.current); }, []);
  const start = () => { setMsg(""); post("/api/demo/play-day", { day, set }).then(() => poll()).catch((e) => setMsg(e.message)); };
  const reset = () => { setMsg(""); post("/api/demo/reset").then(() => { setMsg("Fresh start: empty logbook, bot setup v1."); onChange?.(); }).catch((e) => setMsg(e.message)); };
  return (
    <section className="card">
      <div className="row"><h3>🧪 Demo tools</h3><span className="grow" /><button className="ghost" onClick={() => setOpen(!open)}>{open ? "Hide" : "Show"}</button></div>
      {open && (
        <>
          <p className="muted small">For rehearsal only. Plays scripted customers through the real bot, one at a time (real Gemini calls, well under 1 US cent a day).</p>
          <div className="row">
            {editKey
              ? <input type="password" placeholder="Admin key" value={key} onChange={(e) => saveKey(e.target.value)}
                  onBlur={() => key && setEditKey(false)} style={{ maxWidth: 200 }} />
              : <button className="ghost" onClick={() => setEditKey(true)} title="Saved in this browser">🔑 Key saved</button>}
            <input value={day} onChange={(e) => setDay(e.target.value)} style={{ maxWidth: 120 }} />
            <select value={set} onChange={(e) => setSet(e.target.value)}>
              <option value="auto">12 customers for this day</option>
              <option value="day1">Day 1 customers (12)</option>
              <option value="day2">Day 2 customers (12, new)</option>
              <option value="unseen">Unseen questions (6)</option>
              <option value="full">Big day (40)</option>
            </select>
            <button className="yes" onClick={start} disabled={play?.running}>{play?.running ? `▶ ${play.done}/${play.total} customers…` : "▶ Play a day"}</button>
            <button className="no" onClick={reset} disabled={play?.running} title={play?.running ? "Wait until the day has finished" : ""}>🧹 Fresh start</button>
          </div>
          {msg && <p className="muted">{msg}</p>}
        </>
      )}
    </section>
  );
}

export default function BackOffice({ shop, onChange }) {
  const [day, setDay] = useState("");
  const [rb, setRb] = useState(null);
  const [status, setStatus] = useState(null);
  const [vers, setVers] = useState(null);
  const [tick, setTick] = useState(0);
  const [err, setErr] = useState("");
  const timer = useRef(null);

  useEffect(() => { if (shop && !day) setDay(shop.default_day || ""); }, [shop]);
  useEffect(() => { if (day) get(`/api/rulebook?day=${encodeURIComponent(day)}`).then(setRb).catch(() => {}); }, [day, tick]);
  useEffect(() => { get("/api/versions").then(setVers); }, [tick]);

  const poll = () =>
    get("/api/audit/status").then((s) => {
      setStatus(s);
      clearTimeout(timer.current);
      if (s.running) timer.current = setTimeout(poll, 1500);
      return s;
    });
  useEffect(() => { poll(); return () => clearTimeout(timer.current); }, []);

  const runAudit = () => {
    setErr("");
    post("/api/audit/run", { day }).then(() => setTimeout(poll, 300)).catch((e) => setErr(e.message));
  };
  const refresh = () => { setTick((t) => t + 1); poll(); onChange?.(); };
  const useVersion = (v) => post(`/api/versions/${v}/use`).then(refresh);

  const report = status?.report;
  const running = status?.running;
  const waited = running && status.started ? Math.round(Date.now() / 1000 - status.started) : 0;

  return (
    <div className="office">
      <section className="card">
        <div className="row">
          <h2>🌙 Night audit</h2>
          <span className="grow" />
          <label>Day&nbsp;
            <select value={day} onChange={(e) => setDay(e.target.value)}>
              {(shop?.days || []).map((d) => <option key={d.day} value={d.day}>{d.day} · {d.chats} chats · v{d.versions.join(",")}</option>)}
            </select>
          </label>
          <button className="yes big" onClick={runAudit} disabled={running || !day}>{running ? "⏳ Auditing…" : "▶ Run tonight's audit"}</button>
        </div>
        <p className="muted small">{shop?.audit_time === "off" ? "Night timer is off." : `Runs by itself every night at ${shop?.audit_time || "23:00"}.`} Step 1: the rule book (plain code) counts problems. Step 2: the audit agent (AI) explains them and suggests fixes. Nothing changes until you approve.</p>
        {err && <p className="err">{err}</p>}
        <h3>📏 Step 1 · Rule book results</h3>
        <RuleCards rb={rb} />
      </section>

      <section className="card">
        <h3>🧑‍💼 Step 2 · Audit agent’s suggestions</h3>
        {running && <p className="working">🔍 The audit agent is reading the logbook, the shop data and the bot’s setup… {waited}s</p>}
        {status?.error && <p className="err">Audit failed: {status.error}</p>}
        {!running && !report && <p className="muted">No audit yet. Press “Run tonight’s audit”.</p>}
        {report && !running && (
          <>
            <p className="muted small">Report for <b>{report.day}</b> · bot setup v{report.version} · {report.fixes.length} suggestions
              {report.auditor_cost_usd != null && <> · audit cost {usd(report.auditor_cost_usd)}</>}</p>
            {report.auditor_notes && <p className="muted">{report.auditor_notes}</p>}
            {report.fixes.map((f) => <FixCard key={f.id} fix={f} reportId={report.id} onDone={refresh} rules={report.rulebook?.rules} />)}
          </>
        )}
      </section>

      <div className="twocol">
        <section className="card">
          <h3>🤖 Bot setup versions</h3>
          <ul className="versions">
            {(vers?.versions || []).slice().reverse().map((v) => (
              <li key={v.version} className={v.version === vers.current ? "cur" : ""}>
                <b>v{v.version}</b> <span>{v.note}</span>
                {v.version === vers.current ? <span className="pill">in use</span> : <button className="ghost" onClick={() => useVersion(v.version)}>↩ Use</button>}
              </li>
            ))}
          </ul>
        </section>
        <section className="card">
          <h3>⚖️ Same question, before and after</h3>
          <Compare current={vers?.current || 1} />
        </section>
      </div>

      <section className="card">
        <h3>📊 Before and after, by day</h3>
        <BeforeAfter tick={tick} />
      </section>

      <DemoTools onChange={refresh} />
    </div>
  );
}
