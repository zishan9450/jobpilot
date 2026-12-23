import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "Privacy · JobPilot",
  description: "How JobPilot and the Quick-Finish Chrome extension use your data.",
};

export default function PrivacyPage() {
  return (
    <div className="min-h-screen bg-[#F3F5FC] text-[#111827]">
      <header className="mx-auto flex h-16 max-w-3xl items-center justify-between px-6">
        <Link href="/" className="text-sm font-extrabold tracking-[0.16em]">
          JOBPILOT
        </Link>
        <Link href="/login" className="text-sm font-medium text-[#2338A0]">
          Sign in
        </Link>
      </header>
      <main className="mx-auto max-w-3xl space-y-6 px-6 py-10">
        <div>
          <p className="text-sm font-semibold uppercase tracking-[0.16em] text-[#2338A0]">Privacy</p>
          <h1 className="mt-2 text-4xl font-bold tracking-tight">Privacy policy</h1>
          <p className="mt-3 text-sm text-[#6B7280]">Last updated 23 December 2026</p>
        </div>
        <section className="space-y-3 rounded-2xl border border-[#E5E7EB] bg-white p-6 shadow-sm">
          <h2 className="text-xl font-semibold">What JobPilot is for</h2>
          <p className="text-sm leading-6 text-[#374151]">
            JobPilot helps you find roles, prepare applications from facts you locked, and finish CAPTCHA-held forms in
            your own Chrome. This page covers the website and the Quick-Finish Chrome extension.
          </p>
        </section>
        <section className="space-y-3 rounded-2xl border border-[#E5E7EB] bg-white p-6 shadow-sm">
          <h2 className="text-xl font-semibold">What the extension accesses</h2>
          <ul className="list-disc space-y-2 pl-5 text-sm leading-6 text-[#374151]">
            <li>Your JobPilot queue, profile, standing answers, and tailored resume, using a token you connect while signed in.</li>
            <li>The active application form on Greenhouse, Lever, Ashby, or a tab you explicitly ask it to autofill.</li>
            <li>The JobPilot Quick-Finish page, so the site can detect the extension and complete a one-click connect.</li>
          </ul>
          <p className="text-sm leading-6 text-[#374151]">
            The extension stores the JobPilot app URL and connection token in Chrome local storage on your device. It does
            not read your general browsing history, and it does not run on unrelated websites unless you click Autofill
            Current Tab.
          </p>
        </section>
        <section className="space-y-3 rounded-2xl border border-[#E5E7EB] bg-white p-6 shadow-sm">
          <h2 className="text-xl font-semibold">What JobPilot does not do</h2>
          <ul className="list-disc space-y-2 pl-5 text-sm leading-6 text-[#374151]">
            <li>JobPilot does not sell user data.</li>
            <li>JobPilot does not track general browsing history.</li>
            <li>The extension never bypasses CAPTCHAs and never clicks an employer Submit button.</li>
            <li>JobPilot never submits an application from the extension without you clicking Submit on the employer site.</li>
          </ul>
        </section>
        <section className="space-y-3 rounded-2xl border border-[#E5E7EB] bg-white p-6 shadow-sm">
          <h2 className="text-xl font-semibold">Account data</h2>
          <p className="text-sm leading-6 text-[#374151]">
            Signed-in JobPilot accounts store the profile, preferences, matches, applications, and hashed extension tokens
            needed to run the product. You can revoke extension tokens from Quick-Finish and delete the account from
            Settings.
          </p>
        </section>
        <p className="text-sm text-[#6B7280]">
          Questions about this policy can go to the JobPilot operator who published the Chrome Web Store listing.
        </p>
      </main>
    </div>
  );
}
