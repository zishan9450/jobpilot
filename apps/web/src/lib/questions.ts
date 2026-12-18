export type QuestionDetail = {
  kind: string;
  options: string[];
  multi: boolean;
  context: string | null;
  conditional: boolean;
  company: string;
  title: string;
};

export type PendingRow = {
  id: string;
  question: string;
  applicationId: string | null;
  company: string;
  title: string;
  createdAt: string;
  detail: QuestionDetail;
};

export type QuestionGroup = {
  key: string;
  question: string;
  context: string | null;
  companySpecific: boolean;
  company: string;
  kind: string;
  options: string[];
  multi: boolean;
  conditional: boolean;
  createdAt: string;
  rows: PendingRow[];
};

const COMPANY_SPECIFIC =
  /why (?:do you want to |would you |did you )?(?:work|join|apply)|why (?:this|our) (?:company|team|role|mission|product)|\bwhy us\b|what (?:interests|excites) you|why are you interested|interested in (?:this|our) (?:company|role|team)|\bwork here\b|joining (?:us|our)/i;

export function normalizeQuestion(question: string) {
  const text = question
    .toLowerCase()
    .replace(/[^a-z0-9\s]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  return text.replace(/(?:\s+required|\s+mandatory)$/, "").trim();
}

export function isCompanySpecific(question: string) {
  return COMPANY_SPECIFIC.test(question);
}

export function bankKey(question: string, company: string, companySpecific: boolean) {
  const base = normalizeQuestion(question);
  if (!companySpecific) return base;
  const scoped = normalizeQuestion(company);
  return scoped ? `${base} @ ${scoped}` : base;
}

export function encodeChoices(selected: string[]) {
  return JSON.stringify(selected.map((item) => item.trim()).filter(Boolean));
}

export function decodeChoices(answer: string): string[] | null {
  const text = answer.trim();
  if (!text.startsWith("[")) return null;
  try {
    const parsed = JSON.parse(text) as unknown;
    if (Array.isArray(parsed) && parsed.every((item) => typeof item === "string")) {
      return parsed.map((item) => item.trim()).filter(Boolean);
    }
  } catch {
    return null;
  }
  return null;
}

export function emptyDetail(): QuestionDetail {
  return { kind: "", options: [], multi: false, context: null, conditional: false, company: "", title: "" };
}

export function readDetail(value: unknown): QuestionDetail {
  const detail = emptyDetail();
  if (!value || typeof value !== "object" || Array.isArray(value)) return detail;
  const record = value as Record<string, unknown>;
  if (typeof record.kind === "string") detail.kind = record.kind;
  if (Array.isArray(record.options)) {
    detail.options = record.options.filter((item): item is string => typeof item === "string" && item.trim() !== "");
  }
  detail.multi = record.multi === true;
  if (typeof record.context === "string" && record.context.trim()) detail.context = record.context.trim();
  detail.conditional = record.conditional === true;
  if (typeof record.company === "string") detail.company = record.company.trim();
  if (typeof record.title === "string") detail.title = record.title.trim();
  return detail;
}

function groupKey(row: PendingRow) {
  const base = normalizeQuestion(row.question);
  if (!isCompanySpecific(row.question)) return `shared:${base}`;
  const company = normalizeQuestion(row.company);
  if (!company) return `row:${row.id}`;
  return `company:${company}:${base}`;
}

export function groupPending(rows: PendingRow[]): QuestionGroup[] {
  const ordered = [...rows].sort((left, right) => left.createdAt.localeCompare(right.createdAt) || left.id.localeCompare(right.id));
  const groups = new Map<string, QuestionGroup>();
  for (const row of ordered) {
    const key = groupKey(row);
    const existing = groups.get(key);
    if (!existing) {
      groups.set(key, {
        key,
        question: row.question,
        context: row.detail.context,
        companySpecific: isCompanySpecific(row.question),
        company: row.company,
        kind: row.detail.kind,
        options: [...row.detail.options],
        multi: row.detail.multi,
        conditional: row.detail.conditional,
        createdAt: row.createdAt,
        rows: [row],
      });
      continue;
    }
    existing.rows.push(row);
    if (!existing.options.length && row.detail.options.length) {
      existing.options = [...row.detail.options];
      existing.multi = row.detail.multi;
      existing.kind = row.detail.kind || existing.kind;
    }
    if (!existing.context && row.detail.context) existing.context = row.detail.context;
    if (row.detail.conditional) existing.conditional = true;
    if (row.detail.multi) existing.multi = true;
  }
  return [...groups.values()];
}

export function placesFor(group: QuestionGroup) {
  const seen = new Set<string>();
  const places: string[] = [];
  for (const row of group.rows) {
    const title = row.title.trim();
    const company = row.company.trim();
    const label = title && company ? `${title} at ${company}` : title || company;
    if (!label || seen.has(label)) continue;
    seen.add(label);
    places.push(label);
  }
  return places;
}

type EmbeddedApplication = { company?: string | null; title?: string | null } | null;

function oneApplication(value: unknown): EmbeddedApplication {
  if (Array.isArray(value)) {
    const first = value[0];
    return first && typeof first === "object" ? (first as EmbeddedApplication) : null;
  }
  if (value && typeof value === "object") return value as EmbeddedApplication;
  return null;
}

export function flattenPending(raw: unknown[]): PendingRow[] {
  return raw.flatMap((item) => {
    if (!item || typeof item !== "object") return [];
    const record = item as Record<string, unknown>;
    if (typeof record.id !== "string" || typeof record.question !== "string") return [];
    const detail = readDetail(record.detail);
    const application = oneApplication(record.applications);
    const company = (application?.company || detail.company || "").trim();
    const title = (application?.title || detail.title || "").trim();
    return [
      {
        id: record.id,
        question: record.question,
        applicationId: typeof record.application_id === "string" ? record.application_id : null,
        company,
        title,
        createdAt: typeof record.created_at === "string" ? record.created_at : "",
        detail,
      },
    ];
  });
}
