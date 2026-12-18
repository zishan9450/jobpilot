import { redirect } from "next/navigation";
import { AnswerEditor } from "@/components/answer-editor";
import { requireUser } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

export default async function AnswersPage() {
  const { supabase, user } = await requireUser();
  const { data: profile } = await supabase.from("profiles").select("onboarding_step").single();
  if (profile?.onboarding_step !== "done") redirect("/onboarding");
  const { data } = await supabase.from("answer_bank").select("id, question, answer").order("updated_at", { ascending: false });
  return (
    <div className="mx-auto max-w-2xl">
      <h1 className="font-bold tracking-tight text-4xl">Answer bank</h1>
      <p className="mt-2 text-sm text-muted-foreground">
        Screening questions are filled from this bank. A question that does not match is queued instead of invented.
      </p>
      <div className="mt-6">
        <AnswerEditor userId={user.id} answers={data ?? []} />
      </div>
    </div>
  );
}
