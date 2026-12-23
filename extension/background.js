const DEFAULT_APP = "https://jobpilot-six-indol.vercel.app";
const ALLOWED_APPS = new Set([DEFAULT_APP, "http://localhost:3000"]);
const LOCALHOST_ORIGIN = "http://localhost:3000/*";
const CONNECT_TYPES = new Set(["PING", "CONNECT", "DISCONNECT"]);

function normalizeAppUrl(value) {
  const raw = String(value || DEFAULT_APP).replace(/\/+$/, "");
  try {
    const origin = new URL(raw).origin;
    return ALLOWED_APPS.has(origin) ? origin : DEFAULT_APP;
  } catch {
    return DEFAULT_APP;
  }
}

function senderOrigin(sender) {
  if (sender?.origin) return sender.origin;
  try {
    return sender?.url ? new URL(sender.url).origin : "";
  } catch {
    return "";
  }
}

function isTrustedConnectSender(sender, external) {
  const origin = senderOrigin(sender);
  if (external) return ALLOWED_APPS.has(origin);
  if (sender?.id && sender.id !== chrome.runtime.id) return false;
  if (!sender?.tab) return true;
  return ALLOWED_APPS.has(origin);
}

async function settings() {
  const stored = await chrome.storage.local.get({ appUrl: DEFAULT_APP, token: "" });
  return {
    appUrl: normalizeAppUrl(stored.appUrl),
    token: stored.token || "",
  };
}

async function ensureLocalhostAccess(appUrl) {
  if (appUrl !== "http://localhost:3000") return;
  const granted = await chrome.permissions.contains({ origins: [LOCALHOST_ORIGIN] });
  if (!granted) throw new Error("Allow localhost access from the extension popup first");
}

async function api(path, options = {}) {
  const { appUrl, token } = await settings();
  if (!token) throw new Error("Connect the extension from JobPilot Quick-Finish first");
  await ensureLocalhostAccess(appUrl);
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

async function pingExtension() {
  const { token, appUrl } = await settings();
  return { ok: true, installed: true, connected: Boolean(token), appUrl };
}

async function connectExtension(message, sender, external) {
  if (!isTrustedConnectSender(sender, external)) throw new Error("Connect is only allowed from JobPilot");
  const origin = senderOrigin(sender);
  const appUrl = normalizeAppUrl(message.appUrl || origin || DEFAULT_APP);
  const token = String(message.token || "").trim();
  if (!token) throw new Error("Missing extension token");
  await ensureLocalhostAccess(appUrl);
  await chrome.storage.local.set({ appUrl, token });
  try {
    await api("/api/extension/queue");
  } catch (error) {
    await chrome.storage.local.set({ token: "" });
    throw error;
  }
  return { ok: true, installed: true, connected: true, appUrl };
}

async function disconnectExtension(sender, external) {
  if (!isTrustedConnectSender(sender, external)) throw new Error("Disconnect is only allowed from JobPilot");
  await chrome.storage.local.set({ token: "" });
  return { ok: true, installed: true, connected: false };
}

async function ensureAutofillScript(tabId) {
  try {
    const pong = await chrome.tabs.sendMessage(tabId, { type: "ping" });
    if (pong?.ok) return;
  } catch {
    // Supported ATS pages already have content.js. Custom-domain embeds need an inject.
  }
  await chrome.scripting.executeScript({
    target: { tabId },
    files: ["content.js"],
  });
}

async function handleConnectMessage(message, sender, external) {
  if (message?.type === "PING") return pingExtension();
  if (message?.type === "CONNECT") return connectExtension(message, sender, external);
  if (message?.type === "DISCONNECT") return disconnectExtension(sender, external);
  throw new Error("Unknown message");
}

async function handleRuntimeMessage(message) {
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
    await ensureAutofillScript(message.tabId);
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
}

function reply(promise, sendResponse) {
  promise
    .then(sendResponse)
    .catch((error) => sendResponse({ ok: false, error: error instanceof Error ? error.message : String(error) }));
  return true;
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (CONNECT_TYPES.has(message?.type)) {
    return reply(handleConnectMessage(message, sender, false), sendResponse);
  }
  return reply(handleRuntimeMessage(message), sendResponse);
});

chrome.runtime.onMessageExternal.addListener((message, sender, sendResponse) => {
  if (!CONNECT_TYPES.has(message?.type)) {
    sendResponse({ ok: false, error: "Unknown message" });
    return undefined;
  }
  return reply(handleConnectMessage(message, sender, true), sendResponse);
});
