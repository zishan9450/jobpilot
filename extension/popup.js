const DEFAULT_APP = "https://jobpilot-six-indol.vercel.app";
const LOCALHOST_ORIGIN = "http://localhost:3000/*";

const els = {
  appUrl: document.getElementById("appUrl"),
  token: document.getElementById("token"),
  save: document.getElementById("save"),
  refresh: document.getElementById("refresh"),
  status: document.getElementById("status"),
  count: document.getElementById("count"),
  list: document.getElementById("list"),
  error: document.getElementById("error"),
  autofillTab: document.getElementById("autofillTab"),
  connect: document.getElementById("connect"),
  connectPanel: document.getElementById("connectPanel"),
  queuePanel: document.getElementById("queuePanel"),
  advancedToggle: document.getElementById("advancedToggle"),
  advanced: document.getElementById("advanced"),
  disconnect: document.getElementById("disconnect"),
  allowLocal: document.getElementById("allowLocal"),
};

function send(message) {
  return chrome.runtime.sendMessage(message);
}

function showError(text) {
  els.error.hidden = !text;
  els.error.textContent = text || "";
}

function currentAppUrl() {
  return (els.appUrl.value || DEFAULT_APP).replace(/\/+$/, "");
}

async function loadSettings() {
  const stored = await chrome.storage.local.get({ appUrl: DEFAULT_APP, token: "" });
  els.appUrl.value = stored.appUrl || DEFAULT_APP;
  els.token.value = stored.token || "";
  return stored;
}

async function localhostGranted() {
  return chrome.permissions.contains({ origins: [LOCALHOST_ORIGIN] });
}

async function requestLocalhost() {
  return chrome.permissions.request({ origins: [LOCALHOST_ORIGIN] });
}

async function refreshLocalButton() {
  const needsLocal = currentAppUrl().startsWith("http://localhost:3000");
  els.allowLocal.hidden = !needsLocal || (await localhostGranted());
}

function setConnectedUi(connected) {
  els.connectPanel.hidden = connected;
  els.queuePanel.hidden = !connected;
  els.status.textContent = connected ? "Connected" : "Not connected";
}

async function refreshQueue() {
  showError("");
  const stored = await loadSettings();
  await refreshLocalButton();
  if (!stored.token) {
    setConnectedUi(false);
    els.count.textContent = "0";
    els.list.innerHTML = "";
    return;
  }
  els.status.textContent = "Checking…";
  const result = await send({ type: "queue" });
  if (!result?.ok) {
    setConnectedUi(false);
    els.count.textContent = "0";
    els.list.innerHTML = "";
    showError(result?.error || "Could not load the queue");
    return;
  }
  setConnectedUi(true);
  const items = result.data?.items || [];
  els.count.textContent = String(result.data?.counts?.captcha ?? items.length);
  els.list.innerHTML = "";
  items.slice(0, 8).forEach((item) => {
    const li = document.createElement("li");
    li.innerHTML = `<p><strong></strong></p><p class="meta"></p><div class="actions"></div>`;
    li.querySelector("strong").textContent = item.title || "Untitled role";
    li.querySelector(".meta").textContent = `${item.company || ""} · ${item.ats || ""} · ${item.hold_reason || item.status}`;
    const open = document.createElement("button");
    open.type = "button";
    open.textContent = "Open & Autofill";
    open.addEventListener("click", () => send({ type: "open", item }));
    li.querySelector(".actions").append(open);
    els.list.append(li);
  });
}

els.connect.addEventListener("click", async () => {
  showError("");
  const appUrl = currentAppUrl() || DEFAULT_APP;
  if (appUrl.startsWith("http://localhost:3000") && !(await requestLocalhost())) {
    showError("Allow localhost access to connect a local JobPilot app");
    await refreshLocalButton();
    return;
  }
  await chrome.tabs.create({ url: `${appUrl}/quick-finish?connect=1` });
});

els.allowLocal.addEventListener("click", async () => {
  const granted = await requestLocalhost();
  if (!granted) showError("Localhost access was not granted");
  await refreshLocalButton();
});

els.save.addEventListener("click", async () => {
  const appUrl = currentAppUrl() || DEFAULT_APP;
  if (appUrl.startsWith("http://localhost:3000") && !(await requestLocalhost())) {
    showError("Allow localhost access to use a local JobPilot app");
    return;
  }
  await chrome.storage.local.set({
    appUrl,
    token: els.token.value.trim(),
  });
  await refreshQueue();
});

els.disconnect.addEventListener("click", async () => {
  await send({ type: "DISCONNECT" });
  els.token.value = "";
  await refreshQueue();
});

els.refresh.addEventListener("click", () => refreshQueue());

els.advancedToggle.addEventListener("click", () => {
  els.advanced.hidden = !els.advanced.hidden;
});

els.autofillTab.addEventListener("click", async () => {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab?.id) return;
  const result = await send({ type: "autofill-tab", tabId: tab.id, url: tab.url || "" });
  if (!result?.ok) showError(result?.error || "Could not autofill this tab");
});

chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && (changes.token || changes.appUrl)) refreshQueue();
});

loadSettings().then(refreshQueue);
