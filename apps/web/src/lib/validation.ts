import { z } from "zod";

const bullet = z.object({
  id: z.string().optional(),
  text: z.string().trim().min(1).max(500),
});

const role = z.object({
  company: z.string().trim().min(1).max(160),
  title: z.string().trim().min(1).max(160),
  start: z.string().trim().max(40).default(""),
  end: z.string().trim().max(40).default(""),
  location: z.string().trim().max(160).default(""),
  bullets: z.array(bullet).min(1).max(12),
});

export const factsSchema = z.object({
  full_name: z.string().trim().min(1).max(160),
  email: z.string().trim().email().max(200),
  phone: z.string().trim().max(40).default(""),
  location: z.string().trim().max(160).default(""),
  headline: z.string().trim().max(200).default(""),
  skills: z.array(z.string().trim().min(1).max(60)).max(40),
  experience: z.array(role).min(1).max(12),
  projects: z
    .array(
      z.object({
        name: z.string().trim().max(160),
        description: z.string().trim().max(500).default(""),
        bullets: z.array(bullet).max(8).default([]),
      }),
    )
    .max(12)
    .default([]),
  education: z
    .array(
      z.object({
        school: z.string().trim().max(160),
        degree: z.string().trim().max(160).default(""),
        end: z.string().trim().max(40).default(""),
      }),
    )
    .max(8)
    .default([]),
});

export const preferencesSchema = z.object({
  titles: z.array(z.string().trim().min(1).max(80)).min(1).max(12),
  locations: z.array(z.string().trim().min(1).max(80)).max(12).default([]),
  remote: z.enum(["remote", "hybrid", "onsite", "any"]),
  salary_floor: z.number().int().nonnegative().nullable(),
  salary_currency: z.string().trim().min(3).max(8).default("USD"),
  seniority: z.array(z.string().trim().min(1).max(40)).max(8).default([]),
  dealbreakers: z.array(z.string().trim().min(1).max(80)).max(20).default([]),
  include_companies: z.array(z.string().trim().min(1).max(80)).max(30).default([]),
  exclude_companies: z.array(z.string().trim().min(1).max(80)).max(30).default([]),
  daily_application_cap: z.number().int().min(1).max(25),
  auto_apply: z.boolean(),
  auto_submit: z.boolean().default(false),
  auto_submit_min_score: z.number().min(0).max(1).default(0.65),
  auto_submit_strong_only: z.boolean().default(false),
  auto_submit_min_label: z.enum(["strong", "partial"]).default("partial"),
  auto_submit_allow_llm_answers: z.boolean().default(true),
  timezone: z
    .string()
    .trim()
    .regex(/^[A-Za-z0-9_+/.-]{1,64}$/)
    .default("Asia/Kolkata"),
  company_cooldown_days: z.number().int().min(1).max(365).default(30),
  ats_allowlist: z.array(z.enum(["greenhouse", "ashby", "lever"])).default(["greenhouse", "ashby", "lever"]),
  pause_all: z.boolean().default(false),
  max_years_required: z.number().int().min(0).max(40).nullable(),
  min_score: z.number().min(0).max(1),
  prepare_min_score: z.number().min(0).max(1).default(0.5),
  notify_email: z.boolean(),
});

export const answerSchema = z.object({
  question: z.string().trim().min(3).max(400),
  answer: z.string().trim().min(1).max(2000),
});

export const manualApplicationSchema = z.object({
  company: z.string().trim().min(1).max(160),
  title: z.string().trim().min(1).max(160),
  url: z.string().trim().url().max(500).or(z.literal("")),
  notes: z.string().trim().max(2000).default(""),
  status: z.enum(["manual", "submitted", "interviewing", "offer", "rejected"]),
});

export const openAiKeySchema = z.object({
  api_key: z.string().trim().min(12).max(300),
});

export function splitList(value: string) {
  const parts: string[] = [];
  let current = "";
  let depth = 0;
  for (const char of value) {
    if (char === "(") depth += 1;
    else if (char === ")" && depth > 0) depth -= 1;
    else if (char === "," && depth === 0) {
      if (current.trim()) parts.push(current.trim());
      current = "";
      continue;
    }
    current += char;
  }
  if (current.trim()) parts.push(current.trim());
  return parts;
}

const INDIA_HINTS = [
  "india",
  "pune",
  "hyderabad",
  "bengaluru",
  "bangalore",
  "mumbai",
  "bombay",
  "delhi",
  "gurugram",
  "gurgaon",
  "chennai",
  "noida",
  "kolkata",
];

export function defaultCurrency(locationText: string) {
  const folded = locationText.toLowerCase();
  return INDIA_HINTS.some((hint) => folded.includes(hint)) ? "INR" : "USD";
}

export type FactsInput = z.infer<typeof factsSchema>;
export type PreferencesInput = z.infer<typeof preferencesSchema>;
