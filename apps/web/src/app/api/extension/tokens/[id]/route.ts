import { NextResponse } from "next/server";
import { createClient } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

export async function DELETE(_request: Request, context: { params: Promise<{ id: string }> }) {
  const { id } = await context.params;
  const supabase = await createClient();
  const { data: auth, error } = await supabase.auth.getUser();
  if (error || !auth.user) return NextResponse.json({ error: "Sign in required" }, { status: 401 });
  const updated = await supabase
    .from("extension_tokens")
    .update({ revoked_at: new Date().toISOString() })
    .eq("id", id)
    .is("revoked_at", null)
    .select("id, revoked_at")
    .maybeSingle();
  if (updated.error) return NextResponse.json({ error: updated.error.message }, { status: 400 });
  if (!updated.data) return NextResponse.json({ error: "Token not found" }, { status: 404 });
  return NextResponse.json({ revoked: true, id: updated.data.id });
}
