"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { STATUS_LABEL, TRACKER_STATUSES, USER_MOVES, manualNextStep } from "@/lib/statuses";
import { createClient } from "@/lib/supabase/client";
import { manualApplicationSchema } from "@/lib/validation";

export type TrackerCard = {
  id: string;
  company: string;
  title: string;
  url: string;
  status: string;
  notes: string;
  source: string;
  review?: { hold_reason?: string } | null;
};

export function TrackerBoard({ userId, cards }: { userId: string; cards: TrackerCard[] }) {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [company, setCompany] = useState("");
  const [title, setTitle] = useState("");
  const [url, setUrl] = useState("");
  const [notes, setNotes] = useState("");

  async function move(id: string, status: string, nextNotes: string) {
    const supabase = createClient();
    const { error: updateError } = await supabase.from("applications").update({ status, notes: nextNotes }).eq("id", id);
    if (updateError) setError(updateError.message);
    else router.refresh();
  }

  async function addManual(event: FormEvent) {
    event.preventDefault();
    const parsed = manualApplicationSchema.safeParse({
      company,
      title,
      url,
      notes,
      status: "manual",
    });
    if (!parsed.success) {
      setError(parsed.error.issues[0]?.message ?? "Check the form");
      return;
    }
    const supabase = createClient();
    const { error: insertError } = await supabase.from("applications").insert({
      user_id: userId,
      company: parsed.data.company,
      title: parsed.data.title,
      url: parsed.data.url,
      notes: parsed.data.notes,
      status: "manual",
      source: "manual",
    });
    if (insertError) setError(insertError.message);
    else {
      setCompany("");
      setTitle("");
      setUrl("");
      setNotes("");
      router.refresh();
    }
  }

  return (
    <div className="space-y-6">
      <form onSubmit={addManual} className="grid gap-2 rounded-lg border border-border bg-card p-4 sm:grid-cols-4">
        <Input placeholder="Company" value={company} onChange={(event) => setCompany(event.target.value)} required />
        <Input placeholder="Title" value={title} onChange={(event) => setTitle(event.target.value)} required />
        <Input placeholder="https://…" value={url} onChange={(event) => setUrl(event.target.value)} />
        <Button type="submit">Add manual</Button>
        <Input className="sm:col-span-4" placeholder="Notes" value={notes} onChange={(event) => setNotes(event.target.value)} />
      </form>
      {error ? <p className="text-sm text-destructive">{error}</p> : null}
      <div className="grid gap-3 md:grid-cols-3 xl:grid-cols-4">
        {TRACKER_STATUSES.map((status) => (
          <section key={status} className="rounded-lg border border-border bg-secondary/40 p-3">
            <h2 className="text-sm font-medium">{STATUS_LABEL[status]}</h2>
            <div className="mt-2 space-y-2">
              {cards
                .filter((card) => card.status === status)
                .map((card) => (
                  <article key={card.id} className="rounded-md border border-border bg-card p-3 text-sm">
                    <Link href={`/applications/${card.id}`} className="font-medium hover:underline">
                      {card.title}
                    </Link>
                    <p className="text-muted-foreground">{card.company}</p>
                    {card.status === "manual" ? <p className="mt-1 text-xs">{manualNextStep()}</p> : null}
                    {card.review?.hold_reason ? (
                      <p className="mt-1 text-xs text-muted-foreground">Why not submitted: {card.review.hold_reason}</p>
                    ) : null}
                    {card.url ? (
                      <a className="text-primary underline" href={card.url}>
                        Posting
                      </a>
                    ) : null}
                    <textarea
                      className="mt-2 w-full rounded-md border border-input bg-background p-2 text-xs"
                      defaultValue={card.notes}
                      onBlur={(event) => void move(card.id, card.status, event.target.value)}
                    />
                    <select
                      className="mt-2 h-8 w-full rounded-md border border-input bg-background px-2 text-xs"
                      value={card.status}
                      onChange={(event) => void move(card.id, event.target.value, card.notes)}
                    >
                      {USER_MOVES.map((option) => (
                        <option key={option} value={option}>
                          {STATUS_LABEL[option]}
                        </option>
                      ))}
                    </select>
                  </article>
                ))}
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}
