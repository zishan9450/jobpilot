const FALLBACK = "/dashboard";

function isSameSitePath(value: string): boolean {
  if (!value.startsWith("/") || value.startsWith("//") || value.startsWith("/\\")) return false;
  if (value.includes("\\") || value.includes("\0")) return false;
  if (/[\u0000-\u001F]/.test(value)) return false;
  return true;
}

/** Keep post-login redirects on this site. `next` is a path, never an absolute URL. */
export function safeNextPath(next: string | null | undefined): string {
  if (!next || next.length > 2000) return FALLBACK;
  let decoded = next;
  for (let pass = 0; pass < 2; pass += 1) {
    try {
      const again = decodeURIComponent(decoded);
      if (again === decoded) break;
      decoded = again;
    } catch {
      return FALLBACK;
    }
  }
  if (!isSameSitePath(next) || !isSameSitePath(decoded)) return FALLBACK;
  try {
    const resolved = new URL(decoded, "https://jobpilot.local");
    if (resolved.origin !== "https://jobpilot.local") return FALLBACK;
    const path = `${resolved.pathname}${resolved.search}${resolved.hash}`;
    if (!isSameSitePath(path)) return FALLBACK;
    return path;
  } catch {
    return FALLBACK;
  }
}
