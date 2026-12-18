import { redirect } from "next/navigation";
import { AnswerEditor } from "@/components/answer-editor";
import { withUser } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

export default async function AnswersPage() {
  const { user, result } = await withUser((supabase) =>
    Promise.all([
      supabase.from("profiles").select("onboarding_step").single(),
      supabase.from("answer_bank").select("id, question, answer").order("updated_at", { ascending: false }),
    ]),
  );
  const [{ data: profile }, { data }] = result;
  if (profile?.onboarding_step !== "done") redirect("/onboarding");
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
