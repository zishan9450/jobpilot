import { emptyWithCors, jsonWithCors, resolveExtensionAuth } from "@/lib/extension-auth";

export const dynamic = "force-dynamic";

export async function OPTIONS(request: Request) {
  return emptyWithCors(request);
}

export async function GET(request: Request, context: { params: Promise<{ id: string }> }) {
  const { id } = await context.params;
  const auth = await resolveExtensionAuth(request);
  if ("error" in auth) return jsonWithCors(request, { error: auth.error }, auth.status);
  const { data, error } = await auth.supabase.rpc("extension_payload", {
    p_application_id: id,
    p_token_hash: auth.tokenHash,
  });
  if (error) {
    const status = error.message.includes("not found") ? 404 : error.message.includes("not authenticated") ? 401 : 400;
    return jsonWithCors(request, { error: error.message }, status);
  }
  return jsonWithCors(request, data);
}
