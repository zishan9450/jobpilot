"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { STATUS_LABEL } from "@/lib/statuses";

export type ApplicationCard = {
  id: string;
  company: string;
  title: string;
  url: string;
  status: string;
  notes: string;
  hold: string;
  copilot: string;
};

const FILTERS = ["all", "needs_you", "prepared", "submitted", "rejected"] as const;

export function ApplicationList({ cards }: { cards: ApplicationCard[] }) {
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>("all");
  const visible = useMemo(() => {
    if (filter === "all") return cards;
    if (filter === "submitted") return cards.filter((card) => card.status === "submitted" || card.status === "submit_unconfirmed");
    return cards.filter((card) => card.status === filter);
  }, [cards, filter]);

  return (
    <div>
      <div className="mb-4 flex flex-wrap gap-2">
        {FILTERS.map((item) => (
          <button
            key={item}
            type="button"
            onClick={() => setFilter(item)}
            className={`rounded-full px-3 py-1.5 text-sm ${filter === item ? "bg-[#2338A0] text-white" : "bg-white text-[#374151] border border-[#E5E7EB]"}`}
          >
            {item === "all" ? "All" : STATUS_LABEL[item] ?? item}
          </button>
        ))}
      </div>
      <ul className="space-y-3">
        {visible.map((card) => (
          <li key={card.id} className="rounded-2xl border border-[#E5E7EB] bg-white p-4 shadow-sm">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <Link href={`/applications/${card.id}`} className="font-semibold text-[#E53935]">
                  {card.title || "Untitled role"}
                </Link>
                <p className="text-sm text-[#111827]">{card.company}</p>
                <p className="mt-1 text-xs text-[#6B7280]">{card.copilot ? `Matched by ${card.copilot}` : "No copilot"}</p>
              </div>
              <span className="rounded-full bg-[#EEF1FB] px-2 py-0.5 text-xs font-medium text-[#2338A0]">
                {STATUS_LABEL[card.status] ?? card.status}
              </span>
            </div>
            {card.hold ? <p className="mt-3 text-sm text-[#6B7280]">Hold: {card.hold}</p> : null}
            <div className="mt-3 flex gap-3 text-sm">
              <Link href={`/applications/${card.id}`} className="font-medium text-[#2338A0]">
                Review
              </Link>
              {card.url ? (
                <a href={card.url} className="text-[#6B7280]">
                  Open posting
                </a>
              ) : null}
            </div>
          </li>
        ))}
      </ul>
      {visible.length === 0 ? <p className="mt-6 text-sm text-[#6B7280]">Nothing in this view.</p> : null}
    </div>
  );
}
