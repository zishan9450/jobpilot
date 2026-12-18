export type MatchLevel = "high" | "higher" | "highest";
export type ApplyMode = "manual_review" | "full_auto";
export type SearchMethod = "keywords" | "favorites" | "applied";
export type CopilotStatus = "draft" | "active" | "paused";

export type Screening = {
  phone: string;
  country: string;
  city: string;
  state: string;
  postcode: string;
  current_title: string;
  notice_period: string;
  authorized_countries: string[];
  requires_sponsorship: boolean;
  nationalities: string[];
  current_salary: string;
  expected_salary: string;
  salary_currency: string;
  linkedin_url: string;
  no_linkedin: boolean;
  experience_summary: string;
  additional_answers: Record<string, string>;
};

export type CopilotDraft = {
  id?: string;
  name: string;
  status: CopilotStatus;
  remote_enabled: boolean;
  remote_regions: string[];
  onsite_enabled: boolean;
  onsite_locations: string[];
  job_types: string[];
  search_method: SearchMethod;
  job_titles: string[];
  job_match_enabled: boolean;
  match_level: MatchLevel;
  seniority_levels: string[];
  time_zones: string[];
  include_flexible_timezone: boolean;
  industries: string[];
  languages: string[];
  include_keywords: string[];
  exclude_keywords: string[];
  exclude_companies: string[];
  resume_path: string;
  resume_filename: string;
  cover_letter_mode: "tailored" | "generic";
  cover_letter_path: string;
  screening: Screening;
  apply_mode: ApplyMode;
  writing_style: string;
  daily_application_cap: number;
};

export type PreviewJob = {
  id: string;
  title: string;
  company: string;
  location: string;
  is_remote: boolean | null;
  description: string;
  department: string;
  discovered_at: string;
  url: string;
};

export const JOB_TYPES = [
  { id: "fulltime", label: "Fulltime" },
  { id: "part-time", label: "Part-Time" },
  { id: "contractor", label: "Contractor / Temp" },
  { id: "internship", label: "Internship" },
] as const;

export const SENIORITY = ["Entry Level", "Associate Level", "Mid-to-Senior Level", "Director Level and above"] as const;

export const TIME_ZONES = ["South Asia", "Middle East", "Europe", "Africa", "East Asia", "Americas", "Pacific"] as const;

export const NOTICE_PERIODS = ["Immediately", "in 1 Week", "in 2 Weeks", "in 1 Month", "in 2 Months"] as const;

export const MATCH_STOPS: { id: MatchLevel; label: string; detail: string }[] = [
  { id: "high", label: "High", detail: "Partial match, score 0.55+" },
  { id: "higher", label: "Higher", detail: "Partial match, score 0.65+" },
  { id: "highest", label: "Highest", detail: "Strong match, score 0.75+" },
];

const SIMILAR: Record<string, string[]> = {
  "data engineer": ["Analytics Engineer", "ETL Engineer", "Data Platform Engineer", "Big Data Engineer"],
  "software engineer": ["Software Developer", "Backend Engineer", "Full Stack Engineer", "Full Stack Developer"],
  "data scientist": ["Machine Learning Engineer", "ML Engineer", "Applied Scientist"],
  "product manager": ["Product Owner", "Technical Product Manager"],
  "frontend engineer": ["Front End Engineer", "Frontend Developer", "UI Engineer"],
  "backend engineer": ["Back End Engineer", "Backend Developer"],
  "devops engineer": ["Site Reliability Engineer", "Platform Engineer"],
  "data analyst": ["Business Intelligence Analyst", "BI Analyst"],
};

const ZONES: Record<string, string[]> = {
  "South Asia": ["india", "pune", "bengaluru", "bangalore", "mumbai", "delhi", "hyderabad", "chennai", "kolkata"],
  "Middle East": ["dubai", "uae", "united arab", "saudi", "qatar", "bahrain", "kuwait", "israel", "middle east"],
  Europe: ["london", "berlin", "paris", "amsterdam", "dublin", "europe", "germany", "france", "united kingdom"],
  Americas: ["united states", "usa", "canada", "new york", "san francisco", "austin", "seattle", "toronto"],
  "East Asia": ["singapore", "japan", "tokyo", "china", "hong kong", "korea", "taiwan"],
  Africa: ["africa", "nigeria", "kenya", "south africa", "cairo"],
  Pacific: ["australia", "sydney", "melbourne", "new zealand"],
};

const LEVELS: Record<string, string> = {
  "entry level": "entry",
  entry: "entry",
  junior: "entry",
  "associate level": "associate",
  associate: "associate",
  "mid-to-senior level": "mid",
  "mid-to-senior": "mid",
  senior: "mid",
  "director level and above": "director",
  director: "director",
};

export function emptyScreening(): Screening {
  return {
    phone: "",
    country: "",
    city: "",
    state: "",
    postcode: "",
    current_title: "",
    notice_period: "",
    authorized_countries: [],
    requires_sponsorship: false,
    nationalities: [],
    current_salary: "",
    expected_salary: "",
    salary_currency: "INR",
    linkedin_url: "",
    no_linkedin: false,
    experience_summary: "",
    additional_answers: {},
  };
}

export function emptyDraft(): CopilotDraft {
  return {
    name: "",
    status: "draft",
    remote_enabled: true,
    remote_regions: ["Worldwide"],
    onsite_enabled: true,
    onsite_locations: [],
    job_types: ["fulltime"],
    search_method: "keywords",
    job_titles: [],
    job_match_enabled: true,
    match_level: "high",
    seniority_levels: [],
    time_zones: [],
    include_flexible_timezone: true,
    industries: [],
    languages: [],
    include_keywords: [],
    exclude_keywords: [],
    exclude_companies: [],
    resume_path: "",
    resume_filename: "",
    cover_letter_mode: "tailored",
    cover_letter_path: "",
    screening: emptyScreening(),
    apply_mode: "full_auto",
    writing_style: "",
    daily_application_cap: 20,
  };
}

function list(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.map((item) => String(item).trim()).filter(Boolean);
}

export function draftFromRow(row: Record<string, unknown>): CopilotDraft {
  const screening = (row.screening_overrides && typeof row.screening_overrides === "object"
    ? row.screening_overrides
    : {}) as Partial<Screening>;
  return {
    ...emptyDraft(),
    id: String(row.id ?? ""),
    name: String(row.name ?? ""),
    status: (row.status as CopilotStatus) || "draft",
    remote_enabled: row.remote_enabled !== false,
    remote_regions: list(row.remote_regions),
    onsite_enabled: row.onsite_enabled !== false,
    onsite_locations: list(row.onsite_locations),
    job_types: list(row.job_types).length ? list(row.job_types) : ["fulltime"],
    search_method: (row.search_method as SearchMethod) || "keywords",
    job_titles: list(row.job_titles),
    job_match_enabled: row.job_match_enabled !== false,
    match_level: (row.match_level as MatchLevel) || "high",
    seniority_levels: list(row.seniority_levels),
    time_zones: list(row.time_zones),
    include_flexible_timezone: row.include_flexible_timezone !== false,
    industries: list(row.industries),
    languages: list(row.languages),
    include_keywords: list(row.include_keywords),
    exclude_keywords: list(row.exclude_keywords),
    exclude_companies: list(row.exclude_companies),
    resume_path: String(row.resume_path ?? ""),
    resume_filename: String(row.resume_filename ?? ""),
    cover_letter_mode: row.cover_letter_mode === "generic" ? "generic" : "tailored",
    cover_letter_path: String(row.cover_letter_path ?? ""),
    apply_mode: row.apply_mode === "manual_review" ? "manual_review" : "full_auto",
    writing_style: String(row.writing_style ?? ""),
    daily_application_cap: Number(row.daily_application_cap ?? 20),
    screening: {
      ...emptyScreening(),
      ...screening,
      authorized_countries: list(screening.authorized_countries),
      nationalities: list(screening.nationalities),
      additional_answers:
        screening.additional_answers && typeof screening.additional_answers === "object"
          ? Object.fromEntries(
              Object.entries(screening.additional_answers).map(([key, value]) => [key, String(value)]),
            )
          : {},
      requires_sponsorship: Boolean(screening.requires_sponsorship),
      no_linkedin: Boolean(screening.no_linkedin),
    },
  };
}

export function copilotName(draft: CopilotDraft) {
  const named = draft.name.trim();
  if (named) return named;
  return draft.job_titles[0] ? `${draft.job_titles[0]} Copilot` : "My Copilot";
}

export type StandingView = {
  links?: Record<string, string>;
  notice_period?: string;
  relocate?: Record<string, boolean>;
  pronouns?: string;
  years_experience?: string;
  current_ctc?: string;
  expected_ctc?: string;
  ctc_currency?: string;
  india_authorized?: string;
  other_authorization?: string;
  sponsorship?: string;
  demographic?: Record<string, string>;
  current_company?: string;
  current_title?: string;
  work_from_office_ok?: string;
};

export function fillEmptyScreening(current: Screening, view: StandingView): Screening {
  const countries = [...current.authorized_countries];
  if (!countries.length) {
    if (/^yes$/i.test(view.india_authorized ?? "")) countries.push("India");
    for (const part of (view.other_authorization ?? "").split(",")) {
      const trimmed = part.trim();
      if (trimmed && !countries.some((item) => item.toLowerCase() === trimmed.toLowerCase())) countries.push(trimmed);
    }
  }
  return {
    ...current,
    current_title: current.current_title || view.current_title || "",
    notice_period: current.notice_period || view.notice_period || "",
    linkedin_url: current.linkedin_url || view.links?.linkedin || "",
    current_salary: current.current_salary || view.current_ctc || "",
    expected_salary: current.expected_salary || view.expected_ctc || "",
    salary_currency: current.salary_currency || view.ctc_currency || "INR",
    authorized_countries: countries,
    requires_sponsorship: current.requires_sponsorship || /^yes$/i.test(view.sponsorship ?? ""),
  };
}

/** Keep pronouns, company, and ciphertext fields the worker already stored. */
export function standingPayload(screening: Screening, existing: StandingView, loaded: boolean): StandingView {
  const links = { ...(existing.links ?? {}) };
  if (screening.no_linkedin) delete links.linkedin;
  else if (screening.linkedin_url) links.linkedin = screening.linkedin_url;
  const countries = screening.authorized_countries;
  const india = countries.some((item) => /india/i.test(item))
    ? "yes"
    : countries.length
      ? ""
      : (existing.india_authorized ?? "");
  const other = countries.length
    ? countries.filter((item) => !/india/i.test(item)).join(", ")
    : (existing.other_authorization ?? "");
  return {
    links,
    notice_period: screening.notice_period || existing.notice_period || "",
    relocate: existing.relocate ?? {},
    pronouns: existing.pronouns ?? "",
    years_experience: existing.years_experience ?? "",
    current_ctc: screening.current_salary || existing.current_ctc || "",
    expected_ctc: screening.expected_salary || existing.expected_ctc || "",
    ctc_currency: screening.salary_currency || existing.ctc_currency || "INR",
    india_authorized: india,
    other_authorization: other,
    sponsorship: screening.requires_sponsorship ? "yes" : loaded ? "no" : (existing.sponsorship ?? ""),
    demographic: existing.demographic ?? {},
    current_company: existing.current_company ?? "",
    current_title: screening.current_title || existing.current_title || "",
    work_from_office_ok: existing.work_from_office_ok ?? "",
  };
}

export function toRow(draft: CopilotDraft, userId: string) {
  return {
    user_id: userId,
    name: copilotName(draft),
    status: draft.status,
    remote_enabled: draft.remote_enabled,
    remote_regions: draft.remote_regions,
    onsite_enabled: draft.onsite_enabled,
    onsite_locations: draft.onsite_locations,
    job_types: draft.job_types,
    search_method: draft.search_method,
    job_titles: draft.job_titles.slice(0, 5),
    job_match_enabled: draft.job_match_enabled,
    match_level: draft.match_level,
    seniority_levels: draft.seniority_levels,
    time_zones: draft.time_zones,
    include_flexible_timezone: draft.include_flexible_timezone,
    industries: draft.industries,
    languages: draft.languages,
    include_keywords: draft.include_keywords,
    exclude_keywords: draft.exclude_keywords,
    exclude_companies: draft.exclude_companies,
    resume_path: draft.resume_path || null,
    resume_filename: draft.resume_filename || null,
    cover_letter_mode: draft.cover_letter_mode,
    cover_letter_path: draft.cover_letter_path || null,
    screening_overrides: draft.screening,
    apply_mode: draft.apply_mode,
    writing_style: draft.writing_style,
    daily_application_cap: draft.daily_application_cap,
  };
}

export function similarTitles(titles: string[], limit = 5) {
  const owned = new Set(titles.map((item) => item.toLowerCase()));
  const found: string[] = [];
  for (const title of titles) {
    for (const candidate of SIMILAR[title.toLowerCase().trim()] ?? []) {
      if (owned.has(candidate.toLowerCase()) || found.some((item) => item.toLowerCase() === candidate.toLowerCase())) {
        continue;
      }
      found.push(candidate);
      if (found.length >= limit) return found;
    }
  }
  return found;
}

function tokens(value: string) {
  return value.toLowerCase().match(/[a-z0-9+#]+/g) ?? [];
}

const GENERIC = new Set(["engineer", "developer", "senior", "junior", "data", "software", "the", "and", "of", "level"]);

export function titleFits(targets: string[], jobTitle: string) {
  if (!targets.length) return false;
  const expanded = [...targets, ...similarTitles(targets, 12)];
  const jobTokens = new Set(tokens(jobTitle));
  return expanded.some((target) => {
    const wanted = tokens(target);
    if (!wanted.length) return false;
    const distinctive = wanted.filter((word) => !GENERIC.has(word));
    if (distinctive.length) return distinctive.every((word) => jobTokens.has(word));
    return wanted.every((word) => jobTokens.has(word));
  });
}

export function canonicalJobType(value: string) {
  const text = value.toLowerCase();
  if (text.includes("intern")) return "internship";
  if (text.includes("contract") || text.includes("temp") || text.includes("freelance")) return "contractor";
  if (text.includes("part")) return "part-time";
  return "fulltime";
}

export function jobTypeOf(title: string, description = "") {
  if (/\bintern(ship)?\b/i.test(title)) return "internship";
  const blob = `${title}\n${description}`;
  if (/\b(contract(or)?|freelance|temporary|\btemp\b)\b/i.test(blob)) return "contractor";
  if (/\bpart[- ]?time\b/i.test(blob)) return "part-time";
  return "fulltime";
}

function detectedSeniority(title: string) {
  const found = new Set<string>();
  if (/\b(director|vp|vice president|head of|chief)\b/i.test(title)) found.add("director");
  if (/\b(senior|sr\.?|lead)\b/i.test(title)) found.add("mid");
  if (/\bassociate\b/i.test(title)) found.add("associate");
  if (/\b(junior|jr\.?|entry|graduate|intern)\b/i.test(title)) found.add("entry");
  return found;
}

function inferZones(location: string) {
  const folded = location.toLowerCase();
  const found = new Set<string>();
  for (const [zone, needles] of Object.entries(ZONES)) {
    if (needles.some((needle) => folded.includes(needle))) found.add(zone);
  }
  return found;
}

function openRegion(values: string[]) {
  const blob = values.join(" ").toLowerCase();
  return ["worldwide", "anywhere", "global"].some((token) => blob.includes(token));
}

function placeHit(places: string[], location: string) {
  if (!places.length || openRegion(places)) return true;
  const folded = location.toLowerCase();
  return places.some((place) => {
    const token = place.toLowerCase().trim();
    if (!token) return false;
    if (folded.includes(token)) return true;
    if (token.includes("india") && /\bindia\b/.test(folded)) return true;
    return false;
  });
}

export type FilterResult = { ok: boolean; reasons: string[] };

export function jobMatchesCopilot(draft: CopilotDraft, job: PreviewJob): FilterResult {
  const reasons: string[] = [];
  if (!titleFits(draft.job_titles, job.title)) reasons.push("title");
  const kind = jobTypeOf(job.title, job.description);
  const allowed = new Set((draft.job_types.length ? draft.job_types : ["fulltime"]).map(canonicalJobType));
  if (!allowed.has(kind)) reasons.push("job type");
  const remote = job.is_remote === true || /remote|work from home|\bwfh\b/i.test(job.location);
  const hybrid = /hybrid/i.test(job.location);
  const remoteOk = (remote || hybrid) && draft.remote_enabled && placeHit(draft.remote_regions, job.location);
  const onsiteOk = (!remote || hybrid) && draft.onsite_enabled && placeHit(draft.onsite_locations, job.location);
  if (!remoteOk && !onsiteOk) reasons.push("location");
  const levels = new Set(draft.seniority_levels.map((item) => LEVELS[item.toLowerCase()]).filter(Boolean));
  const found = detectedSeniority(job.title);
  if (levels.size && found.size && ![...found].some((item) => levels.has(item))) reasons.push("seniority");
  if (draft.time_zones.length) {
    const zones = inferZones(job.location);
    const flexible = draft.include_flexible_timezone && ((remote && zones.size === 0) || /any time ?zone|flexible/i.test(`${job.location}\n${job.description}`));
    if (![...zones].some((zone) => draft.time_zones.includes(zone)) && !flexible) reasons.push("time zone");
  }
  const blob = `${job.title}\n${job.company}\n${job.department}\n${job.description}`.toLowerCase();
  if (draft.industries.length && !draft.industries.some((item) => blob.includes(item.toLowerCase()))) reasons.push("industry");
  if (draft.languages.length) {
    const wanted = new Set(draft.languages.map((item) => item.toLowerCase()));
    const mentioned = blob.match(/\b(english|german|french|spanish|hindi|portuguese|dutch|japanese|mandarin|chinese)\b/g) ?? [];
    if (mentioned.length) {
      if (!mentioned.some((item) => wanted.has(item))) reasons.push("language");
    } else if (!wanted.has("english")) reasons.push("language");
  }
  if (draft.include_keywords.length && !draft.include_keywords.some((item) => blob.includes(item.toLowerCase()))) {
    reasons.push("include keywords");
  }
  if (draft.exclude_keywords.some((item) => item && blob.includes(item.toLowerCase()))) reasons.push("exclude keywords");
  const company = job.company.toLowerCase();
  if (draft.exclude_companies.some((item) => item && company.includes(item.toLowerCase()))) reasons.push("excluded company");
  return { ok: reasons.length === 0, reasons };
}

export function passesMatchLevel(level: MatchLevel, enabled: boolean, label: string, score: number) {
  if (!enabled) return label !== "reject" && label !== "filtered";
  const floors: Record<MatchLevel, [string, number]> = {
    high: ["partial", 0.55],
    higher: ["partial", 0.65],
    highest: ["strong", 0.75],
  };
  const rank: Record<string, number> = { filtered: 0, reject: 0, weak: 1, partial: 2, strong: 3 };
  const [minLabel, minScore] = floors[level];
  return score + 1e-9 >= minScore && (rank[label] ?? 0) >= (rank[minLabel] ?? 2);
}

export function previewMatches(jobs: PreviewJob[], draft: CopilotDraft, now = Date.now()) {
  const matched = jobs.filter((job) => jobMatchesCopilot(draft, job).ok);
  const last24h = matched.filter((job) => now - Date.parse(job.discovered_at) <= 24 * 60 * 60 * 1000);
  const cards = (last24h.length ? last24h : matched).slice(0, 6);
  const pool = last24h.length ? last24h.length : matched.length;
  return {
    last24h: last24h.length,
    total: matched.length,
    cards,
    more: Math.max(0, pool - cards.length),
  };
}

export function resumeQuality(input: { chars: number; skills: number; roles: number; mime: string }) {
  const length = input.chars >= 700 || input.roles >= 2 ? "Good" : input.chars >= 250 || input.roles >= 1 ? "Fair" : "Short";
  const content = input.skills >= 5 && input.roles >= 1 ? "Good" : input.skills >= 1 ? "Fair" : "Thin";
  const ats = /pdf/i.test(input.mime) && input.chars >= 400 ? "Good" : /pdf/i.test(input.mime) ? "Fair" : "Check";
  return { length, content, ats };
}

export function modeLabel(mode: ApplyMode) {
  return mode === "full_auto" ? "Full Auto-Apply" : "Auto-Save & Manual Review";
}

export function statusLabel(status: CopilotStatus) {
  if (status === "active") return "Active";
  if (status === "paused") return "Paused";
  return "Draft";
}

export function splitKeywords(value: string) {
  return value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

export function composedLocation(screening: Screening) {
  return [screening.city, screening.state, screening.postcode, screening.country].filter(Boolean).join(", ");
}
