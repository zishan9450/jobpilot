import { NextResponse } from "next/server";
import { createClient } from "@/lib/supabase/server";

export async function DELETE() {
  const supabase = await createClient();
  const { data, error } = await supabase.auth.getUser();
  if (error || !data.user) return NextResponse.json({ error: "Sign in required" }, { status: 401 });
  const removed = await supabase.rpc("delete_my_account");
  if (removed.error) return NextResponse.json({ error: removed.error.message }, { status: 400 });
  await supabase.auth.signOut();
  return NextResponse.json({ deleted: true });
}
