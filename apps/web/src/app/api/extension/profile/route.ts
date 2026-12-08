import { NextResponse } from "next/server";
import { createClient } from "@/lib/supabase/server";

/**
 * Read-only autofill payload for a future browser extension.
 * The extension fills forms in the user's own browser and never sends ATS passwords here.
 */
export async function GET() {
  const supabase = await createClient();
  const { data, error } = await supabase.auth.getUser();
  if (error || !data.user) return NextResponse.json({ error: "Sign in required" }, { status: 401 });
  const [{ data: profile }, { data: facts }, { data: answers }] = await Promise.all([
    supabase.from("profiles").select("full_name, email, phone, location, headline, links").single(),
    supabase
      .from("profile_facts")
      .select("skills, experience, projects, education, locked")
      .eq("locked", true)
      .order("locked_at", { ascending: false })
      .limit(1)
      .maybeSingle(),
    supabase.from("answer_bank").select("question, answer, tags"),
  ]);
  return NextResponse.json({
    phase: 2,
    note: "Autofill runs in the signed-in browser. The server does not accept employer passwords.",
    profile,
    facts,
    answers: answers ?? [],
  });
}
