import { emptyWithCors, jsonWithCors, resolveExtensionAuth } from "@/lib/extension-auth";

export const dynamic = "force-dynamic";

export async function OPTIONS(request: Request) {
  return emptyWithCors(request);
}

export async function POST(request: Request, context: { params: Promise<{ id: string }> }) {
  const { id } = await context.params;
  const auth = await resolveExtensionAuth(request);
  if ("error" in auth) return jsonWithCors(request, { error: auth.error }, auth.status);
  const body = (await request.json().catch(() => null)) as
    | { outcome?: string; note?: string; confirmation_url?: string }
    | null;
  const outcome = body?.outcome;
  if (outcome !== "submitted" && outcome !== "skipped") {
    return jsonWithCors(request, { error: "outcome must be submitted or skipped" }, 400);
  }
  const { data, error } = await auth.supabase.rpc("complete_quick_finish", {
    p_application_id: id,
    p_outcome: outcome,
    p_note: body?.note ?? "",
    p_confirmation_url: body?.confirmation_url ?? "",
    p_token_hash: auth.tokenHash,
  });
  if (error) {
    const status = error.message.includes("not found") ? 404 : error.message.includes("not authenticated") ? 401 : 400;
    return jsonWithCors(request, { error: error.message }, status);
  }
  return jsonWithCors(request, data);
}
