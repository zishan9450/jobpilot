import { createServerClient } from "@supabase/ssr";
import type { User } from "@supabase/supabase-js";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { cache } from "react";

export function supabaseConfigured() {
  return Boolean(process.env.NEXT_PUBLIC_SUPABASE_URL && process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY);
}

export const createClient = cache(async () => {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  if (!url || !key) {
    throw new Error("Supabase environment is not configured");
  }
  const cookieStore = await cookies();
  return createServerClient(url, key, {
    cookies: {
      getAll() {
        return cookieStore.getAll();
      },
      setAll(cookiesToSet: { name: string; value: string; options?: Parameters<typeof cookieStore.set>[2] }[]) {
        try {
          cookiesToSet.forEach(({ name, value, options }) => cookieStore.set(name, value, options));
        } catch {
          // Server Components cannot set cookies. The proxy refreshes the session.
        }
      },
    },
  });
});

type ServerClient = Awaited<ReturnType<typeof createClient>>;

const readUser = cache(async () => {
  const supabase = await createClient();
  const auth = await supabase.auth.getUser();
  return auth;
});

function userOrRedirect(auth: Awaited<ReturnType<typeof readUser>>): User {
  if (auth.error || !auth.data.user) redirect("/login");
  return auth.data.user;
}

export const requireUser = cache(async () => {
  const supabase = await createClient();
  const user = userOrRedirect(await readUser());
  return { supabase, user };
});

/** Run table reads after the auth check. Callers pass Promise.all for independent queries. */
export async function withUser<T>(load: (supabase: ServerClient) => Promise<T>) {
  const { supabase, user } = await requireUser();
  return { supabase, user, result: await load(supabase) };
}
