import Link from "next/link";
import { redirect } from "next/navigation";
import { RunPipeline } from "@/components/run-pipeline";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { STATUS_LABEL } from "@/lib/statuses";
import { withUser } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

export default async function DashboardPage({
  searchParams,
}: {
  searchParams?: Promise<{ tab?: string }>;
}) {
  const tab = (await searchParams)?.tab ?? "overview";
  const period = new Date().toISOString().slice(0, 7);
  const { user, result } = await withUser((supabase) =>
    Promise.all([
      supabase.from("profiles").select("onboarding_step, full_name").single(),
      supabase.from("applications").select("status"),
      supabase
        .from("usage_monthly")
        .select("tokens_in, llm_calls, byo_tokens_in, byo_llm_calls")
        .eq("period", period)
        .maybeSingle(),
      supabase.from("quota_limits").select("monthly_token_cap, monthly_llm_call_cap").maybeSingle(),
      supabase.from("notifications").select("id, kind, payload, created_at, read_at").order("created_at", { ascending: false }).limit(5),
      tab === "submitted"
        ? supabase.from("submit_audit").select("id, company, title, confirmation, outcome, submitted_at").eq("outcome", "submitted").order("submitted_at", { ascending: false }).limit(30)
        : Promise.resolve({ data: [] as { id: string; company: string; title: string; confirmation: string | null; outcome: string; submitted_at: string }[] }),
    ]),
  );
  const [{ data: profile }, { data: applications }, { data: usage }, { data: quota }, { data: notifications }, { data: submitted }] = result;
  if (!profile || profile.onboarding_step !== "done") redirect("/onboarding");
  const counts = new Map<string, number>();
  for (const row of applications ?? []) {
    counts.set(row.status, (counts.get(row.status) ?? 0) + 1);
  }
  const prepared = counts.get("prepared") ?? 0;
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-bold tracking-tight text-4xl">Hello{profile.full_name ? `, ${profile.full_name.split(" ")[0]}` : ""}</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            {prepared > 0 ? `${prepared} prepared application${prepared === 1 ? "" : "s"} waiting for you.` : "No packets waiting."}
          </p>
        </div>
        <RunPipeline userId={user.id} />
      </div>
      <div className="flex gap-2 text-sm">
        <Link href="/dashboard" className={tab === "overview" ? "underline" : "text-muted-foreground"}>
          Overview
        </Link>
        <Link href="/dashboard?tab=submitted" className={tab === "submitted" ? "underline" : "text-muted-foreground"}>
          Submitted
        </Link>
      </div>
      {tab === "submitted" ? (
        <Card>
          <CardHeader>
            <CardTitle>Confirmations</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            {(submitted ?? []).length === 0 ? <p className="text-muted-foreground">Nothing submitted yet.</p> : null}
            {(submitted ?? []).map((row) => (
              <div key={row.id}>
                <p className="font-medium">
                  {row.title} at {row.company}
                </p>
                <p className="text-muted-foreground">
                  {row.outcome} · {row.confirmation || "No confirmation text"}
                </p>
              </div>
            ))}
          </CardContent>
        </Card>
      ) : null}
      <div className="grid gap-3 sm:grid-cols-4">
        {["prepared", "approved", "needs_you", "submitted"].map((status) => (
          <Card key={status}>
            <CardHeader>
              <CardTitle className="text-base text-muted-foreground">{STATUS_LABEL[status]}</CardTitle>
            </CardHeader>
            <CardContent>
              <p className="font-bold tracking-tight text-3xl">{counts.get(status) ?? 0}</p>
            </CardContent>
          </Card>
        ))}
      </div>
      <Card>
        <CardHeader>
          <CardTitle>This month</CardTitle>
        </CardHeader>
        <CardContent className="text-sm text-muted-foreground">
          Estimated tokens {usage?.tokens_in ?? 0} of {quota?.monthly_token_cap ?? 200000}. Your own key {usage?.byo_tokens_in ?? 0} tokens, {usage?.byo_llm_calls ?? 0} calls, not counted against that cap. Model calls {usage?.llm_calls ?? 0} of{" "}
          {quota?.monthly_llm_call_cap ?? 400}. A bring-your-own key does not spend the platform cap.
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Notifications</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2 text-sm">
          {(notifications ?? []).length === 0 ? <p className="text-muted-foreground">None yet.</p> : null}
          {(notifications ?? []).map((item) => (
            <div key={item.id} className="flex items-center justify-between gap-3">
              <span>{item.kind === "matches_ready" ? "Applications are ready to review" : item.kind}</span>
              {item.read_at ? null : <Badge>New</Badge>}
            </div>
          ))}
          {prepared > 0 ? (
            <Link href="/tracker" className="inline-block text-primary underline">
              Open the tracker
            </Link>
          ) : null}
        </CardContent>
      </Card>
    </div>
  );
}
