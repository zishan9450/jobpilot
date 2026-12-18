"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { enqueueWork } from "@/lib/enqueue";
import { canApprove, canSubmit, dryRunHeadline, manualNextStep } from "@/lib/statuses";
import { createClient } from "@/lib/supabase/client";
import { minuteKey } from "@/lib/utils";

type Field = {
  label?: string;
  action?: string;
  source?: string;
  value?: string | null;
  confidence?: number | null;
  required?: boolean;
};

function provenance(field: Field): string {
  if (field.source === "llm") {
    const percent = typeof field.confidence === "number" ? ` · ${Math.round(field.confidence * 100)}%` : "";
    return `drafted from your resume${percent}`;
  }
  if (field.source === "standing") return "standing answer";
  if (field.source === "answer_bank") return "answer bank";
  if (field.source === "profile") return "profile";
  return "";
}
type Review = {
  fields?: Field[];
  unknown_questions?: string[];
  screenshot_jpeg?: string;
  prompt_injection?: string;
  form_source?: string;
  hold_reason?: string;
  confirmation?: string;
};

export function ApplicationReview({
  application,
}: {
  application: {
    id: string;
    status: string;
    validation_ok: boolean | null;
    ats: string | null;
    cover_note: string | null;
    notes: string | null;
    resume_md: string | null;
    used_fallback: boolean | null;
    violations: Array<{ kind?: string; text?: string }> | null;
    review: Review | null;
    apply_result: {
      submitted?: boolean;
      status?: string;
      blocked_reason?: string | null;
      hold_reason?: string | null;
      url?: string;
    } | null;
    url: string;
  };
}) {
  const router = useRouter();
  const [cover, setCover] = useState(application.cover_note ?? "");
  const [notes, setNotes] = useState(application.notes ?? "");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  useEffect(() => {
    const timer = setInterval(() => router.refresh(), 5000);
    return () => clearInterval(timer);
  }, [router]);

  async function saveCover() {
    setPending(true);
    setError(null);
    const supabase = createClient();
    const { error: updateError } = await supabase
      .from("applications")
      .update({ cover_note: cover, notes })
      .eq("id", application.id);
    if (updateError) {
      setError(updateError.message);
      setPending(false);
      return;
    }
    try {
      await enqueueWork("revalidate_application", { application_id: application.id }, minuteKey("revalidate", application.id));
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not re-check the cover note");
    } finally {
      setPending(false);
    }
  }

  async function act(mode: "dry-run" | "submit" | "reject") {
    setPending(true);
    setError(null);
    try {
      const supabase = createClient();
      if (mode === "reject") {
        const { error: updateError } = await supabase.from("applications").update({ status: "rejected", notes }).eq("id", application.id);
        if (updateError) throw new Error(updateError.message);
      } else {
        if (mode === "submit" && confirm !== "SUBMIT") throw new Error("Type SUBMIT to send the application");
        const key = mode === "submit" ? `apply:${application.id}:submit` : minuteKey("apply", `${application.id}:${mode}`);
        await enqueueWork("apply", { application_id: application.id, mode, source: "manual" }, key);
      }
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update the application");
    } finally {
      setPending(false);
    }
  }

  const gate = { status: application.status, validation_ok: application.validation_ok, ats: application.ats };
  const hold = application.review?.hold_reason || application.apply_result?.hold_reason || "";
  const headline = dryRunHeadline(
    application.apply_result || hold
      ? { ...(application.apply_result ?? {}), hold_reason: hold || application.apply_result?.hold_reason }
      : null,
  );
  return (
    <div className="space-y-4">
      <p className="text-sm">{hold && headline === hold ? `Why not submitted: ${headline}` : headline}</p>
      {application.status === "manual" && headline !== hold ? <p className="text-sm">{manualNextStep()}</p> : null}
      {application.review?.confirmation ? <p className="text-sm">Confirmation: {application.review.confirmation}</p> : null}
      {application.used_fallback ? <p className="text-sm text-muted-foreground">The summary and cover note fell back to the locked template.</p> : null}
      {(application.violations ?? []).length > 0 ? (
        <ul className="text-sm text-destructive">
          {(application.violations ?? []).map((item, index) => (
            <li key={index}>
              {item.kind}: {item.text}
            </li>
          ))}
        </ul>
      ) : null}
      <div>
        <p className="text-sm font-medium">Tailored resume</p>
        <pre className="mt-2 overflow-auto whitespace-pre-wrap rounded-lg border border-border bg-card p-4 text-sm">{application.resume_md || "No resume yet."}</pre>
      </div>
      <div>
        <p className="text-sm font-medium">Cover note</p>
        <Textarea className="mt-2" value={cover} onChange={(event) => setCover(event.target.value)} />
        <Button className="mt-2" variant="outline" size="sm" disabled={pending} onClick={() => void saveCover()}>
          Save and re-check
        </Button>
      </div>
      {application.review?.prompt_injection ? (
        <p className="text-sm text-destructive">{application.review.prompt_injection}</p>
      ) : null}
      {application.review?.screenshot_jpeg ? (
        // Data URL produced by the worker. next/image does not optimize these.
        // eslint-disable-next-line @next/next/no-img-element
        <img
          alt="Rendered application form"
          className="max-h-80 rounded-lg border border-border"
          src={`data:image/jpeg;base64,${application.review.screenshot_jpeg}`}
        />
      ) : null}
      <div>
        <p className="text-sm font-medium">Answers</p>
        <ul className="mt-2 divide-y divide-border rounded-lg border border-border bg-card text-sm">
          {(application.review?.fields ?? [])
            .filter((field) =>
              field.action === "fill" ||
              field.action === "select" ||
              field.action === "check" ||
              field.action === "queue" ||
              field.action === "review" ||
              field.action === "upload",
            )
            .map((field, index) => (
              <li key={index} className="px-3 py-2">
                <span className="block text-muted-foreground">
                  {field.label} {field.action === "review" ? "· needs you" : ""}
                </span>
                <span className={field.source === "llm" ? "font-medium" : undefined}>
                  {field.source === "llm"
                    ? field.value || "Draft withheld"
                    : field.action === "review"
                      ? "Left for you. Not guessed."
                      : field.value || "Needs an answer"}
                </span>
                {provenance(field) ? <span className="block text-xs text-muted-foreground">{provenance(field)}</span> : null}
              </li>
            ))}
        </ul>
      </div>
      <div>
        <p className="text-sm font-medium">Notes</p>
        <Textarea className="mt-2" value={notes} onChange={(event) => setNotes(event.target.value)} />
      </div>
      <div className="flex flex-wrap gap-2">
        <Button disabled={pending || !canApprove(gate)} onClick={() => void act("dry-run")}>
          Run dry run
        </Button>
        <Button
          variant="outline"
          disabled={pending || !canApprove(gate)}
          onClick={async () => {
            setPending(true);
            const supabase = createClient();
            const { error: updateError } = await supabase.from("applications").update({ status: "approved" }).eq("id", application.id);
            setPending(false);
            if (updateError) setError(updateError.message);
            else router.refresh();
          }}
        >
          Approve
        </Button>
        <Button variant="outline" disabled={pending} onClick={() => void act("reject")}>
          Reject
        </Button>
      </div>
      <p className="text-sm text-muted-foreground">A dry run fills the review and does not approve or submit.</p>
      {canSubmit(gate) ? (
        <div className="rounded-lg border border-border bg-card p-4">
          <p className="text-sm">Type SUBMIT to ask the worker to send this on {application.ats}. A login wall stops it and leaves you the link.</p>
          <input
            className="mt-2 h-10 rounded-md border border-input bg-background px-3 text-sm"
            value={confirm}
            onChange={(event) => setConfirm(event.target.value)}
            placeholder="SUBMIT"
          />
          <Button className="ml-2" variant="destructive" disabled={pending} onClick={() => void act("submit")}>
            Submit
          </Button>
        </div>
      ) : null}
      {application.url ? (
        <a className="inline-block text-sm text-primary underline" href={application.url}>
          Open the posting
        </a>
      ) : null}
      {error ? <p className="text-sm text-destructive">{error}</p> : null}
    </div>
  );
}
