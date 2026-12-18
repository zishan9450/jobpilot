"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { createClient } from "@/lib/supabase/client";
import { enqueueWork } from "@/lib/enqueue";
import {
  bankKey,
  decodeChoices,
  encodeChoices,
  groupPending,
  normalizeQuestion,
  placesFor,
  type PendingRow,
  type QuestionGroup,
} from "@/lib/questions";
import { minuteKey } from "@/lib/utils";
import { answerSchema } from "@/lib/validation";

export function QuestionInbox({ userId, questions }: { userId: string; questions: PendingRow[] }) {
  const router = useRouter();
  const groups = groupPending(questions);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [picked, setPicked] = useState<Record<string, string[]>>({});
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState<string | null>(null);

  function answerFor(group: QuestionGroup) {
    if (group.options.length > 0 && group.multi) return encodeChoices(picked[group.key] ?? []);
    if (group.options.length > 0) return drafts[group.key] ?? "";
    if (isCheckbox(group)) return drafts[group.key] === "Yes" ? "Yes" : "";
    return drafts[group.key] ?? "";
  }

  async function save(group: QuestionGroup) {
    const answer = answerFor(group);
    if (group.multi && group.options.length > 0 && decodeChoices(answer)?.length === 0) {
      setError("Select at least one option");
      return;
    }
    const parsed = answerSchema.safeParse({ question: group.question, answer });
    if (!parsed.success) {
      setError(parsed.error.issues[0]?.message ?? "Write an answer");
      return;
    }
    setSaving(group.key);
    setError(null);
    const supabase = createClient();
    const tags = group.companySpecific && group.company ? [`company:${group.company}`] : [];
    const saved = await supabase.from("answer_bank").upsert(
      {
        user_id: userId,
        question: parsed.data.question,
        normalized: bankKey(parsed.data.question, group.company, group.companySpecific),
        answer: parsed.data.answer,
        tags,
      },
      { onConflict: "user_id,normalized" },
    );
    if (saved.error) {
      setSaving(null);
      setError(saved.error.message);
      return;
    }
    const ids = group.rows.map((item) => item.id);
    const updated = await supabase.from("pending_questions").update({ status: "answered" }).in("id", ids);
    if (updated.error) {
      setSaving(null);
      setError(updated.error.message);
      return;
    }
    const applicationIds = [...new Set(group.rows.map((item) => item.applicationId).filter((id): id is string => Boolean(id)))];
    const questionKey = normalizeQuestion(group.question).replace(/[^a-z0-9]+/g, "-").slice(0, 40);
    try {
      await Promise.all(
        applicationIds.map((applicationId) =>
          enqueueWork(
            "replan_application",
            { application_id: applicationId },
            minuteKey(`replan.${questionKey || "question"}`, applicationId),
          ),
        ),
      );
    } catch (err) {
      const detail = err instanceof Error ? err.message : "the queue rejected the job";
      setError(`Your answer was saved. The applications were not all replanned yet: ${detail}`);
      setSaving(null);
      router.refresh();
      return;
    }
    setSaving(null);
    router.refresh();
  }

  if (groups.length === 0) {
    return (
      <div className="space-y-2">
        <p className="text-sm text-muted-foreground">
          Nothing waiting. New questions show up when a form asks something your bank does not know.
        </p>
        {error ? <p className="text-sm text-destructive">{error}</p> : null}
      </div>
    );
  }
  return (
    <ul className="space-y-4">
      {groups.map((group) => {
        const places = placesFor(group);
        return (
          <li key={group.key} className="rounded-2xl border border-[#E5E7EB] bg-white p-4 shadow-sm">
            {group.context ? (
              <p className="text-sm text-muted-foreground">Follow-up to: {group.context}</p>
            ) : null}
            <p className={group.context ? "mt-1 font-medium" : "font-medium"}>{group.question}</p>
            {places.length > 0 ? (
              <p className="mt-1 text-sm text-muted-foreground">
                {places.length === 1 ? "Asked by " : `Asked by ${places.length} roles: `}
                {places.join(" · ")}
              </p>
            ) : null}
            <AnswerControl
              group={group}
              draft={drafts[group.key] ?? ""}
              selected={picked[group.key] ?? []}
              onDraft={(value) => setDrafts({ ...drafts, [group.key]: value })}
              onSelected={(values) => setPicked({ ...picked, [group.key]: values })}
            />
            <Button className="mt-3" size="sm" disabled={saving === group.key} onClick={() => void save(group)}>
              {saving === group.key ? "Saving" : group.rows.length > 1 ? "Save for all of these" : "Save to the bank"}
            </Button>
          </li>
        );
      })}
      {error ? <p className="text-sm text-destructive">{error}</p> : null}
    </ul>
  );
}

function isCheckbox(group: QuestionGroup) {
  return group.options.length === 0 && group.kind.toLowerCase() === "checkbox";
}

function AnswerControl({
  group,
  draft,
  selected,
  onDraft,
  onSelected,
}: {
  group: QuestionGroup;
  draft: string;
  selected: string[];
  onDraft: (value: string) => void;
  onSelected: (values: string[]) => void;
}) {
  if (group.options.length > 0 && group.multi) {
    return (
      <fieldset className="mt-3 space-y-2">
        <legend className="sr-only">{group.question}</legend>
        {group.options.map((option) => {
          const checked = selected.includes(option);
          return (
            <label key={option} className="flex items-start gap-2 text-sm">
              <input
                type="checkbox"
                className="mt-1"
                checked={checked}
                onChange={(event) => {
                  const next = event.target.checked
                    ? [...selected, option]
                    : selected.filter((item) => item !== option);
                  onSelected(next);
                }}
              />
              <span>{option}</span>
            </label>
          );
        })}
      </fieldset>
    );
  }
  if (group.options.length > 0) {
    return (
      <fieldset className="mt-3 space-y-2">
        <legend className="sr-only">{group.question}</legend>
        {group.options.map((option) => (
          <label key={option} className="flex items-start gap-2 text-sm">
            <input
              type="radio"
              name={group.key}
              className="mt-1"
              checked={draft === option}
              onChange={() => onDraft(option)}
            />
            <span>{option}</span>
          </label>
        ))}
      </fieldset>
    );
  }
  if (isCheckbox(group)) {
    return (
      <label className="mt-3 flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={draft === "Yes"}
          onChange={(event) => onDraft(event.target.checked ? "Yes" : "")}
        />
        Yes
      </label>
    );
  }
  return (
    <Textarea className="mt-3" value={draft} onChange={(event) => onDraft(event.target.value)} />
  );
}
