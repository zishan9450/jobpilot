"use client";

import { scopeIdempotencyKey } from "@/lib/idempotency";
import { createClient } from "@/lib/supabase/client";

export async function enqueueWork(kind: string, payload: Record<string, unknown>, key: string) {
  const supabase = createClient();
  const { data, error: userError } = await supabase.auth.getUser();
  if (userError || !data.user) throw new Error(userError?.message ?? "Not signed in");
  const { error } = await supabase.rpc("enqueue_work", {
    p_kind: kind,
    p_payload: payload,
    p_idempotency_key: scopeIdempotencyKey(data.user.id, key),
  });
  if (error) throw new Error(error.message);
}

export async function enqueueEvaluations() {
  const supabase = createClient();
  const { error } = await supabase.rpc("enqueue_apply_evaluations");
  if (error) throw new Error(error.message);
}
