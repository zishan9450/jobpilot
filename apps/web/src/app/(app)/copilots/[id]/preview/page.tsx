import { Clock, MapPin } from "lucide-react";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { ActivateCopilot } from "@/components/activate-copilot";
import { JOB_TYPES, draftFromRow, jobTypeOf, previewMatches, type PreviewJob } from "@/lib/copilots";
import { withUser } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

export default async function CopilotPreviewPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const { result } = await withUser((supabase) =>
    Promise.all([
      supabase.from("profiles").select("onboarding_step").single(),
      supabase.from("copilots").select("*").eq("id", id).maybeSingle(),
      supabase
        .from("jobs")
        .select("id, title, company, location, is_remote, description, department, discovered_at, url")
        .order("discovered_at", { ascending: false })
        .limit(300),
    ]),
  );
  const [{ data: profile }, { data: row }, { data: jobs }] = result;
  if (!profile || profile.onboarding_step !== "done") redirect("/onboarding");
  if (!row) notFound();
  const draft = draftFromRow(row);
  const preview = previewMatches((jobs ?? []) as PreviewJob[], draft);

  return (
    <div className="mx-auto max-w-4xl text-center">
      <span className="inline-flex items-center gap-2 rounded-full bg-[#DCFCE7] px-4 py-1 text-sm font-medium text-[#15803D]">
        ✓ Copilot configured
      </span>
      <h1 className="mt-5 text-3xl font-bold tracking-tight sm:text-4xl">
        We found <span className="text-[#2338A0]">{preview.last24h}</span> matching jobs in the last 24h
      </h1>
      <p className="mt-2 text-[#6B7280]">
        {draft.apply_mode === "full_auto"
          ? "Your copilot will auto-apply to the best ones daily"
          : "Your copilot will prepare the best ones for you to review"}
      </p>
      <div className="mt-8 grid gap-4 text-left sm:grid-cols-2">
        {preview.cards.map((job) => (
          <a key={job.id} href={job.url} className="rounded-2xl border border-[#E5E7EB] bg-white p-4 shadow-sm hover:border-[#E53935]/40">
            <p className="font-semibold text-[#E53935]">{job.title}</p>
            <p className="mt-1 text-sm text-[#111827]">{job.company}</p>
            <p className="mt-3 flex flex-wrap gap-3 text-xs text-[#6B7280]">
              <span className="inline-flex items-center gap-1">
                <Clock className="h-3.5 w-3.5" /> {JOB_TYPES.find((item) => item.id === jobTypeOf(job.title, job.description))?.label ?? "Fulltime"}
              </span>
              <span className="inline-flex items-center gap-1">
                <MapPin className="h-3.5 w-3.5" /> {job.is_remote ? "Remote" : job.location || "Location open"}
              </span>
            </p>
          </a>
        ))}
      </div>
      {preview.cards.length === 0 ? (
        <p className="mt-8 rounded-2xl border border-[#E5E7EB] bg-white p-8 text-sm text-[#6B7280]">
          No stored jobs match these filters yet. Activate the copilot and it will keep checking new postings.
        </p>
      ) : null}
      {preview.more > 0 ? <p className="mt-6 text-sm font-medium">+ {preview.more} more matches ready to apply</p> : null}
      <div className="mt-8">
        <ActivateCopilot id={id} />
      </div>
      <Link href={`/copilots/${id}/edit`} className="mt-5 inline-block text-sm font-medium text-[#111827]">
        ← Back to Configuration
      </Link>
    </div>
  );
}
