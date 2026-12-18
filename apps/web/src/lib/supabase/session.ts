/** Next.js segment-cache values that are speculative prefetches, not a click. */
const SPECULATIVE_PREFETCH = new Set(["1", "2", "3"]);

export function isSpeculativePrefetch(input: {
  routerPrefetch: string | null;
  purpose: string | null;
  secPurpose: string | null;
  middlewarePrefetch: string | null;
}) {
  if (input.routerPrefetch && SPECULATIVE_PREFETCH.has(input.routerPrefetch)) return true;
  if (input.purpose === "prefetch" || input.secPurpose === "prefetch") return true;
  return Boolean(input.middlewarePrefetch);
}
