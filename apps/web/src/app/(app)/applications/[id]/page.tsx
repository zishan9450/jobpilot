import Link from "next/link";
import { notFound } from "next/navigation";
import { ApplicationReview } from "@/components/application-review";
import { Badge } from "@/components/ui/badge";
import { STATUS_LABEL } from "@/lib/statuses";
import { withUser } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

export default async function ApplicationPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const { result } = await withUser((supabase) =>
    Promise.all([
      supabase
        .from("applications")
        .select("id, status, company, title, url, ats, notes, resume_md, cover_note, validation_ok, violations, used_fallback, review, apply_result")
        .eq("id", id)
        .maybeSingle(),
      supabase
        .from("application_events")
        .select("id, from_status, to_status, actor, created_at")
        .eq("application_id", id)
        .order("created_at", { ascending: false }),
    ]),
  );
  const [{ data }, { data: events }] = result;
  if (!data) notFound();
  return (
    <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_16rem]">
      <div>
        <Link href="/applications" className="text-sm text-[#6B7280]">
          Back to applications
        </Link>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <h1 className="font-bold tracking-tight text-4xl">{data.title}</h1>
          <Badge>{STATUS_LABEL[data.status] ?? data.status}</Badge>
        </div>
        <p className="mt-1 text-sm text-muted-foreground">
          {data.company}
          {data.ats ? ` · ${data.ats}` : ""}
        </p>
        <div className="mt-6">
          <ApplicationReview application={data} />
        </div>
      </div>
      <aside>
        <h2 className="font-bold tracking-tight text-xl">History</h2>
        <ol className="mt-3 space-y-3 text-sm">
          {(events ?? []).map((event) => (
            <li key={event.id}>
              <p>
                {event.from_status ? `${event.from_status} → ` : ""}
                {event.to_status}
              </p>
              <p className="text-xs text-muted-foreground">
                {event.actor} · {new Date(event.created_at).toLocaleString()}
              </p>
            </li>
          ))}
        </ol>
      </aside>
    </div>
  );
}
