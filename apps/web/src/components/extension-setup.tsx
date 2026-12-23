"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export type TokenRow = {
  id: string;
  name: string;
  last_used_at: string | null;
  revoked_at: string | null;
  created_at: string;
};

export function ExtensionSetup({ initialTokens }: { initialTokens: TokenRow[] }) {
  const [tokens, setTokens] = useState<TokenRow[]>(initialTokens);
  const [fresh, setFresh] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [copied, setCopied] = useState(false);

  async function refresh() {
    const response = await fetch("/api/extension/tokens");
    if (!response.ok) return;
    const body = (await response.json()) as { tokens?: TokenRow[] };
    setTokens(body.tokens ?? []);
  }

  async function generate() {
    setPending(true);
    setError(null);
    setCopied(false);
    const response = await fetch("/api/extension/tokens", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: "Chrome extension" }),
    });
    const body = (await response.json().catch(() => ({}))) as { token?: string; error?: string };
    setPending(false);
    if (!response.ok || !body.token) {
      setError(body.error || "Could not generate a token");
      return;
    }
    setFresh(body.token);
    await refresh();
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
    await refresh();
  }

  async function copy() {
    if (!fresh) return;
    await navigator.clipboard.writeText(fresh);
    setCopied(true);
  }

  const active = tokens.filter((token) => !token.revoked_at);

  return (
    <Card>
      <CardHeader>
        <CardTitle>Chrome Extension Setup</CardTitle>
        <p className="text-sm text-[#6B7280]">
          Generate a token, load the unpacked extension, then open a held application from this queue.
        </p>
      </CardHeader>
      <CardContent className="space-y-4">
        <ol className="list-decimal space-y-1 pl-5 text-sm text-[#374151]">
          <li>
            Open <code className="rounded bg-[#F3F5FC] px-1">chrome://extensions</code>
          </li>
          <li>Turn on Developer mode</li>
          <li>
            Click Load unpacked and choose the repo&apos;s <code className="rounded bg-[#F3F5FC] px-1">extension/</code>{" "}
            folder
          </li>
        </ol>
        <div className="flex flex-wrap gap-2">
          <Button type="button" onClick={generate} disabled={pending}>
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
            <span className="mt-2 block font-sans text-[#6B7280]">
              This token is shown once. Paste it into the extension popup.
            </span>
          </p>
        ) : null}
        {error ? <p className="text-sm text-[#E53935]">{error}</p> : null}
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
      </CardContent>
    </Card>
  );
}
