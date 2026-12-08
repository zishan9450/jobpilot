"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { createClient } from "@/lib/supabase/client";
import { answerSchema } from "@/lib/validation";

function normalize(question: string) {
  return question
    .toLowerCase()
    .replace(/[^a-z0-9\s]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

export function QuestionInbox({
  userId,
  questions,
}: {
  userId: string;
  questions: Array<{ id: string; question: string }>;
}) {
  const router = useRouter();
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);

  async function save(id: string, question: string) {
    const parsed = answerSchema.safeParse({ question, answer: drafts[id] ?? "" });
    if (!parsed.success) {
      setError(parsed.error.issues[0]?.message ?? "Write an answer");
      return;
    }
    const supabase = createClient();
    const saved = await supabase.from("answer_bank").upsert(
      {
        user_id: userId,
        question: parsed.data.question,
        normalized: normalize(parsed.data.question),
        answer: parsed.data.answer,
      },
      { onConflict: "user_id,normalized" },
    );
    if (saved.error) {
      setError(saved.error.message);
      return;
    }
    const updated = await supabase.from("pending_questions").update({ status: "answered" }).eq("id", id);
    if (updated.error) setError(updated.error.message);
    else router.refresh();
  }

  if (questions.length === 0) {
    return <p className="text-sm text-muted-foreground">Nothing waiting. New questions show up when a form asks something your bank does not know.</p>;
  }
  return (
    <ul className="space-y-4">
      {questions.map((item) => (
        <li key={item.id} className="rounded-lg border border-border bg-card p-4">
          <p className="font-medium">{item.question}</p>
          <Textarea
            className="mt-2"
            value={drafts[item.id] ?? ""}
            onChange={(event) => setDrafts({ ...drafts, [item.id]: event.target.value })}
          />
          <Button className="mt-2" size="sm" onClick={() => void save(item.id, item.question)}>
            Save to the bank
          </Button>
        </li>
      ))}
      {error ? <p className="text-sm text-destructive">{error}</p> : null}
    </ul>
  );
}
