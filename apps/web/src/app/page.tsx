import Link from "next/link";

export default function HomePage() {
  return (
    <div className="mx-auto flex min-h-screen max-w-3xl flex-col justify-center px-6 py-16">
      <p className="text-sm font-medium uppercase tracking-[0.18em] text-primary">Jobpilot</p>
      <h1 className="mt-3 font-serif text-5xl leading-tight">Apply to fewer jobs, with facts you can stand behind.</h1>
      <p className="mt-5 max-w-xl text-lg text-muted-foreground">
        Upload a resume, lock the experience that is actually yours, and Jobpilot finds public roles, writes a tailored
        packet, and waits for you. Nothing is submitted until you approve it.
      </p>
      <div className="mt-8 flex gap-3">
        <Link href="/login" className="inline-flex h-11 items-center rounded-md bg-primary px-5 text-sm text-primary-foreground">
          Sign in
        </Link>
        <Link href="/login" className="inline-flex h-11 items-center rounded-md border border-border bg-card px-5 text-sm">
          Create an account
        </Link>
      </div>
      <ul className="mt-12 grid gap-4 text-sm sm:grid-cols-3">
        <li className="rounded-lg border border-border bg-card p-4">
          <p className="font-medium">Your rows only</p>
          <p className="mt-1 text-muted-foreground">Each account has its own profile, matches, answers, and tracker.</p>
        </li>
        <li className="rounded-lg border border-border bg-card p-4">
          <p className="font-medium">No invented facts</p>
          <p className="mt-1 text-muted-foreground">Bullets are copied from the profile you locked. Drafts that add metrics are rejected.</p>
        </li>
        <li className="rounded-lg border border-border bg-card p-4">
          <p className="font-medium">You stay in the loop</p>
          <p className="mt-1 text-muted-foreground">A login wall or captcha stops the worker and hands you the link. Passwords are never stored.</p>
        </li>
      </ul>
    </div>
  );
}
