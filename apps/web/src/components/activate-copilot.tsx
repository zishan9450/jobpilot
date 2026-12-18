"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { enqueueWork } from "@/lib/enqueue";
import { createClient } from "@/lib/supabase/client";
import { minuteKey } from "@/lib/utils";

export function ActivateCopilot({ id }: { id: string }) {
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function activate() {
    setPending(true);
    setError(null);
    try {
      const supabase = createClient();
      const { error: updateError } = await supabase.from("copilots").update({ status: "active" }).eq("id", id);
      if (updateError) throw new Error(updateError.message);
      await enqueueWork("refresh", { rescore: true }, minuteKey("copilot-activate", id));
      router.push("/copilots");
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not activate");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="text-center">
      <button
        type="button"
        disabled={pending}
        onClick={() => void activate()}
        className="rounded-full bg-[#E53935] px-8 py-3 text-sm font-semibold text-white hover:bg-[#C62828] disabled:opacity-60"
      >
        {pending ? "Activating…" : "Activate Copilot →"}
      </button>
      {error ? <p className="mt-3 text-sm text-[#E53935]">{error}</p> : null}
    </div>
  );
}
