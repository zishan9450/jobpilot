(() => {
  if (globalThis.__jobpilotQuickFinishLoaded) return;
  globalThis.__jobpilotQuickFinishLoaded = true;

  const HASH_PREFIX = "jobpilot_app=";
  let currentId = "";
  let payload = null;
  let filled = 0;
  let resumeAttached = false;
  let unfilled = [];
  let hudRoot = null;

  function hashId() {
    const hash = location.hash.startsWith("#") ? location.hash.slice(1) : location.hash;
    const part = hash.split("&").find((item) => item.startsWith(HASH_PREFIX));
    return part ? decodeURIComponent(part.slice(HASH_PREFIX.length)) : "";
  }

  function send(message) {
    return chrome.runtime.sendMessage(message);
  }

  function nativeSet(el, value) {
    const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
    if (setter) setter.call(el, value);
    else el.value = value;
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    el.dispatchEvent(new Event("blur", { bubbles: true }));
  }

  function labelFor(el) {
    const bits = [
      el.getAttribute("aria-label"),
      el.getAttribute("placeholder"),
      el.getAttribute("name"),
      el.id,
      el.closest("label")?.innerText,
    ];
    if (el.id) {
      const labelled = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (labelled) bits.push(labelled.innerText);
    }
    const wrap = el.closest("label, .field, .application-field, [class*='question'], [class*='field']");
    if (wrap) bits.push(wrap.innerText);
    return bits.filter(Boolean).join(" ").replace(/\s+/g, " ").trim().toLowerCase();
  }

  function fold(text) {
    return String(text || "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, " ")
      .trim();
  }

  function answersFrom(data) {
    const rows = [];
    const profile = data.profile || {};
    const standing = data.standing || {};
    const push = (label, value) => {
      if (value) rows.push({ label: fold(label), value: String(value) });
    };
    push("full name", profile.full_name);
    push("name", profile.full_name);
    push("first name", profile.first_name);
    push("last name", profile.last_name);
    push("email", profile.email);
    push("phone", profile.phone);
    push("location", profile.location);
    push("linkedin", profile.linkedin_url);
    push("github", profile.github_url);
    push("portfolio", profile.portfolio_url);
    push("website", profile.website);
    push("current company", standing.current_company);
    push("current title", standing.current_title);
    push("notice period", standing.notice_period);
    push("years of experience", standing.years_experience);
    push("pronouns", standing.pronouns);
    (data.fields || []).forEach((field) => {
      if (field?.value) push(field.label || field.question || "", field.value);
    });
    (data.answer_bank || []).forEach((row) => push(row.question, row.answer));
    (data.answers || []).forEach((row) => {
      if (typeof row === "string") return;
      push(row.question || row.label, row.answer || row.value);
    });
    if (data.application?.cover_note) push("cover letter", data.application.cover_note);
    return rows;
  }

  function matchAnswer(label, answers) {
    const folded = fold(label);
    if (!folded) return "";
    let best = "";
    let score = 0;
    answers.forEach((row) => {
      if (!row.label) return;
      if (folded.includes(row.label) || row.label.includes(folded)) {
        const next = Math.min(folded.length, row.label.length);
        if (next > score) {
          score = next;
          best = row.value;
        }
      }
    });
    return best;
  }

  function clickChoice(text) {
    const wanted = fold(text);
    const nodes = [...document.querySelectorAll("button, [role='option'], [role='radio'], label, li")];
    const hit = nodes.find((node) => {
      const text = fold(node.innerText);
      if (/\b(submit|apply now|send application)\b/.test(text)) return false;
      return text === wanted || text.includes(wanted);
    });
    if (hit) {
      hit.click();
      return true;
    }
    return false;
  }

  function fillSelect(el, value) {
    const wanted = fold(value);
    const option = [...el.options].find((item) => fold(item.text) === wanted || fold(item.value) === wanted || fold(item.text).includes(wanted));
    if (!option) return false;
    el.value = option.value;
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }

  async function attachResume(id) {
    const inputs = [...document.querySelectorAll('input[type="file"]')];
    if (!inputs.length) return false;
    const result = await send({ type: "resume", id });
    if (!result?.ok) return false;
    const bytes = new Uint8Array(result.data.bytes || []);
    const file = new File([bytes], result.data.filename || "resume.pdf", { type: "application/pdf" });
    inputs.forEach((input) => {
      const transfer = new DataTransfer();
      transfer.items.add(file);
      input.files = transfer.files;
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
    });
    return true;
  }

  function requiredEmpty() {
    return [...document.querySelectorAll("input, textarea, select")]
      .filter((el) => (el.required || el.getAttribute("aria-required") === "true") && el.type !== "hidden" && el.type !== "file")
      .filter((el) => !String(el.value || "").trim())
      .map((el) => ({ el, label: labelFor(el) || el.name || "Required field" }));
  }

  function confirmationVisible() {
    const path = location.pathname.toLowerCase();
    if (path.includes("/confirmation") || path.includes("/thanks") || path.includes("/thank")) return true;
    const text = document.body?.innerText?.toLowerCase() || "";
    return (
      text.includes("application submitted") ||
      text.includes("thank you for applying") ||
      text.includes("thanks for applying") ||
      text.includes("application received")
    );
  }

  function ensureHud() {
    if (hudRoot) return hudRoot;
    const host = document.createElement("div");
    host.id = "jobpilot-quick-finish";
    const shadow = host.attachShadow({ mode: "open" });
    shadow.innerHTML = `
      <style>
        :host { all: initial; }
        .hud { position: fixed; right: 16px; bottom: 16px; z-index: 2147483646; width: 280px;
          font: 13px/1.4 ui-sans-serif, system-ui, sans-serif; color: #111827;
          background: #fff; border: 1px solid #e5e7eb; border-radius: 16px; box-shadow: 0 10px 30px rgb(17 24 39 / 0.16); }
        .hud.min .body { display: none; }
        header { display: flex; justify-content: space-between; padding: 10px 12px; border-bottom: 1px solid #e5e7eb; font-weight: 700; }
        .body { padding: 10px 12px 12px; }
        p { margin: 0 0 6px; }
        ul { margin: 0 0 8px; padding-left: 16px; max-height: 90px; overflow: auto; }
        button { border: 0; border-radius: 999px; padding: 6px 10px; margin: 0 6px 6px 0; cursor: pointer; }
        .primary { background: #e53935; color: #fff; }
        .ready { outline: 2px solid #2338a0; }
        .ghost { background: #f3f5fc; color: #2338a0; }
        a { color: #2338a0; cursor: pointer; }
      </style>
      <div class="hud">
        <header><span>JobPilot</span><span><button class="ghost" data-min>Min</button><button class="ghost" data-close>Close</button></span></header>
        <div class="body">
          <p data-filled></p>
          <p data-resume></p>
          <ul data-missing></ul>
          <button class="ghost" data-refill>Re-fill</button>
          <button class="primary" data-submit>Mark Submitted & Next</button>
          <button class="ghost" data-skip>Skip & Next</button>
        </div>
      </div>`;
    document.documentElement.append(host);
    hudRoot = shadow;
    shadow.querySelector("[data-min]").addEventListener("click", () => shadow.querySelector(".hud").classList.toggle("min"));
    shadow.querySelector("[data-close]").addEventListener("click", () => host.remove());
    shadow.querySelector("[data-refill]").addEventListener("click", () => runFill(currentId));
    shadow.querySelector("[data-submit]").addEventListener("click", () => finish("submitted"));
    shadow.querySelector("[data-skip]").addEventListener("click", () => finish("skipped"));
    return shadow;
  }

  function renderHud() {
    const shadow = ensureHud();
    shadow.querySelector("[data-filled]").textContent = `Filled ${filled} field${filled === 1 ? "" : "s"}`;
    shadow.querySelector("[data-resume]").textContent = resumeAttached ? "Resume attached" : "Resume not attached yet";
    const list = shadow.querySelector("[data-missing]");
    list.innerHTML = "";
    unfilled.forEach((item) => {
      const li = document.createElement("li");
      const link = document.createElement("a");
      link.textContent = item.label;
      link.addEventListener("click", () => item.el.scrollIntoView({ behavior: "smooth", block: "center" }));
      li.append(link);
      list.append(li);
    });
    const submit = shadow.querySelector("[data-submit]");
    submit.classList.toggle("ready", confirmationVisible());
  }

  async function finish(outcome) {
    if (!currentId) return;
    await send({
      type: "complete",
      id: currentId,
      outcome,
      confirmation_url: location.href,
      advance: true,
    });
  }

  async function runFill(id) {
    currentId = id;
    const result = await send({ type: "payload", id });
    if (!result?.ok) {
      ensureHud();
      hudRoot.querySelector("[data-filled]").textContent = result?.error || "Could not load this application";
      return;
    }
    payload = result.data;
    const answers = answersFrom(payload);
    filled = 0;
    const controls = [...document.querySelectorAll("input, textarea, select")];
    controls.forEach((el) => {
      if (el.type === "hidden" || el.type === "password" || el.type === "file" || el.disabled) return;
      const label = labelFor(el);
      const value = matchAnswer(label, answers);
      if (!value) return;
      if (el.tagName === "SELECT") {
        if (fillSelect(el, value)) filled += 1;
        return;
      }
      if (el.type === "checkbox" || el.type === "radio") {
        const shouldCheck = /^(yes|true|1|y)$/i.test(value) || fold(label).includes(fold(value));
        if (shouldCheck && !el.checked) {
          el.click();
          filled += 1;
        }
        return;
      }
      nativeSet(el, value);
      filled += 1;
    });
    document.querySelectorAll("[role='combobox'], [aria-haspopup='listbox']").forEach((el) => {
      const value = matchAnswer(labelFor(el), answers);
      if (!value) return;
      el.click();
      setTimeout(() => clickChoice(value), 150);
    });
    answers.forEach((row) => {
      if (/^(yes|no)$/i.test(row.value)) {
        const question = [...document.querySelectorAll("fieldset, [class*='question'], label")].find((node) =>
          fold(node.innerText).includes(row.label),
        );
        if (question) {
          const btn = [...question.querySelectorAll("button, label, [role='radio']")].find((node) => fold(node.innerText) === fold(row.value));
          if (btn) btn.click();
        }
      }
    });
    resumeAttached = await attachResume(id);
    unfilled = requiredEmpty();
    renderHud();
  }

  async function boot() {
    const fromHash = hashId();
    if (fromHash) {
      await runFill(fromHash);
      return;
    }
    if (!location.hash.includes(HASH_PREFIX)) {
      const matched = await send({ type: "match-url", url: location.href });
      if (matched?.item?.id && /application|apply|greenhouse|ashby|lever/i.test(location.href)) {
        await runFill(matched.item.id);
      }
    }
  }

  chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (message?.type === "ping") {
      sendResponse({ ok: true });
      return undefined;
    }
    if (message?.type === "autofill" && message.id) {
      runFill(message.id).then(() => sendResponse({ ok: true }));
      return true;
    }
    return undefined;
  });

  boot();
  const observer = new MutationObserver(() => {
    if (currentId && confirmationVisible()) renderHud();
  });
  observer.observe(document.documentElement, { childList: true, subtree: true });
})();
