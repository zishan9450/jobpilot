import { describe, expect, it } from "vitest";
import {
  bankKey,
  decodeChoices,
  encodeChoices,
  flattenPending,
  groupPending,
  isCompanySpecific,
  normalizeQuestion,
  placesFor,
  type PendingRow,
} from "./questions";

function row(partial: Partial<PendingRow> & Pick<PendingRow, "id" | "question">): PendingRow {
  return {
    applicationId: partial.applicationId ?? partial.id,
    company: partial.company ?? "Databricks",
    title: partial.title ?? "Data Engineer",
    createdAt: partial.createdAt ?? "2026-12-18T00:00:00Z",
    detail: partial.detail ?? {
      kind: "",
      options: [],
      multi: false,
      context: null,
      conditional: false,
      company: "",
      title: "",
    },
    ...partial,
  };
}

describe("normalizeQuestion", () => {
  it("treats punctuation, asterisks, and a trailing required marker as the same question", () => {
    const plain = normalizeQuestion("Are you authorized to work in the US?");
    expect(normalizeQuestion("Are you authorized to work in the US? *")).toBe(plain);
    expect(normalizeQuestion("Are you authorized to work in the US? (required)")).toBe(plain);
    expect(normalizeQuestion("  Are you   authorized to work in the US? ")).toBe(plain);
  });
});

describe("groupPending", () => {
  it("shows one card for the same generic question across companies", () => {
    const groups = groupPending([
      row({ id: "a", question: "Will you now or in the future require sponsorship?", company: "Supabase", title: "Engineer" }),
      row({
        id: "b",
        question: "Will you now or in the future require sponsorship? *",
        company: "Power Digital",
        title: "Analyst",
        createdAt: "2026-12-18T00:01:00Z",
      }),
    ]);
    expect(groups).toHaveLength(1);
    expect(groups[0]?.rows.map((item) => item.id)).toEqual(["a", "b"]);
    expect(placesFor(groups[0]!)).toEqual(["Engineer at Supabase", "Analyst at Power Digital"]);
    expect(bankKey(groups[0]!.question, "", false)).toBe(normalizeQuestion(groups[0]!.question));
  });

  it("keeps why-this-company answers inside one company", () => {
    const question = "Why do you want to work here?";
    const groups = groupPending([
      row({ id: "d1", question, company: "Databricks", title: "SA" }),
      row({ id: "d2", question, company: "Databricks", title: "DE", createdAt: "2026-12-18T00:02:00Z" }),
      row({ id: "a1", question, company: "Anthropic", title: "Research", createdAt: "2026-12-18T00:03:00Z" }),
    ]);
    expect(groups).toHaveLength(2);
    expect(groups[0]?.rows.map((item) => item.id)).toEqual(["d1", "d2"]);
    expect(groups[1]?.company).toBe("Anthropic");
    expect(bankKey(question, "Databricks", true)).not.toBe(bankKey(question, "Anthropic", true));
    expect(isCompanySpecific("Are you authorized to work in India?")).toBe(false);
    expect(isCompanySpecific("Why do you want to work at Anthropic?")).toBe(true);
  });

  it("does not merge a company-specific question when the company is unknown", () => {
    const groups = groupPending([
      row({ id: "x", question: "Why us?", company: "" }),
      row({ id: "y", question: "Why us?", company: "" }),
    ]);
    expect(groups).toHaveLength(2);
  });

  it("keeps checkbox options and the prior question on the grouped follow-up", () => {
    const follow =
      "If you selected a response to the prior question other than 'none of the above,' please confirm whether any of the following also applies to you.";
    const groups = groupPending([
      row({
        id: "prior",
        question: "Which of the following apply to you?",
        createdAt: "2026-12-18T00:00:00Z",
        detail: {
          kind: "multi_value_multi_select",
          options: ["Veteran", "None of the above"],
          multi: true,
          context: null,
          conditional: false,
          company: "Databricks",
          title: "SA",
        },
      }),
      row({
        id: "next",
        question: follow,
        createdAt: "2026-12-18T00:00:01Z",
        detail: {
          kind: "multi_value_multi_select",
          options: ["A", "B"],
          multi: true,
          context: "Which of the following apply to you?",
          conditional: true,
          company: "Databricks",
          title: "SA",
        },
      }),
    ]);
    expect(groups.map((group) => group.question)).toEqual(["Which of the following apply to you?", follow]);
    expect(groups[1]?.context).toBe("Which of the following apply to you?");
    expect(groups[1]?.multi).toBe(true);
    expect(groups[1]?.options).toEqual(["A", "B"]);
    expect(decodeChoices(encodeChoices(["A", "B"]))).toEqual(["A", "B"]);
  });
});

describe("flattenPending", () => {
  it("reads company from the application when detail does not have one", () => {
    const rows = flattenPending([
      {
        id: "q1",
        question: "Phone",
        application_id: "app-1",
        created_at: "2026-12-18T00:00:00Z",
        detail: { kind: "input_text" },
        applications: { company: "Supabase", title: "Support" },
      },
    ]);
    expect(rows[0]?.company).toBe("Supabase");
    expect(rows[0]?.title).toBe("Support");
    expect(rows[0]?.detail.kind).toBe("input_text");
  });
});
