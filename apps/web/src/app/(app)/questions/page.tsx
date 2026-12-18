import { redirect } from "next/navigation";
import { QuestionInbox } from "@/components/question-inbox";
import { flattenPending } from "@/lib/questions";
import { requireUser } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

export default async function QuestionsPage() {
  const { supabase, user } = await requireUser();
  const { data: profile } = await supabase.from("profiles").select("onboarding_step").single();
  if (profile?.onboarding_step !== "done") redirect("/onboarding");
  const { data } = await supabase
    .from("pending_questions")
    .select(
      "id, question, application_id, created_at, detail, applications!pending_questions_application_id_fkey(company, title)",
    )
    .eq("status", "pending")
    .order("created_at", { ascending: true });
  return (
    <div className="mx-auto max-w-2xl">
      <h1 className="font-bold tracking-tight text-4xl">Questions for you</h1>
      <p className="mt-2 text-sm text-muted-foreground">
        Answer once. The same question across roles is shown together, and that answer is reused the next time it is asked.
      </p>
      <div className="mt-6">
        <QuestionInbox userId={user.id} questions={flattenPending(data ?? [])} />
      </div>
    </div>
  );
}
