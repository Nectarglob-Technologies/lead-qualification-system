// Compile-time check that the hand-written types in types.ts still match the backend.
// schema.d.ts is generated from the FastAPI app by scripts\gen_api_types.ps1.
// If the backend renames, removes or retypes a field the screens use, `npm run typecheck`
// fails on one of the lines below. Nothing here runs in the browser.
import type { components } from "./schema";
import type * as T from "./types";

type S = components["schemas"];

/** Compiles only when the backend's response type can be used where the screens expect `Ours`. */
type Fits<Backend extends Ours, Ours> = [Backend, Ours];
/** Compiles only when what the screens send is accepted by the backend's request type. */
type Sends<Ours extends Backend, Backend> = [Ours, Backend];

export type ResponseContract = [
  Fits<S["ErrorBody"], T.ErrorBody>,
  Fits<S["MeOut"], T.Me>,
  Fits<S["TokenOut"], T.TokenOut>,
  Fits<S["HealthResponse"], T.Health>,
  Fits<S["AIStatusOut"], T.AIStatus>,
  Fits<S["ProgrammeSummary"], T.ProgrammeSummary>,
  Fits<S["ImportRowOut"], T.ImportRow>,
  Fits<S["ImportReportOut"], T.ImportReport>,
  Fits<S["ImportBatchSummary"], T.ImportBatchSummary>,
  Fits<S["ImportBatchOut"], T.ImportBatch>,
  Fits<S["LeadSummary"], T.LeadSummary>,
  Fits<S["ContactCheckOut"], T.ContactCheck>,
  Fits<S["ConsentOut"], T.Consent>,
  Fits<S["SourceRecordOut"], T.SourceRecord>,
  Fits<S["CrmHistoryOut"], T.CrmHistoryEntry>,
  Fits<S["AnswerOut"], T.KnownAnswer>,
  Fits<S["LeadDetail"], T.LeadDetail>,
  Fits<S["ProcessOut"], T.ProcessOut>,
  Fits<S["PossibleDuplicateOut"], T.PossibleDuplicate>,
  Fits<S["SuppressionOut"], T.SuppressionEntry>,
  Fits<S["MessageOut"], T.ChatMessage>,
  Fits<S["ConversationOut"], T.Conversation>,
  Fits<S["ConsoleLeadOut"], T.ConsoleLead>,
  Fits<S["ConsoleView"], T.ConsoleView>,
  Fits<S["ConsoleTurnOut"], T.ConsoleTurn>,
  Fits<S["KbSearchOut"], T.KbSearchOut>,
  Fits<S["AnalysisOut"], T.ConversationAnalysis>,
  Fits<S["LeadScoreOut"], T.LeadScore>,
  Fits<S["TemplateOut"], T.EmailTemplateOption>,
  Fits<S["EmailInvitationOut"], T.EmailInvitation>,
  Fits<S["JobsOut"], T.JobsStatus>,
  Fits<S["CampaignOut"], T.Campaign>,
  Fits<S["CadenceOut"], T.CadenceOption>,
  Fits<S["CampaignDetailOut"], T.CampaignDetail>,
  Fits<S["MyLeadOut"], T.MyLead>,
  Fits<S["MyLeadDetailOut"], T.MyLeadDetail>,
  Fits<S["OutcomeOut"], T.OutcomeResult>,
  Fits<S["CounsellorOut"], T.Counsellor>,
];

export type RequestContract = [
  Sends<{ email: string; password: string }, S["LoginIn"]>,
  Sends<{ current_password: string; new_password: string }, S["ChangePasswordIn"]>,
  Sends<T.ConsentIn, S["ConsentIn"]>,
  Sends<T.SuppressionIn, S["SuppressionIn"]>,
  Sends<{ into_lead_id: string }, S["MergeIn"]>,
  Sends<{ other_lead_id: string }, S["NotDuplicateIn"]>,
  Sends<{ lead_ids?: string[] | null; use_ai?: boolean }, S["ProcessIn"]>,
  Sends<T.ConsoleLeadIn, S["ConsoleLeadIn"]>,
  Sends<T.StudentMessageIn, S["ConsoleMessageIn"]>,
  Sends<{ query: string; programme_code: string | null; limit: number }, S["KbSearchIn"]>,
  Sends<{ template_code: string }, S["EmailInvitationIn"]>,
  Sends<T.CampaignIn, S["CampaignCreateIn"]>,
  Sends<T.OutcomeIn, S["OutcomeIn"]>,
];
