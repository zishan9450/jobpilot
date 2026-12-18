"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { createClient } from "@/lib/supabase/client";

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function sendLink(event: FormEvent) {
    event.preventDefault();
    setPending(true);
    setError(null);
    setMessage(null);
    try {
      const supabase = createClient();
      const { error: authError } = await supabase.auth.signInWithOtp({
        email,
        options: { emailRedirectTo: `${window.location.origin}/auth/callback` },
      });
      if (authError) setError(authError.message);
      else setMessage("Check your email for the sign-in link. Locally, that mail is in the Supabase Inbucket inbox.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start sign-in");
    } finally {
      setPending(false);
    }
  }

  async function google() {
    setError(null);
    try {
      const supabase = createClient();
      const { error: authError } = await supabase.auth.signInWithOAuth({
        provider: "google",
        options: { redirectTo: `${window.location.origin}/auth/callback` },
      });
      if (authError) setError(authError.message);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Google sign-in is not configured");
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-[#F3F5FC] px-6">
      <div className="w-full max-w-md rounded-2xl border border-[#E5E7EB] bg-white p-8 shadow-sm">
        <Link href="/" className="text-sm font-extrabold tracking-[0.16em]">
          JOBPILOT
        </Link>
        <h1 className="mt-6 text-3xl font-bold tracking-tight">Sign in</h1>
        <p className="mt-2 text-sm text-[#6B7280]">
          A magic link creates the account if you are new. Google works after the owner enables that provider.
        </p>
        <form onSubmit={sendLink} className="mt-6 space-y-3">
          <Label htmlFor="email">Email</Label>
          <Input id="email" type="email" required value={email} onChange={(event) => setEmail(event.target.value)} />
          <Button type="submit" disabled={pending} className="w-full">
            {pending ? "Sending…" : "Email me a link"}
          </Button>
        </form>
        <Button type="button" variant="outline" className="mt-3 w-full" onClick={google}>
          Continue with Google
        </Button>
        {message ? <p className="mt-4 text-sm">{message}</p> : null}
        {error ? <p className="mt-4 text-sm text-[#E53935]">{error}</p> : null}
      </div>
    </div>
  );
}
