import Link from "next/link";
import { redirect } from "next/navigation";
import { MatchActions } from "@/components/match-actions";
import { Badge } from "@/components/ui/badge";
import { withUser } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

type MatchRow = {
  job_id: string;
  final_score: number;
  label: string;
  reasons: string[] | null;
  dealbreakers: string[] | null;
  status: string;
  jobs: { title: string; company: string; location: string; url: string } | null;
};

export default async function MatchesPage() {
  const { result } = await withUser((supabase) =>
    Promise.all([
      supabase.from("profiles").select("onboarding_step").single(),
      supabase
        .from("user_job_matches")
        .select("job_id, final_score, label, reasons, dealbreakers, status, jobs(title, company, location, url)")
        .eq("status", "matched")
        .order("final_score", { ascending: false })
        .limit(50),
    ]),
  );
  const [{ data: profile }, { data }] = result;
  if (profile?.onboarding_step !== "done") redirect("/onboarding");
  const rows = (data ?? []) as unknown as MatchRow[];
  return (
    <div>
      <h1 className="font-bold tracking-tight text-4xl">Matches</h1>
      <p className="mt-2 max-w-2xl text-sm text-muted-foreground">
        Scores start with a local keyword and embedding check. A model is used only for the shortlist, and only while you are under quota.
      </p>
      <div className="mt-6 space-y-3">
        {rows.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No matches yet. Run “Find jobs now” on the <Link className="underline" href="/dashboard">dashboard</Link>. The worker reads the public Databricks, Wealthfront, and Notion boards.
          </p>
        ) : null}
        {rows.map((row) => (
          <article key={row.job_id} className="flex flex-wrap items-start justify-between gap-4 rounded-lg border border-border bg-card p-4">
            <div>
              <div className="flex items-center gap-2">
                <h2 className="font-medium">{row.jobs?.title ?? row.job_id}</h2>
                <Badge>{row.label}</Badge>
                <span className="text-sm text-muted-foreground">{Number(row.final_score).toFixed(2)}</span>
              </div>
              <p className="text-sm text-muted-foreground">
                {row.jobs?.company} · {row.jobs?.location || "Location not listed"}
              </p>
              <ul className="mt-2 text-sm">
                {(row.reasons ?? []).slice(0, 3).map((reason) => (
                  <li key={reason}>{reason}</li>
                ))}
              </ul>
              {row.jobs?.url ? (
                <a className="mt-2 inline-block text-sm text-primary underline" href={row.jobs.url}>
                  View posting
                </a>
              ) : null}
            </div>
            <MatchActions jobId={row.job_id} />
          </article>
        ))}
      </div>
    </div>
  );
}
