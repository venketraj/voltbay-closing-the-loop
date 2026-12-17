import React, { useEffect, useRef, useState } from "react";
import { post, stepLabel, secs, usd } from "./api.js";

const QUICK = [
  ["📦 Track my order", "Where is my order VB-1012?"],
  ["🔌 Is it in stock?", "Is Raspberry Pi 5 4GB in stock?"],
  ["🔁 Return or warranty", "What is the warranty on ESP32?"],
  ["🏪 Store pickup", "Store pickup timing?"],
];
const WELCOME = {
  who: "bot",
  text: "Vanakkam! 👋 I'm VoltBay Helper. I can track your order, check stock and prices, and answer delivery, return and warranty questions. How can I help?",
};

function Steps({ turn }) {
  if (!turn) return <p className="muted">Ask something, then see here what the bot did to answer.</p>;
  return (
    <div>
      <ol className="steps">
        {turn.steps.length === 0 && <li className="muted">💬 Answered without using any tool</li>}
        {turn.steps.map((s, i) => (
          <li key={i} className={s.ok ? "" : "bad"}>
            <span>{stepLabel(s)}</span>
            <span className="meta">
              {s.ok ? "✅" : "❌ failed"} · {secs(s.ms)} {s.ms > 2000 && <b className="slow">🐢 slow</b>}
            </span>
            {!s.ok && <code>{s.result}</code>}
          </li>
        ))}
        <li className="final">💬 Replied to the customer</li>
      </ol>
      <div className="facts">
        <span>⏱️ {secs(turn.ms)} total</span>
        <span>🧰 {turn.steps.length} tool steps</span>
        <span>💸 {usd(turn.cost_usd)}</span>
        <span>🤖 v{turn.version}</span>
      </div>
      <p className="muted small">Every step above is also written to the logbook. Tonight the audit reads it.</p>
    </div>
  );
}

export default function Chat({ onAnswer }) {
  const [msgs, setMsgs] = useState([WELCOME]);
  const [chatId, setChatId] = useState(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [panel, setPanel] = useState(true);
  const [picked, setPicked] = useState(null);
  const end = useRef(null);

  // braces matter: newer browsers return a Promise from scrollIntoView, and React would call it as a cleanup
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs, busy]);

  async function send(q) {
    const message = (q ?? text).trim();
    if (!message || busy) return;
    setText("");
    setMsgs((m) => [...m, { who: "me", text: message }]);
    setBusy(true);
    try {
      const t = { ...(await post("/api/chat", { message, chat_id: chatId })), question: message };
      setChatId(t.chat_id);
      const reply = t.error ? "😕 Sorry, something went wrong on my side. Please try again." : t.answer || "…";
      setMsgs((m) => [...m, { who: "bot", text: reply, turn: t }]);
      setPicked(t);
      onAnswer?.();
    } catch (e) {
      setMsgs((m) => [...m, { who: "bot", text: `😕 ${e.message}` }]);
    } finally {
      setBusy(false);
    }
  }

  async function vote(i, v) {
    const t = msgs[i].turn;
    await post("/api/feedback", { turn_id: t.turn_id, vote: v }).catch(() => {});
    setMsgs((m) => m.map((x, j) => (j === i ? { ...x, vote: v } : x)));
  }

  function newChat() {
    setMsgs([WELCOME]);
    setChatId(null);
    setPicked(null);
  }

  return (
    <div className={`chatwrap ${panel ? "withpanel" : ""}`}>
      <section className="chat card">
        <div className="chathead">
          <div className="avatar">⚡</div>
          <div>
            <b>VoltBay Helper</b>
            <small className="online">● online</small>
          </div>
          <div className="grow" />
          <button className="ghost" onClick={newChat}>✨ New chat</button>
          <button className="ghost" onClick={() => setPanel(!panel)}>{panel ? "🙈 Hide" : "🔍 Behind the counter"}</button>
        </div>
        <div className="msgs">
          {msgs.map((m, i) => (
            <div key={i} className={`msg ${m.who}`}>
              <div className="bubble" onClick={() => m.turn && setPicked(m.turn)}>
                {m.text}
                {m.turn?.handed_to_human && <div className="tag">🙋 passed to shop staff</div>}
              </div>
              {m.turn && (
                <div className="votes">
                  <button className={m.vote === "up" ? "on" : ""} onClick={() => vote(i, "up")}>👍</button>
                  <button className={m.vote === "down" ? "on" : ""} onClick={() => vote(i, "down")}>👎</button>
                  <button className="link" onClick={() => setPicked(m.turn)}>🔍 steps</button>
                </div>
              )}
            </div>
          ))}
          {busy && (
            <div className="msg bot">
              <div className="bubble typing"><i /><i /><i /></div>
            </div>
          )}
          <div ref={end} />
        </div>
        <div className="quick">
          {QUICK.map(([label, q]) => (
            <button key={label} onClick={() => send(q)} disabled={busy}>{label}</button>
          ))}
        </div>
        <form className="composer" onSubmit={(e) => { e.preventDefault(); send(); }}>
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Type your message… (English or Tanglish)" autoFocus />
          <button disabled={busy || !text.trim()}>Send ➤</button>
        </form>
      </section>
      {panel && (
        <aside className="card panel">
          <h3>🔍 Behind the counter</h3>
          <p className="muted small">What the bot did for the selected answer</p>
          {picked && <p className="q">“{picked.question}”</p>}
          <Steps turn={picked} />
        </aside>
      )}
    </div>
  );
}
