import { emptyWithCors, jsonWithCors, resolveExtensionAuth, rpcArgs } from "@/lib/extension-auth";

export const dynamic = "force-dynamic";

export async function OPTIONS(request: Request) {
  return emptyWithCors(request);
}

export async function GET(request: Request) {
  const auth = await resolveExtensionAuth(request);
  if ("error" in auth) return jsonWithCors(request, { error: auth.error }, auth.status);
  const { data, error } = await auth.supabase.rpc("extension_queue", rpcArgs(auth.tokenHash));
  if (error) return jsonWithCors(request, { error: error.message }, error.message.includes("not authenticated") ? 401 : 400);
  return jsonWithCors(request, data ?? { items: [], counts: { total: 0, captcha: 0, ready: 0, unconfirmed: 0 } });
}
