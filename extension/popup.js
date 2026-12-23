const DEFAULT_APP = "https://jobpilot-six-indol.vercel.app";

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
};

function send(message) {
  return chrome.runtime.sendMessage(message);
}

function showError(text) {
  els.error.hidden = !text;
  els.error.textContent = text || "";
}

async function loadSettings() {
  const stored = await chrome.storage.local.get({ appUrl: DEFAULT_APP, token: "" });
  els.appUrl.value = stored.appUrl || DEFAULT_APP;
  els.token.value = stored.token || "";
}

async function refreshQueue() {
  showError("");
  els.status.textContent = "Checking…";
  const result = await send({ type: "queue" });
  if (!result?.ok) {
    els.status.textContent = "Disconnected";
    els.count.textContent = "0";
    els.list.innerHTML = "";
    showError(result?.error || "Could not load the queue");
    return;
  }
  const items = result.data?.items || [];
  els.status.textContent = "Connected";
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

els.save.addEventListener("click", async () => {
  await chrome.storage.local.set({
    appUrl: (els.appUrl.value || DEFAULT_APP).replace(/\/+$/, ""),
    token: els.token.value.trim(),
  });
  await refreshQueue();
});

els.refresh.addEventListener("click", () => refreshQueue());

els.autofillTab.addEventListener("click", async () => {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab?.id) return;
  const result = await send({ type: "autofill-tab", tabId: tab.id, url: tab.url || "" });
  if (!result?.ok) showError(result?.error || "Could not autofill this tab");
});

loadSettings().then(refreshQueue);
