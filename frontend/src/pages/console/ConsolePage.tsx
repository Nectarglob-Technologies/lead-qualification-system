import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router";

import { getTestLead } from "../../api/endpoints";
import { ErrorMessage } from "../../components/ErrorMessage";
import { Loading } from "../../components/Loading";
import { ChatPanel } from "./ChatPanel";
import { DetailsTabs } from "./DetailsTabs";
import { TestLeadPicker } from "./TestLeadPicker";

/** Step 18: chat with the agent as a test lead and watch what it understands. */
export function ConsolePage() {
  const [params, setParams] = useSearchParams();
  const leadId = params.get("lead");
  const view = useQuery({
    queryKey: ["console", leadId],
    queryFn: () => getTestLead(leadId as string),
    enabled: Boolean(leadId),
  });

  function select(id: string | null) {
    setParams(id ? { lead: id } : {}, { replace: false });
  }

  return (
    <div className="page console-page">
      <div className="page-head">
        <h1>Test console</h1>
      </div>
      <div className="alert alert-info" role="note">
        Test console: you play the student. Only test copies of leads are used (no phone, no email), so
        nothing is sent to any student and no real lead changes.
        {view.data && <span className="console-ai"> {view.data.ai.note}</span>}
      </div>
      <div className="console">
        <TestLeadPicker selectedId={leadId} onSelect={select} />
        <section className="card console-chat" aria-label="Chat">
          {!leadId && <p className="empty">Create a test lead, or pick one from the list, to start chatting.</p>}
          {leadId && view.isLoading && <Loading />}
          {leadId && view.error && <ErrorMessage error={view.error} />}
          {view.data && <ChatPanel key={view.data.lead.id} view={view.data} />}
        </section>
        <section className="card console-details" aria-label="Details">
          {view.data ? <DetailsTabs key={view.data.lead.id} view={view.data} /> : <p className="muted">Details appear here.</p>}
        </section>
      </div>
    </div>
  );
}
