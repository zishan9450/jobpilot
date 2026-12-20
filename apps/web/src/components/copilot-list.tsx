"use client";

import { Copy, Pause, Pencil, Play, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { autoSubmitFromCopilots } from "@/lib/apply-mode";
import { modeLabel, statusLabel, toRow, type CopilotDraft } from "@/lib/copilots";
import { createClient } from "@/lib/supabase/client";

export type CopilotCard = CopilotDraft & {
  id: string;
  matches: number;
  applied: number;
};

export function CopilotList({ userId, copilots }: { userId: string; copilots: CopilotCard[] }) {
  const router = useRouter();
  const [hidden, setHidden] = useState<string[]>([]);
  const [statuses, setStatuses] = useState<Partial<Record<string, CopilotCard["status"]>>>({});
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const items = copilots.flatMap((copilot) => {
    if (hidden.includes(copilot.id)) return [];
    const status = statuses[copilot.id] ?? copilot.status;
    return [{ ...copilot, status }];
  });

  async function syncAutoSubmit(supabase: ReturnType<typeof createClient>) {
    const { data } = await supabase.from("copilots").select("status, apply_mode").eq("user_id", userId);
    await supabase
      .from("preferences")
      .update({ auto_submit: autoSubmitFromCopilots((data ?? []) as { status: string; apply_mode: string }[]) })
      .eq("user_id", userId);
  }

  async function setStatus(copilot: CopilotCard, status: CopilotCard["status"]) {
    setPending(copilot.id);
    setError(null);
    const previous = statuses[copilot.id];
    setStatuses((current) => ({ ...current, [copilot.id]: status }));
    const supabase = createClient();
    const { error: updateError } = await supabase.from("copilots").update({ status }).eq("id", copilot.id);
    if (!updateError) await syncAutoSubmit(supabase);
    setPending(null);
    if (updateError) {
      setStatuses((current) => {
        const next = { ...current };
        if (previous) next[copilot.id] = previous;
        else delete next[copilot.id];
        return next;
      });
      setError(updateError.message);
      return;
    }
    router.refresh();
  }

  async function duplicate(copilot: CopilotCard) {
    setPending(copilot.id);
    setError(null);
    const supabase = createClient();
    const payload = toRow({ ...copilot, name: `Copy of ${copilot.name}`, status: "draft" }, userId);
    const { error: insertError } = await supabase.from("copilots").insert(payload);
    setPending(null);
    if (insertError) setError(insertError.message);
    else router.refresh();
  }

  async function remove(copilot: CopilotCard) {
    if (!window.confirm(`Delete ${copilot.name}? Applications already created stay in your tracker.`)) return;
    setPending(copilot.id);
    setError(null);
    setHidden((current) => (current.includes(copilot.id) ? current : [...current, copilot.id]));
    const supabase = createClient();
    const { error: deleteError } = await supabase.from("copilots").delete().eq("id", copilot.id);
    if (!deleteError) await syncAutoSubmit(supabase);
    setPending(null);
    if (deleteError) {
      setHidden((current) => current.filter((id) => id !== copilot.id));
      setError(deleteError.message);
      return;
    }
    router.refresh();
  }

  if (!items.length) {
    return (
      <div>
        {error ? <p className="mb-4 text-sm text-[#E53935]">{error}</p> : null}
        <div className="rounded-2xl border border-dashed border-[#E5E7EB] bg-white p-10 text-center">
          <p className="text-lg font-semibold">No copilots yet</p>
          <p className="mt-2 text-sm text-[#6B7280]">Create one search agent per role. Each one keeps its own titles, locations, and apply mode.</p>
          <Link href="/copilots/new" className="mt-6 inline-flex rounded-full bg-[#E53935] px-5 py-2.5 text-sm font-semibold text-white hover:bg-[#C62828]">
            Create a copilot
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {error ? <p className="text-sm text-[#E53935]">{error}</p> : null}
      <ul className="grid gap-4">
        {items.map((copilot) => (
          <li key={copilot.id} className="rounded-2xl border border-[#E5E7EB] bg-white p-5 shadow-sm">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="text-lg font-semibold">{copilot.name}</h2>
                  <span
                    className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                      copilot.status === "active"
                        ? "bg-[#DCFCE7] text-[#15803D]"
                        : copilot.status === "paused"
                          ? "bg-amber-50 text-amber-700"
                          : "bg-slate-100 text-slate-600"
                    }`}
                  >
                    {statusLabel(copilot.status)}
                  </span>
                </div>
                <p className="mt-1 text-sm text-[#6B7280]">{modeLabel(copilot.apply_mode)}</p>
              </div>
              <p className="text-sm text-[#6B7280]">
                {copilot.matches} matches · {copilot.applied} applied
              </p>
            </div>
            <div className="mt-3 flex flex-wrap gap-2">
              {copilot.job_titles.map((title) => (
                <span key={title} className="rounded-full bg-[#EEF1FB] px-3 py-1 text-xs font-medium text-[#2338A0]">
                  {title}
                </span>
              ))}
              {copilot.remote_enabled
                ? copilot.remote_regions.map((place) => (
                    <span key={place} className="rounded-full bg-slate-100 px-3 py-1 text-xs text-[#374151]">
                      Remote · {place}
                    </span>
                  ))
                : null}
              {copilot.onsite_enabled
                ? copilot.onsite_locations.map((place) => (
                    <span key={place} className="rounded-full bg-slate-100 px-3 py-1 text-xs text-[#374151]">
                      {place}
                    </span>
                  ))
                : null}
            </div>
            <div className="mt-4 flex flex-wrap gap-2">
              {copilot.status === "active" ? (
                <button
                  type="button"
                  disabled={pending === copilot.id}
                  onClick={() => void setStatus(copilot, "paused")}
                  className="inline-flex items-center gap-1 rounded-full border border-[#E5E7EB] px-3 py-1.5 text-sm disabled:opacity-60"
                >
                  <Pause className="h-3.5 w-3.5" /> Pause
                </button>
              ) : (
                <button
                  type="button"
                  disabled={pending === copilot.id}
                  onClick={() => void setStatus(copilot, "active")}
                  className="inline-flex items-center gap-1 rounded-full bg-[#2338A0] px-3 py-1.5 text-sm text-white disabled:opacity-60"
                >
                  <Play className="h-3.5 w-3.5" /> Activate
                </button>
              )}
              <Link href={`/copilots/${copilot.id}/edit`} className="inline-flex items-center gap-1 rounded-full border border-[#E5E7EB] px-3 py-1.5 text-sm">
                <Pencil className="h-3.5 w-3.5" /> Edit
              </Link>
              <button type="button" disabled={pending === copilot.id} onClick={() => void duplicate(copilot)} className="inline-flex items-center gap-1 rounded-full border border-[#E5E7EB] px-3 py-1.5 text-sm disabled:opacity-60">
                <Copy className="h-3.5 w-3.5" /> Duplicate
              </button>
              <button type="button" disabled={pending === copilot.id} onClick={() => void remove(copilot)} className="inline-flex items-center gap-1 rounded-full border border-[#E53935] px-3 py-1.5 text-sm text-[#E53935] disabled:opacity-60">
                <Trash2 className="h-3.5 w-3.5" /> Delete
              </button>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
