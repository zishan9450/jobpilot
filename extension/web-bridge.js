(() => {
  const PAGE_SOURCE = "jobpilot-web";
  const EXT_SOURCE = "jobpilot-extension";
  const ALLOWED_ORIGINS = new Set([
    "https://jobpilot-six-indol.vercel.app",
    "http://localhost:3000",
  ]);
  const ALLOWED_TYPES = new Set(["PING", "CONNECT", "DISCONNECT"]);

  if (!ALLOWED_ORIGINS.has(location.origin)) return;
  if (!location.pathname.startsWith("/quick-finish")) return;

  window.addEventListener("message", (event) => {
    if (event.source !== window) return;
    if (event.origin !== location.origin) return;
    if (!ALLOWED_ORIGINS.has(event.origin)) return;
    const data = event.data;
    if (!data || data.source !== PAGE_SOURCE || !ALLOWED_TYPES.has(data.type)) return;

    const payload = { type: data.type };
    if (data.type === "CONNECT") {
      payload.appUrl = data.appUrl;
      payload.token = data.token;
    }

    chrome.runtime.sendMessage(payload, (response) => {
      const error = chrome.runtime.lastError?.message;
      window.postMessage(
        {
          source: EXT_SOURCE,
          requestId: data.requestId,
          type: data.type,
          ok: Boolean(response?.ok) && !error,
          installed: true,
          connected: Boolean(response?.connected),
          error: error || response?.error || "",
        },
        event.origin,
      );
    });
  });
})();
