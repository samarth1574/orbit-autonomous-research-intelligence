import { z } from "zod";

import { researchModeSchema, type CreateTaskRequest } from "@/lib/api/schemas";
import { MAX_DOCUMENT_IDS, OBJECTIVE_MAX_LENGTH, OBJECTIVE_MIN_LENGTH } from "@/lib/modes";

export const newResearchSchema = z.object({
  objective: z
    .string()
    .trim()
    .min(OBJECTIVE_MIN_LENGTH, `Describe the objective in at least ${OBJECTIVE_MIN_LENGTH} characters.`)
    .max(OBJECTIVE_MAX_LENGTH, `Keep the objective to ${OBJECTIVE_MAX_LENGTH.toLocaleString()} characters or fewer.`),
  mode: researchModeSchema,
  sources: z
    .object({ web: z.boolean(), academic: z.boolean(), documents: z.boolean() })
    .refine((sources) => sources.web || sources.academic || sources.documents, { message: "Select at least one source." }),
  document_ids: z.array(z.string()).max(MAX_DOCUMENT_IDS, `Select at most ${MAX_DOCUMENT_IDS} documents.`),
});

export type NewResearchInput = z.input<typeof newResearchSchema>;
export type NewResearchValues = z.output<typeof newResearchSchema>;

export const NEW_RESEARCH_DEFAULTS: NewResearchInput = {
  objective: "",
  mode: "standard",
  sources: { web: true, academic: true, documents: true },
  document_ids: [],
};

export function toCreateTaskRequest(values: NewResearchValues): CreateTaskRequest {
  const request: CreateTaskRequest = { objective: values.objective, mode: values.mode, sources: values.sources };
  if (values.sources.documents && values.document_ids.length > 0) request.document_ids = values.document_ids;
  return request;
}

/** Messages for the API's 422 `issue` codes (details never echo the submitted value). */
export function issueMessage(field: string, issue: string): string {
  if (field === "document_ids" && issue === "unknown_document") {
    return "One of the selected documents is no longer available. Refresh and select again.";
  }
  if (field === "objective") {
    if (issue === "too_short") return `Describe the objective in at least ${OBJECTIVE_MIN_LENGTH} characters.`;
    if (issue === "too_long") return `Keep the objective to ${OBJECTIVE_MAX_LENGTH.toLocaleString()} characters or fewer.`;
  }
  if (field === "sources") return "Select at least one source.";
  return `This value was rejected (${issue.replace(/_/g, " ")}).`;
}
