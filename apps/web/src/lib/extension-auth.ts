import { createHash, randomBytes } from "node:crypto";
import { createClient as createSupabaseClient, type SupabaseClient } from "@supabase/supabase-js";
import { createClient } from "@/lib/supabase/server";

export const EXTENSION_TOKEN_PREFIX = "jp_ext_";

export function hashExtensionToken(token: string): string {
  return createHash("sha256").update(token, "utf8").digest("hex");
}

export function mintExtensionToken(): { token: string; hash: string } {
  const token = `${EXTENSION_TOKEN_PREFIX}${randomBytes(32).toString("hex")}`;
  return { token, hash: hashExtensionToken(token) };
}

export function bearerToken(request: Request): string | null {
  const header = request.headers.get("authorization") ?? "";
  const match = header.match(/^Bearer\s+(\S+)/i);
  return match?.[1] ?? null;
}

export function corsHeaders(request: Request): HeadersInit {
  const origin = request.headers.get("origin") ?? "";
  const allowOrigin = origin.startsWith("chrome-extension://") ? origin : origin || "*";
  return {
    "Access-Control-Allow-Origin": allowOrigin,
    "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
    "Access-Control-Allow-Headers": "Authorization, Content-Type",
    "Access-Control-Max-Age": "86400",
    Vary: "Origin",
  };
}

export function jsonWithCors(request: Request, body: unknown, status = 200): Response {
  return Response.json(body, { status, headers: corsHeaders(request) });
}

export function emptyWithCors(request: Request, status = 204): Response {
  return new Response(null, { status, headers: corsHeaders(request) });
}

export function createAnonClient(): SupabaseClient {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  if (!url || !key) {
    throw new Error("Supabase environment is not configured");
  }
  return createSupabaseClient(url, key, {
    auth: { persistSession: false, autoRefreshToken: false },
  });
}

export type ExtensionAuth = {
  supabase: SupabaseClient;
  tokenHash: string | null;
  userId: string | null;
};

export async function resolveExtensionAuth(request: Request): Promise<ExtensionAuth | { error: string; status: number }> {
  const token = bearerToken(request);
  if (token) {
    if (!token.startsWith(EXTENSION_TOKEN_PREFIX) || token.length < 20) {
      return { error: "Invalid extension token", status: 401 };
    }
    return { supabase: createAnonClient(), tokenHash: hashExtensionToken(token), userId: null };
  }
  const supabase = await createClient();
  const { data, error } = await supabase.auth.getUser();
  if (error || !data.user) return { error: "Sign in required", status: 401 };
  return { supabase, tokenHash: null, userId: data.user.id };
}

export function rpcArgs(tokenHash: string | null): { p_token_hash: string | null } {
  return { p_token_hash: tokenHash };
}
