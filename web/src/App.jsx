import React, { useEffect, useState } from "react";
import Chat from "./Chat.jsx";
import BackOffice from "./BackOffice.jsx";
import { get } from "./api.js";

export default function App() {
  const [tab, setTab] = useState(location.hash === "#office" ? "office" : "shop");
  const [theme, setTheme] = useState(localStorage.getItem("vb-theme") || "light");
  const [big, setBig] = useState(localStorage.getItem("vb-big") === "1");
  const [shop, setShop] = useState(null);

  const refresh = () => get("/api/shop").then(setShop).catch(() => {});
  useEffect(() => { refresh(); }, [tab]);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("vb-theme", theme);
  }, [theme]);
  useEffect(() => {
    document.documentElement.classList.toggle("big", big);
    localStorage.setItem("vb-big", big ? "1" : "0");
  }, [big]);

  const go = (t) => { setTab(t); history.replaceState(null, "", t === "office" ? "#office" : "#"); };

  return (
    <div className="app">
      <header className="top">
        <div className="brand">
          <span className="logo">⚡</span>
          <div>
            <b>VoltBay</b>
            <small>Electronics &amp; maker parts · Madurai</small>
          </div>
        </div>
        <nav className="tabs">
          <button className={tab === "shop" ? "on" : ""} onClick={() => go("shop")}>🛒 Shop chat</button>
          <button className={tab === "office" ? "on" : ""} onClick={() => go("office")}>🏢 Back office</button>
        </nav>
        <div className="tools">
          {shop && <span className="pill" title={shop.note}>🤖 Bot setup v{shop.version}</span>}
          <button className="icon" title="Bigger text for the projector" onClick={() => setBig(!big)}>{big ? "A−" : "A+"}</button>
          <button className="icon" title="Light or dark" onClick={() => setTheme(theme === "light" ? "dark" : "light")}>
            {theme === "light" ? "🌙" : "🌞"}
          </button>
        </div>
      </header>
      <main>{tab === "shop" ? <Chat onAnswer={refresh} /> : <BackOffice shop={shop} onChange={refresh} />}</main>
    </div>
  );
}
