import Link from "next/link";

export default function HomePage() {
  return (
    <div className="min-h-screen bg-[#F3F5FC] text-[#111827]">
      <header className="mx-auto flex h-16 max-w-5xl items-center justify-between px-6">
        <p className="text-sm font-extrabold tracking-[0.16em]">JOBPILOT</p>
        <Link href="/login" className="rounded-full bg-[#E53935] px-4 py-2 text-sm font-semibold text-white">
          Sign in
        </Link>
      </header>
      <main className="mx-auto max-w-5xl px-6 py-16">
        <p className="text-sm font-semibold uppercase tracking-[0.16em] text-[#2338A0]">Copilots</p>
        <h1 className="mt-3 max-w-2xl text-5xl font-bold tracking-tight">One agent per role, with facts you can stand behind.</h1>
        <p className="mt-5 max-w-xl text-lg text-[#6B7280]">
          Set a work location, titles, and screening answers once. JobPilot finds public roles, fills the application, and
          either saves it for review or auto-applies inside your daily cap.
        </p>
        <div className="mt-8 flex gap-3">
          <Link href="/login" className="inline-flex h-11 items-center rounded-full bg-[#E53935] px-5 text-sm font-semibold text-white">
            Create a copilot
          </Link>
          <Link href="/login" className="inline-flex h-11 items-center rounded-full border border-[#E53935] bg-white px-5 text-sm font-medium text-[#E53935]">
            Sign in
          </Link>
        </div>
        <ul className="mt-12 grid gap-4 text-sm sm:grid-cols-3">
          <li className="rounded-2xl border border-[#E5E7EB] bg-white p-5 shadow-sm">
            <p className="font-semibold">A copilot per title</p>
            <p className="mt-1 text-[#6B7280]">Data Engineer and Software Engineer can run as separate agents, with their own locations and caps.</p>
          </li>
          <li className="rounded-2xl border border-[#E5E7EB] bg-white p-5 shadow-sm">
            <p className="font-semibold">No invented facts</p>
            <p className="mt-1 text-[#6B7280]">Bullets stay copied from the resume you locked. Drafts that add metrics are rejected.</p>
          </li>
          <li className="rounded-2xl border border-[#E5E7EB] bg-white p-5 shadow-sm">
            <p className="font-semibold">Review or auto-apply</p>
            <p className="mt-1 text-[#6B7280]">Manual review fills the form and stops. Full auto-apply still respects the live-submit switch, captchas, and the daily cap.</p>
          </li>
        </ul>
      </main>
      <footer className="mx-auto max-w-5xl px-6 pb-10 text-sm text-[#6B7280]">
        <Link href="/privacy" className="font-medium text-[#2338A0]">
          Privacy
        </Link>
      </footer>
    </div>
  );
}
