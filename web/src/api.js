async function call(method, url, body) {
  const key = localStorage.getItem("vb-admin") || "";
  const r = await fetch(url, {
    method,
    headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...(key ? { "x-admin-key": key } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || `Request failed (${r.status})`);
  return data;
}
export const get = (url) => call("GET", url);
export const post = (url, body = {}) => call("POST", url, body);

// Plain-words labels for each tool step, used on both screens.
export function stepLabel(s) {
  const a = s.args || {};
  switch (s.tool) {
    case "find_order": return `📦 Looked up order ${a.order_number ?? ""}`;
    case "check_stock": return `🔌 Checked stock: ${a.product ?? ""}`;
    case "search_products": return `🔎 Searched products: ${a.words ?? ""}`;
    case "read_policy": return `📜 Read shop policy: ${a.topic ?? ""}`;
    case "hand_to_human": return `🙋 Passed the chat to shop staff`;
    default: return `⚙️ ${s.tool}`;
  }
}
export const secs = (ms) => `${(ms / 1000).toFixed(1)} s`;
export const usd = (x) => `$${Number(x || 0).toFixed(5)}`;
