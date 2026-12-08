"use client";

import { createClient } from "@/lib/supabase/client";

export async function enqueueWork(kind: string, payload: Record<string, unknown>, key: string) {
  const supabase = createClient();
  const { error } = await supabase.rpc("enqueue_work", {
    p_kind: kind,
    p_payload: payload,
    p_idempotency_key: key,
  });
  if (error) throw new Error(error.message);
}
