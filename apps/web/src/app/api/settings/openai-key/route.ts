import { NextResponse } from "next/server";
import { openAiKeySchema } from "@/lib/validation";
import { createClient } from "@/lib/supabase/server";

async function token() {
  const supabase = await createClient();
  const { data, error } = await supabase.auth.getUser();
  if (error || !data.user) return null;
  const session = await supabase.auth.getSession();
  return session.data.session?.access_token ?? null;
}

function workerUrl() {
  return process.env.WORKER_URL?.replace(/\/$/, "") ?? "";
}

export async function POST(request: Request) {
  const access = await token();
  if (!access) return NextResponse.json({ error: "Sign in required" }, { status: 401 });
  if (!workerUrl()) return NextResponse.json({ error: "WORKER_URL is not set" }, { status: 503 });
  const parsed = openAiKeySchema.safeParse(await request.json().catch(() => null));
  if (!parsed.success) return NextResponse.json({ error: "Invalid key" }, { status: 400 });
  const response = await fetch(`${workerUrl()}/v1/secrets`, {
    method: "POST",
    headers: { Authorization: `Bearer ${access}`, "Content-Type": "application/json" },
    body: JSON.stringify({ api_key: parsed.data.api_key }),
  });
  const body = await response.json().catch(() => ({ error: "Worker did not respond" }));
  return NextResponse.json(body, { status: response.status });
}

export async function DELETE() {
  const access = await token();
  if (!access) return NextResponse.json({ error: "Sign in required" }, { status: 401 });
  if (!workerUrl()) return NextResponse.json({ error: "WORKER_URL is not set" }, { status: 503 });
  const response = await fetch(`${workerUrl()}/v1/secrets`, {
    method: "DELETE",
    headers: { Authorization: `Bearer ${access}` },
  });
  const body = await response.json().catch(() => ({ error: "Worker did not respond" }));
  return NextResponse.json(body, { status: response.status });
}
