import Link from "next/link";
import { StandingAnswersForm } from "@/components/standing-answers-form";
import { requireUser } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

export default async function StandingAnswersPage() {
  await requireUser();
  return (
    <div className="mx-auto max-w-2xl">
      <h1 className="font-bold tracking-tight text-4xl">My answers</h1>
      <p className="mt-2 text-sm text-muted-foreground">
        These fill application fields for you. CTC, work authorisation, and demographics are encrypted with APP_ENCRYPTION_KEY and are not written to logs or sent to the model. Free-form answers for odd questions stay in the{" "}
        <Link className="underline" href="/answers">
          answer bank
        </Link>
        .
      </p>
      <div className="mt-6">
        <StandingAnswersForm />
      </div>
    </div>
  );
}
