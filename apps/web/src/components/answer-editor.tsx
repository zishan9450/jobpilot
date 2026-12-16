"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { enqueueEvaluations } from "@/lib/enqueue";
import { createClient } from "@/lib/supabase/client";
import { answerSchema } from "@/lib/validation";

function normalize(question: string) {
  return question
    .toLowerCase()
    .replace(/[^a-z0-9\s]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

export function AnswerEditor({
  userId,
  answers,
}: {
  userId: string;
  answers: Array<{ id: string; question: string; answer: string }>;
}) {
  const router = useRouter();
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function add(event: FormEvent) {
    event.preventDefault();
    const parsed = answerSchema.safeParse({ question, answer });
    if (!parsed.success) {
      setError(parsed.error.issues[0]?.message ?? "Check the answer");
      return;
    }
    const supabase = createClient();
    const { error: insertError } = await supabase.from("answer_bank").upsert(
      {
        user_id: userId,
        question: parsed.data.question,
        normalized: normalize(parsed.data.question),
        answer: parsed.data.answer,
      },
      { onConflict: "user_id,normalized" },
    );
    if (insertError) setError(insertError.message);
    else {
      setQuestion("");
      setAnswer("");
      setError(null);
      try {
        await enqueueEvaluations();
      } catch (err) {
        setError(err instanceof Error ? err.message : "Saved, but applications were not rechecked");
      }
      router.refresh();
    }
  }

  async function remove(id: string) {
    const supabase = createClient();
    const { error: deleteError } = await supabase.from("answer_bank").delete().eq("id", id);
    if (deleteError) setError(deleteError.message);
    else {
      try {
        await enqueueEvaluations();
      } catch (err) {
        setError(err instanceof Error ? err.message : "Deleted, but applications were not rechecked");
      }
      router.refresh();
    }
  }

  return (
    <div className="space-y-4">
      <form onSubmit={add} className="space-y-2 rounded-lg border border-border bg-card p-4">
        <Input placeholder="Question" value={question} onChange={(event) => setQuestion(event.target.value)} />
        <Textarea placeholder="Answer you want reused" value={answer} onChange={(event) => setAnswer(event.target.value)} />
        <Button type="submit">Save answer</Button>
      </form>
      {error ? <p className="text-sm text-destructive">{error}</p> : null}
      <ul className="space-y-3">
        {answers.map((item) => (
          <li key={item.id} className="rounded-lg border border-border bg-card p-4 text-sm">
            <p className="font-medium">{item.question}</p>
            <p className="mt-1 whitespace-pre-wrap text-muted-foreground">{item.answer}</p>
            <Button className="mt-2" size="sm" variant="outline" onClick={() => void remove(item.id)}>
              Delete
            </Button>
          </li>
        ))}
      </ul>
    </div>
  );
}
