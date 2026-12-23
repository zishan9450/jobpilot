import { redirect } from "next/navigation";
import { ExtensionSetup, type TokenRow } from "@/components/extension-setup";
import { QuickFinishQueue } from "@/components/quick-finish-queue";
import { chromeWebStoreUrl } from "@/lib/extension-bridge";
import type { QuickFinishQueue as QueuePayload } from "@/lib/quick-finish";
import { withUser } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

export default async function QuickFinishPage({
  searchParams,
}: {
  searchParams: Promise<{ connect?: string }>;
}) {
  const params = await searchParams;
  const { result } = await withUser((supabase) =>
    Promise.all([
      supabase.from("profiles").select("onboarding_step").single(),
      supabase.rpc("extension_queue"),
      supabase
        .from("extension_tokens")
        .select("id, name, last_used_at, revoked_at, created_at")
        .order("created_at", { ascending: false }),
    ]),
  );
  const [{ data: profile }, queue, tokens] = result;
  if (!profile || profile.onboarding_step !== "done") redirect("/onboarding");
  const payload = (queue.data ?? { items: [], counts: { total: 0, captcha: 0, ready: 0, unconfirmed: 0 } }) as QueuePayload;
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <h1 className="text-3xl font-bold tracking-tight">Quick-Finish Queue</h1>
        <p className="mt-1 text-sm text-[#6B7280]">
          Open a held application in your own Chrome, let the extension fill the form, then clear the CAPTCHA and submit
          yourself.
        </p>
        <p className="mt-2 text-sm text-[#374151]">
          {payload.counts.captcha} CAPTCHA held · {payload.counts.ready} ready · {payload.counts.unconfirmed} unconfirmed
        </p>
      </div>
      <ExtensionSetup
        initialTokens={(tokens.data ?? []) as TokenRow[]}
        connectHint={params.connect === "1"}
        storeUrl={chromeWebStoreUrl()}
      />
      {queue.error ? <p className="text-sm text-[#E53935]">{queue.error.message}</p> : <QuickFinishQueue items={payload.items ?? []} />}
    </div>
  );
}
