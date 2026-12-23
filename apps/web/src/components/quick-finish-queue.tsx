"use client";

import { useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
import { atsLabel, autofillHref, holdLabel, type QuickFinishItem } from "@/lib/quick-finish";

const TABS = [
  { id: "captcha", label: "CAPTCHA Held" },
  { id: "ready", label: "All Ready" },
  { id: "unconfirmed", label: "Unconfirmed" },
] as const;

type TabId = (typeof TABS)[number]["id"];

export function QuickFinishQueue({ items }: { items: QuickFinishItem[] }) {
  const [tab, setTab] = useState<TabId>("captcha");
  const [pendingId, setPendingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [rows, setRows] = useState(items);

  const visible = useMemo(() => {
    if (tab === "captcha") return rows.filter((item) => item.hold_reason === "captcha");
    if (tab === "unconfirmed") return rows.filter((item) => item.status === "submit_unconfirmed");
    return rows.filter((item) => item.status === "needs_you" || item.status === "prepared");
  }, [rows, tab]);

  async function complete(id: string, outcome: "submitted" | "skipped") {
    setPendingId(id);
    setError(null);
    const response = await fetch(`/api/extension/applications/${id}/complete`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ outcome }),
    });
    const body = (await response.json().catch(() => ({}))) as { error?: string };
    setPendingId(null);
    if (!response.ok) {
      setError(body.error || "Could not update that application");
      return;
    }
    setRows((current) => current.filter((item) => item.id !== id));
  }

  function openAndAutofill(item: QuickFinishItem) {
    window.open(autofillHref(item.apply_url || item.url, item.id), "_blank", "noopener,noreferrer");
  }

  function openNext() {
    const next = visible[0];
    if (next) openAndAutofill(next);
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-2">
          {TABS.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setTab(item.id)}
              className={`rounded-full px-3 py-1.5 text-sm ${
                tab === item.id ? "bg-[#2338A0] text-white" : "border border-[#E5E7EB] bg-white text-[#374151]"
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>
        <Button type="button" onClick={openNext} disabled={visible.length === 0}>
          Open Next
        </Button>
      </div>
      {error ? <p className="text-sm text-[#E53935]">{error}</p> : null}
      <ul className="space-y-3">
        {visible.map((item) => (
          <li key={item.id} className="rounded-2xl border border-[#E5E7EB] bg-white p-4 shadow-sm">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <p className="font-semibold">{item.title || "Untitled role"}</p>
                <p className="text-sm text-[#111827]">{item.company}</p>
                <p className="mt-1 text-xs text-[#6B7280]">{holdLabel(item.hold_reason)}</p>
              </div>
              <span className="rounded-full bg-[#EEF1FB] px-2 py-0.5 text-xs font-medium text-[#2338A0]">
                {atsLabel(item.ats || item.source_type)}
              </span>
            </div>
            <div className="mt-3 flex flex-wrap gap-2">
              <Button type="button" size="sm" onClick={() => openAndAutofill(item)}>
                Open & Autofill
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={pendingId === item.id}
                onClick={() => complete(item.id, "submitted")}
              >
                Mark Submitted
              </Button>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                disabled={pendingId === item.id}
                onClick={() => complete(item.id, "skipped")}
              >
                Skip
              </Button>
            </div>
          </li>
        ))}
      </ul>
      {visible.length === 0 ? <p className="text-sm text-[#6B7280]">Nothing in this view.</p> : null}
    </div>
  );
}
