"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  BRIDGE_EXT_SOURCE,
  BRIDGE_PAGE_SOURCE,
  isAllowedBridgeOrigin,
  type BridgeMessageType,
  type BridgeReply,
} from "@/lib/extension-bridge";

export type TokenRow = {
  id: string;
  name: string;
  last_used_at: string | null;
  revoked_at: string | null;
  created_at: string;
};

type DetectState = "checking" | "missing" | "disconnected" | "connected";

function pingExtension(
  type: BridgeMessageType,
  extra: Record<string, string> = {},
  timeoutMs = 700,
): Promise<BridgeReply | null> {
  if (typeof window === "undefined" || !isAllowedBridgeOrigin(window.location.origin)) {
    return Promise.resolve(null);
  }
  const requestId = `${type}-${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return new Promise((resolve) => {
    const timer = window.setTimeout(() => {
      window.removeEventListener("message", onMessage);
      resolve(null);
    }, timeoutMs);
    function onMessage(event: MessageEvent) {
      if (event.source !== window) return;
      if (event.origin !== window.location.origin) return;
      const data = event.data as BridgeReply | undefined;
      if (!data || data.source !== BRIDGE_EXT_SOURCE || data.requestId !== requestId) return;
      window.clearTimeout(timer);
      window.removeEventListener("message", onMessage);
      resolve(data);
    }
    window.addEventListener("message", onMessage);
    window.postMessage({ source: BRIDGE_PAGE_SOURCE, type, requestId, ...extra }, window.location.origin);
  });
}

export function ExtensionSetup({
  initialTokens,
  connectHint = false,
  storeUrl = "",
}: {
  initialTokens: TokenRow[];
  connectHint?: boolean;
  storeUrl?: string;
}) {
  const [tokens, setTokens] = useState<TokenRow[]>(initialTokens);
  const [fresh, setFresh] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [copied, setCopied] = useState(false);
  const [detect, setDetect] = useState<DetectState>("checking");
  const [localOpen, setLocalOpen] = useState(false);
  const [manualOpen, setManualOpen] = useState(false);

  const refreshTokens = useCallback(async () => {
    const response = await fetch("/api/extension/tokens");
    if (!response.ok) return;
    const body = (await response.json()) as { tokens?: TokenRow[] };
    setTokens(body.tokens ?? []);
  }, []);

  const applyDetectReply = useCallback((reply: BridgeReply | null) => {
    if (!reply?.ok) {
      setDetect("missing");
      return;
    }
    setDetect(reply.connected ? "connected" : "disconnected");
  }, []);

  const pingUntilReady = useCallback(async () => {
    for (let attempt = 0; attempt < 4; attempt += 1) {
      const reply = await pingExtension("PING", {}, 500);
      if (reply?.ok) return reply;
      await new Promise((resolve) => window.setTimeout(resolve, 250));
    }
    return null;
  }, []);

  const detectExtension = useCallback(async () => {
    setDetect("checking");
    applyDetectReply(await pingUntilReady());
  }, [applyDetectReply, pingUntilReady]);

  useEffect(() => {
    let cancelled = false;
    void pingUntilReady().then((reply) => {
      if (!cancelled) applyDetectReply(reply);
    });
    return () => {
      cancelled = true;
    };
  }, [applyDetectReply, pingUntilReady]);

  async function mintToken(showPlaintext: boolean) {
    const response = await fetch("/api/extension/tokens", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: "Chrome extension" }),
    });
    const body = (await response.json().catch(() => ({}))) as { token?: string; error?: string };
    if (!response.ok || !body.token) {
      setError(body.error || "Could not generate a token");
      return null;
    }
    if (showPlaintext) setFresh(body.token);
    await refreshTokens();
    return body.token;
  }

  async function generate() {
    setPending(true);
    setError(null);
    setCopied(false);
    await mintToken(true);
    setPending(false);
  }

  async function connect() {
    setPending(true);
    setError(null);
    const token = await mintToken(false);
    if (!token) {
      setPending(false);
      return;
    }
    const reply = await pingExtension("CONNECT", { appUrl: window.location.origin, token }, 2500);
    setPending(false);
    if (!reply?.ok) {
      setError(reply?.error || "The extension did not accept the connection. Reload this page and try again.");
      await detectExtension();
      return;
    }
    setFresh(null);
    setDetect("connected");
  }

  async function disconnect() {
    setPending(true);
    setError(null);
    const reply = await pingExtension("DISCONNECT", {}, 1500);
    setPending(false);
    if (!reply?.ok) {
      setError(reply?.error || "Could not disconnect the extension");
      return;
    }
    setDetect("disconnected");
  }

  async function revoke(id: string) {
    setPending(true);
    setError(null);
    const response = await fetch(`/api/extension/tokens/${id}`, { method: "DELETE" });
    setPending(false);
    if (!response.ok) {
      const body = (await response.json().catch(() => ({}))) as { error?: string };
      setError(body.error || "Could not revoke that token");
      return;
    }
    if (fresh) setFresh(null);
    await refreshTokens();
  }

  async function copy() {
    if (!fresh) return;
    await navigator.clipboard.writeText(fresh);
    setCopied(true);
  }

  const active = tokens.filter((token) => !token.revoked_at);
  const highlight = connectHint && detect !== "connected";
  const installHref = storeUrl || undefined;
  const statusLabel = useMemo(() => {
    if (detect === "checking") return "Checking for the Chrome extension…";
    if (detect === "connected") return "Extension Connected";
    if (detect === "disconnected") return "Extension installed, not connected";
    return "Extension not installed";
  }, [detect]);

  return (
    <Card className={highlight ? "ring-2 ring-[#2338A0]" : undefined}>
      <CardHeader>
        <CardTitle>Chrome Extension</CardTitle>
        <p className="text-sm text-[#6B7280]">
          Install Quick-Finish, then connect it with one click. JobPilot fills the form and stops so you can clear the
          CAPTCHA and submit yourself.
        </p>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex flex-wrap items-center gap-2">
          {detect === "connected" ? (
            <span className="inline-flex items-center rounded-full bg-[#E8F5E9] px-3 py-1 text-sm font-medium text-[#1B5E20]">
              Extension Connected
            </span>
          ) : (
            <span className="text-sm text-[#374151]">{statusLabel}</span>
          )}
        </div>

        {detect === "missing" ? (
          <div className="space-y-3">
            {installHref ? (
              <Button type="button" onClick={() => window.open(installHref, "_blank", "noopener,noreferrer")}>
                Install Chrome Extension
              </Button>
            ) : (
              <p className="text-sm text-[#374151]">
                The Chrome Web Store listing is not published yet. Use a local unpacked install while developing.
              </p>
            )}
            <button type="button" className="text-sm font-medium text-[#2338A0]" onClick={() => setLocalOpen((open) => !open)}>
              {localOpen ? "Hide local / unpacked install" : "Local / unpacked install"}
            </button>
            {localOpen ? (
              <ol className="list-decimal space-y-1 pl-5 text-sm text-[#374151]">
                <li>
                  Open <code className="rounded bg-[#F3F5FC] px-1">chrome://extensions</code>
                </li>
                <li>Turn on Developer mode</li>
                <li>
                  Click Load unpacked and choose the repo&apos;s <code className="rounded bg-[#F3F5FC] px-1">extension/</code>{" "}
                  folder
                </li>
                <li>If you are on localhost, open the extension popup and allow localhost access</li>
                <li>Reload this page, then click Connect Extension</li>
              </ol>
            ) : null}
          </div>
        ) : null}

        {detect === "disconnected" ? (
          <div className="space-y-2">
            {connectHint ? (
              <p className="text-sm font-medium text-[#2338A0]">Finish connecting the extension you just opened.</p>
            ) : null}
            <Button type="button" onClick={connect} disabled={pending}>
              {pending ? "Connecting…" : "Connect Extension"}
            </Button>
          </div>
        ) : null}

        {detect === "connected" ? (
          <div className="flex flex-wrap gap-2">
            <Button type="button" variant="outline" onClick={connect} disabled={pending}>
              Reconnect
            </Button>
            <Button type="button" variant="outline" onClick={disconnect} disabled={pending}>
              Disconnect
            </Button>
          </div>
        ) : null}

        {detect === "checking" ? (
          <Button type="button" variant="outline" onClick={detectExtension}>
            Check again
          </Button>
        ) : null}

        {error ? <p className="text-sm text-[#E53935]">{error}</p> : null}

        <div>
          <button type="button" className="text-sm font-medium text-[#2338A0]" onClick={() => setManualOpen((open) => !open)}>
            {manualOpen ? "Hide advanced / manual token" : "Advanced / manual token"}
          </button>
          {manualOpen ? (
            <div className="mt-3 space-y-3">
              <p className="text-sm text-[#6B7280]">
                Regular users do not need this. Generate a token only if you are pasting it into Advanced settings in the
                extension popup.
              </p>
              <div className="flex flex-wrap gap-2">
                <Button type="button" variant="outline" onClick={() => void generate()} disabled={pending}>
                  Generate Extension Token
                </Button>
                {fresh ? (
                  <Button type="button" variant="outline" onClick={copy}>
                    {copied ? "Copied" : "Copy token"}
                  </Button>
                ) : null}
              </div>
              {fresh ? (
                <p className="break-all rounded-xl bg-[#F3F5FC] p-3 font-mono text-xs text-[#111827]">
                  {fresh}
                  <span className="mt-2 block font-sans text-[#6B7280]">This token is shown once. JobPilot stores only a hash.</span>
                </p>
              ) : null}
              <ul className="space-y-2 text-sm">
                {active.map((token) => (
                  <li key={token.id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#E5E7EB] px-3 py-2">
                    <span>
                      {token.name}
                      <span className="ml-2 text-xs text-[#6B7280]">
                        {token.last_used_at ? `Last used ${new Date(token.last_used_at).toLocaleString()}` : "Never used"}
                      </span>
                    </span>
                    <Button type="button" size="sm" variant="outline" disabled={pending} onClick={() => revoke(token.id)}>
                      Revoke
                    </Button>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
        <p className="text-xs text-[#6B7280]">
          Read the{" "}
          <a href="/privacy" className="font-medium text-[#2338A0]">
            privacy policy
          </a>{" "}
          for what the extension can access.
        </p>
      </CardContent>
    </Card>
  );
}
