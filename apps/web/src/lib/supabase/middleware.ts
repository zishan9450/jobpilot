import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";
import { isSpeculativePrefetch } from "@/lib/supabase/session";

function loginRedirect(request: NextRequest) {
  const redirectUrl = request.nextUrl.clone();
  redirectUrl.pathname = "/login";
  return NextResponse.redirect(redirectUrl);
}

export async function updateSession(request: NextRequest) {
  let response = NextResponse.next({ request });
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  if (!url || !key) return response;

  const supabase = createServerClient(url, key, {
    cookies: {
      getAll() {
        return request.cookies.getAll();
      },
      setAll(cookiesToSet: { name: string; value: string; options?: Record<string, unknown> }[]) {
        cookiesToSet.forEach(({ name, value }) => request.cookies.set(name, value));
        response = NextResponse.next({ request });
        cookiesToSet.forEach(({ name, value, options }) => response.cookies.set(name, value, options));
      },
    },
  });

  const path = request.nextUrl.pathname;
  const isPublic =
    path === "/" ||
    path === "/privacy" ||
    path.startsWith("/login") ||
    path.startsWith("/auth") ||
    path.startsWith("/api/extension");
  const speculative = isSpeculativePrefetch({
    routerPrefetch: request.headers.get("next-router-prefetch"),
    purpose: request.headers.get("purpose"),
    secPurpose: request.headers.get("sec-purpose"),
    middlewarePrefetch: request.headers.get("x-middleware-prefetch"),
  });
  // Prefetch runs beside the current page. Skip the auth round trip so it
  // cannot stall the click that follows; that navigation refreshes the session.
  if (speculative) return response;

  try {
    // getSession reads the cookie and refreshes it inside the 90s expiry margin.
    // A fresh access token does not need a round trip to the auth server.
    // Pages still call getUser(), which is the authorization check.
    const { data } = await supabase.auth.getSession();
    const session = data.session;
    if (!session?.access_token) {
      if (!isPublic) return loginRedirect(request);
      return response;
    }
    const expiresAt = session.expires_at ?? 0;
    const fresh = expiresAt * 1000 - Date.now() > 90_000;
    if (fresh) return response;
    const { data: verified } = await supabase.auth.getUser();
    if (!verified.user && !isPublic) return loginRedirect(request);
  } catch {
    if (!isPublic) return loginRedirect(request);
  }
  return response;
}
