import { NextResponse } from "next/server";
import { mintExtensionToken } from "@/lib/extension-auth";
import { createClient } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

export async function GET() {
  const supabase = await createClient();
  const { data: auth, error } = await supabase.auth.getUser();
  if (error || !auth.user) return NextResponse.json({ error: "Sign in required" }, { status: 401 });
  const tokens = await supabase
    .from("extension_tokens")
    .select("id, name, last_used_at, revoked_at, created_at")
    .order("created_at", { ascending: false });
  if (tokens.error) return NextResponse.json({ error: tokens.error.message }, { status: 400 });
  return NextResponse.json({ tokens: tokens.data ?? [] });
}

export async function POST(request: Request) {
  const supabase = await createClient();
  const { data: auth, error } = await supabase.auth.getUser();
  if (error || !auth.user) return NextResponse.json({ error: "Sign in required" }, { status: 401 });
  const body = (await request.json().catch(() => ({}))) as { name?: string };
  const minted = mintExtensionToken();
  const inserted = await supabase
    .from("extension_tokens")
    .insert({
      user_id: auth.user.id,
      name: (body.name || "Chrome extension").slice(0, 80),
      token_hash: minted.hash,
    })
    .select("id, name, created_at")
    .single();
  if (inserted.error) return NextResponse.json({ error: inserted.error.message }, { status: 400 });
  return NextResponse.json({
    token: minted.token,
    record: inserted.data,
    note: "Copy this token now. JobPilot stores only a SHA-256 hash.",
  });
}
