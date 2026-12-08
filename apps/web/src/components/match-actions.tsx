"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { enqueueWork } from "@/lib/enqueue";
import { createClient } from "@/lib/supabase/client";

export function MatchActions({ jobId }: { jobId: string }) {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function prepare() {
    setPending(true);
    setError(null);
    try {
      await enqueueWork("prepare_application", { job_id: jobId }, `prepare:${jobId}`);
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not prepare");
    } finally {
      setPending(false);
    }
  }

  async function dismiss() {
    setPending(true);
    setError(null);
    const supabase = createClient();
    const { error: rpcError } = await supabase.rpc("dismiss_match", { p_job_id: jobId });
    setPending(false);
    if (rpcError) setError(rpcError.message);
    else router.refresh();
  }

  return (
    <div className="flex flex-col items-end gap-2">
      <div className="flex gap-2">
        <Button size="sm" disabled={pending} onClick={() => void prepare()}>
          Prepare
        </Button>
        <Button size="sm" variant="outline" disabled={pending} onClick={() => void dismiss()}>
          Dismiss
        </Button>
      </div>
      {error ? <p className="text-xs text-destructive">{error}</p> : null}
    </div>
  );
}
