"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { enqueueWork } from "@/lib/enqueue";
import { minuteKey } from "@/lib/utils";

export function RunPipeline({ userId }: { userId: string }) {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function run(rescore: boolean) {
    setPending(true);
    setError(null);
    try {
      await enqueueWork(
        "refresh",
        { rescore },
        minuteKey(rescore ? "rescore" : "refresh", userId),
      );
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start the pipeline");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="flex flex-wrap gap-2">
      <Button onClick={() => void run(false)} disabled={pending}>
        {pending ? "Queued…" : "Find jobs now"}
      </Button>
      <Button variant="outline" onClick={() => void run(true)} disabled={pending}>
        Rescore
      </Button>
      {error ? <p className="mt-2 text-sm text-destructive">{error}</p> : null}
    </div>
  );
}
