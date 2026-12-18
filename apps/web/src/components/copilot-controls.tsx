"use client";

import { Check, X } from "lucide-react";
import type { ReactNode } from "react";

export function Toggle({
  checked,
  label,
  onChange,
}: {
  checked: boolean;
  label: string;
  onChange: (value: boolean) => void;
}) {
  return (
    <button type="button" onClick={() => onChange(!checked)} className="inline-flex items-center gap-3 text-left">
      <span className={`relative flex h-7 w-12 items-center rounded-full p-0.5 transition ${checked ? "bg-[#2338A0]" : "bg-slate-200"}`}>
        <span className={`flex h-6 w-6 items-center justify-center rounded-full bg-white shadow transition ${checked ? "translate-x-5" : ""}`}>
          {checked ? <Check className="h-3.5 w-3.5 text-[#2338A0]" /> : null}
        </span>
      </span>
      <span className="text-sm font-medium text-[#111827]">{label}</span>
    </button>
  );
}

export function Pill({
  selected,
  children,
  onClick,
}: {
  selected: boolean;
  children: ReactNode;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`inline-flex items-center gap-2 rounded-full border px-4 py-2 text-sm font-medium transition ${
        selected
          ? "border-[#2338A0] bg-[#2338A0] text-white"
          : "border-[#E5E7EB] bg-white text-[#374151] hover:border-[#2338A0]/40"
      }`}
    >
      {selected ? <Check className="h-3.5 w-3.5" /> : <span className="h-3.5 w-3.5 rounded-full border border-current opacity-60" />}
      {children}
    </button>
  );
}

export function TagInput({
  values,
  placeholder,
  onChange,
  max,
}: {
  values: string[];
  placeholder: string;
  onChange: (values: string[]) => void;
  max?: number;
}) {
  function add(raw: string) {
    const next = raw.trim().replace(/,+$/, "");
    if (!next || values.some((item) => item.toLowerCase() === next.toLowerCase())) return;
    if (max && values.length >= max) return;
    onChange([...values, next]);
  }
  return (
    <label className="flex min-h-12 flex-wrap items-center gap-2 rounded-full border border-[#E5E7EB] bg-white px-3 py-2">
      {values.map((value) => (
        <span key={value} className="inline-flex items-center gap-1 rounded-full bg-[#2338A0] px-3 py-1 text-sm text-white">
          {value}
          <button type="button" aria-label={`Remove ${value}`} onClick={() => onChange(values.filter((item) => item !== value))}>
            <X className="h-3.5 w-3.5" />
          </button>
        </span>
      ))}
      <input
        className="min-w-[8rem] flex-1 bg-transparent text-sm outline-none placeholder:text-[#9CA3AF]"
        placeholder={values.length ? "" : placeholder}
        onKeyDown={(event) => {
          if (event.key === "Enter" || event.key === ",") {
            event.preventDefault();
            add(event.currentTarget.value);
            event.currentTarget.value = "";
          }
          if (event.key === "Backspace" && !event.currentTarget.value && values.length) {
            onChange(values.slice(0, -1));
          }
        }}
        onBlur={(event) => {
          add(event.currentTarget.value);
          event.currentTarget.value = "";
        }}
      />
    </label>
  );
}

export function FieldLabel({ children, hint }: { children: ReactNode; hint?: string }) {
  return (
    <div className="mb-2">
      <h2 className="text-base font-semibold text-[#111827]">{children}</h2>
      {hint ? <p className="mt-1 text-sm text-[#6B7280]">{hint}</p> : null}
    </div>
  );
}
