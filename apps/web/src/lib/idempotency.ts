const USER_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Queue keys are per user. Job ids are shared, so a bare `prepare:${jobId}` collides. */
export function scopeIdempotencyKey(userId: string, key: string): string {
  if (!USER_ID.test(userId)) throw new Error("Not signed in");
  const scoped = key.startsWith(`${userId}:`) ? key : `${userId}:${key}`;
  if (scoped.length > 200 || !/^[A-Za-z0-9:._-]+$/.test(scoped)) {
    throw new Error("invalid idempotency key");
  }
  return scoped;
}
