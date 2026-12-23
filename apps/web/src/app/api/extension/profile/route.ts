import { emptyWithCors, jsonWithCors, resolveExtensionAuth } from "@/lib/extension-auth";
import { createClient } from "@/lib/supabase/server";

/**
 * Read-only autofill payload for the Chrome extension.
 * The extension fills forms in the user's own browser and never sends ATS passwords here.
 */
export async function OPTIONS(request: Request) {
  return emptyWithCors(request);
}

export async function GET(request: Request) {
  const auth = await resolveExtensionAuth(request);
  if ("error" in auth) return jsonWithCors(request, { error: auth.error }, auth.status);
  if (auth.tokenHash) {
    const queue = await auth.supabase.rpc("extension_queue", { p_token_hash: auth.tokenHash });
    if (queue.error) return jsonWithCors(request, { error: queue.error.message }, 401);
    return jsonWithCors(request, {
      phase: 2,
      note: "Autofill runs in the signed-in browser. The server does not accept employer passwords.",
      queue: queue.data,
    });
  }
  const supabase = await createClient();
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
  return jsonWithCors(request, {
    phase: 2,
    note: "Autofill runs in the signed-in browser. The server does not accept employer passwords.",
    profile,
    facts,
    answers: answers ?? [],
  });
}
