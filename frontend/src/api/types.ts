export interface Section { title: string; text: string; source_ref: string }
export interface NormalizedDoc { filename: string; kind: "pptx" | "docx" | "pdf"; sections: Section[] }
export interface RequirementsSummary { title: string; use_case: string; scope: string[]; constraints: string[]; evaluation: string[] }
export interface TemplateSection { title: string; prompt: string }
export interface Template { template_id: string; version: number; name: string; source: "library" | "upload" | "ai"; status: "draft" | "approved"; structure: { sections: TemplateSection[] }; layout_file_ref: string | null; created_at?: string; approved_by?: string | null; approved_at?: string | null }
export interface TemplateSuggestion { template_id: string; version: number; name: string; score: number; rfp_ids: string[] }
export interface TemplateChoices { existing: TemplateSuggestion[]; ai_proposed: Template; upload_prompt: string }
export interface RfpSlide { position: number; title: string; body: string; notes: string; edited?: boolean }
export type RfpStatus = "draft" | "in_review" | "final";
export interface Rfp { rfp_id: string; title: string; use_case: string; status: RfpStatus; created_by: string; created_at?: string; updated_at?: string; submitted_by?: string | null; submitted_at?: string | null; finalized_by?: string | null; finalized_at?: string | null; template_id: string | null; template_version: number | null; slides: RfpSlide[]; final_file_ref: string | null; /** Server revision counter, higher is newer. */ revision?: number }
export interface RfpSummary { rfp_id: string; title: string; use_case: string; status: RfpStatus; created_by: string; created_at: string; updated_at: string; slide_count: number; template_id: string | null; template_version: number | null; template_name: string | null; submitted_by: string | null; submitted_at: string | null; finalized_by: string | null; finalized_at: string | null }
export interface Citation { rfp_id: string; rfp_title: string | null; template_name: string | null; excerpt: string }
export interface SlideCitations { position: number; model_generated: boolean; edited: boolean; citations: Citation[] }
export interface CitationsResult { total_matches: number; slides: SlideCitations[] }
export interface SlidePatch { title?: string; body?: string }
export interface ChatEditResult { slides: RfpSlide[]; reply: string; suggestions: string[] }
export interface DraftRequest { summary: RequirementsSummary; template_id: string; version: number; created_by: string; ai_proposal?: Template; approach?: string }
export interface ApproachSuggestion { steps: string[]; source: string; related_rfp_ids: string[] }
export type ExportFormat = "pptx" | "pdf" | "docx" | "png";

export class ApiError extends Error {
  status: number;
  detail: string;
  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

export interface Api {
  uploadRequirements(file: File): Promise<NormalizedDoc>;
  summarize(doc: NormalizedDoc): Promise<RequirementsSummary>;
  suggestTemplates(summary: RequirementsSummary): Promise<TemplateChoices>;
  suggestApproach(summary: RequirementsSummary): Promise<ApproachSuggestion>;
  createDraft(req: DraftRequest): Promise<Rfp>;
  getRfp(rfpId: string): Promise<Rfp>;
  chat(rfpId: string, instruction: string): Promise<ChatEditResult>;
  getTemplate(templateId: string, version: number): Promise<Template>;
  approveTemplate(templateId: string, version: number, approvedBy: string): Promise<Template>;
  finalize(rfpId: string, finalizedBy: string): Promise<Rfp>;
  exportUrl(rfpId: string, format: ExportFormat): string;
  listRfps(opts?: { status?: RfpStatus; order?: "recent" | "id" }): Promise<RfpSummary[]>;
  listTemplates(): Promise<Template[]>;
  submitForReview(rfpId: string, submittedBy: string): Promise<Rfp>;
  returnToDraft(rfpId: string, returnedBy: string): Promise<Rfp>;
  updateSlide(rfpId: string, position: number, patch: SlidePatch): Promise<Rfp>;
  getCitations(rfpId: string): Promise<CitationsResult>;
}
