const DEFAULT_APP = "https://jobpilot-six-indol.vercel.app";

async function settings() {
  const stored = await chrome.storage.local.get({ appUrl: DEFAULT_APP, token: "" });
  return {
    appUrl: (stored.appUrl || DEFAULT_APP).replace(/\/+$/, ""),
    token: stored.token || "",
  };
}

async function api(path, options = {}) {
  const { appUrl, token } = await settings();
  if (!token) throw new Error("Save an extension token in the popup first");
  const response = await fetch(`${appUrl}${path}`, {
    ...options,
    headers: {
      Authorization: `Bearer ${token}`,
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...(options.headers || {}),
    },
  });
  if (path.endsWith("/resume")) {
    if (!response.ok) throw new Error(`Resume download failed (${response.status})`);
    const buffer = await response.arrayBuffer();
    const bytes = Array.from(new Uint8Array(buffer));
    const disposition = response.headers.get("content-disposition") || "";
    const match = disposition.match(/filename="([^"]+)"/);
    return { bytes, filename: match?.[1] || "resume.pdf", mimeType: "application/pdf" };
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
}

function applyUrl(item) {
  const base = (item.apply_url || item.url || "").split("#")[0];
  return `${base}#jobpilot_app=${item.id}`;
}

async function openItem(item) {
  await chrome.tabs.create({ url: applyUrl(item) });
}

async function nextAfter(applicationId) {
  const queue = await api("/api/extension/queue");
  const items = queue.items || [];
  const next = items.find((item) => item.id !== applicationId) || items[0];
  if (next && next.id !== applicationId) await openItem(next);
  return next || null;
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  (async () => {
    if (message?.type === "queue") {
      return { ok: true, data: await api("/api/extension/queue") };
    }
    if (message?.type === "payload") {
      return { ok: true, data: await api(`/api/extension/applications/${message.id}/payload`) };
    }
    if (message?.type === "resume") {
      return { ok: true, data: await api(`/api/extension/applications/${message.id}/resume`) };
    }
    if (message?.type === "complete") {
      const data = await api(`/api/extension/applications/${message.id}/complete`, {
        method: "POST",
        body: JSON.stringify({
          outcome: message.outcome,
          note: message.note || "",
          confirmation_url: message.confirmation_url || "",
        }),
      });
      if (message.advance) await nextAfter(message.id);
      return { ok: true, data };
    }
    if (message?.type === "open") {
      await openItem(message.item);
      return { ok: true };
    }
    if (message?.type === "autofill-tab") {
      const queue = await api("/api/extension/queue");
      const items = queue.items || [];
      const hash = (message.url || "").split("#jobpilot_app=")[1];
      const matched =
        items.find((item) => item.id === hash) ||
        items.find((item) => {
          const target = (item.apply_url || item.url || "").split("#")[0];
          return target && (message.url || "").startsWith(target.split("?")[0]);
        });
      if (!matched) throw new Error("This tab does not match a queued application");
      await chrome.tabs.sendMessage(message.tabId, { type: "autofill", id: matched.id });
      return { ok: true, id: matched.id };
    }
    if (message?.type === "match-url") {
      const queue = await api("/api/extension/queue");
      const items = queue.items || [];
      const url = message.url || "";
      const matched = items.find((item) => {
        const target = (item.apply_url || item.url || "").split("#")[0];
        return target && url.split("#")[0].startsWith(target.split("?")[0]);
      });
      return { ok: true, item: matched || null };
    }
    throw new Error("Unknown message");
  })()
    .then(sendResponse)
    .catch((error) => sendResponse({ ok: false, error: error instanceof Error ? error.message : String(error) }));
  return true;
});
