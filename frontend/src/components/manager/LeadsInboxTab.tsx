import { Eye, Mail, Phone } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, EmptyState, Toast } from "../ui";
import { ApiError, apiRequest } from "../../lib/api";

interface LeadRow {
  id: string;
  name: string;
  masked_email: string;
  phone: string | null;
  message: string;
  check_in: string | null;
  check_out: string | null;
  guests: number | null;
  status: "new" | "contacted" | "closed";
  notes: string;
  created_at: string | null;
}

const STATUS_TONE: Record<LeadRow["status"], "gold" | "warning" | "success"> = {
  new: "gold",
  contacted: "warning",
  closed: "success",
};

/**
 * Manager Leads Inbox with masked emails, audited Reveal, status updates, and notes.
 */
export function LeadsInboxTab() {
  const [leads, setLeads] = useState<LeadRow[]>([]);
  const [filter, setFilter] = useState<"all" | LeadRow["status"]>("all");
  const [revealedEmails, setRevealedEmails] = useState<Record<string, string>>({});
  const [draftNotes, setDraftNotes] = useState<Record<string, string>>({});
  const [draftStatus, setDraftStatus] = useState<Record<string, LeadRow["status"]>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const query = filter === "all" ? "" : `?status=${filter}`;
      const rows = await apiRequest<LeadRow[]>(`/manager/leads${query}`);
      setLeads(rows);
      const notesMap: Record<string, string> = {};
      const statusMap: Record<string, LeadRow["status"]> = {};
      for (const r of rows) {
        notesMap[r.id] = r.notes || "";
        statusMap[r.id] = r.status;
      }
      setDraftNotes(notesMap);
      setDraftStatus(statusMap);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load leads");
    } finally {
      setLoading(false);
    }
  }, [filter]);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleReveal(leadId: string) {
    try {
      const res = await apiRequest<{ id: string; email: string }>(`/manager/leads/${leadId}/reveal`, {
        method: "POST",
      });
      setRevealedEmails((prev) => ({ ...prev, [leadId]: res.email }));
      setToast("Email revealed and recorded in audit log.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to reveal email");
    }
  }

  async function handleSaveLead(leadId: string) {
    try {
      const updated = await apiRequest<LeadRow>(`/manager/leads/${leadId}`, {
        method: "PATCH",
        body: JSON.stringify({
          status: draftStatus[leadId] || "new",
          notes: draftNotes[leadId] || "",
        }),
      });
      setLeads((prev) => prev.map((r) => (r.id === leadId ? updated : r)));
      setToast("Lead updated.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update lead");
    }
  }

  return (
    <div className="space-y-6">
      {toast && <Toast message={toast} />}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-display text-3xl font-semibold text-navy-950">Leads Inbox</h1>
          <p className="mt-1 text-sm text-muted">
            Public enquiry submissions. Emails are masked until explicitly revealed (audited).
          </p>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {(["all", "new", "contacted", "closed"] as const).map((st) => (
            <button
              key={st}
              type="button"
              onClick={() => setFilter(st)}
              className={`rounded-full px-3.5 py-1.5 text-xs font-medium capitalize transition ${
                filter === st
                  ? "bg-gold-500 text-navy-950 font-semibold"
                  : "border border-line text-muted hover:text-ink"
              }`}
            >
              {st}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-danger/30 bg-danger/10 px-4 py-3 text-sm text-danger">
          {error}
        </div>
      )}

      {loading ? (
        <Card>Loading leads...</Card>
      ) : leads.length === 0 ? (
        <Card>
          <EmptyState
            title="No leads yet"
            description="Enquiries submitted on your public hotel page will appear here."
          />
        </Card>
      ) : (
        <div className="space-y-4">
          {leads.map((lead) => {
            const fullEmail = revealedEmails[lead.id];
            return (
              <Card key={lead.id}>
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="font-display text-xl font-semibold text-navy-950">{lead.name}</h3>
                      <Badge tone={STATUS_TONE[lead.status]}>{lead.status}</Badge>
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-3 text-xs text-muted">
                      <span className="inline-flex items-center gap-1 font-mono">
                        <Mail className="h-3.5 w-3.5 text-gold-500" />
                        {fullEmail ?? lead.masked_email}
                      </span>
                      {!fullEmail && (
                        <button
                          type="button"
                          onClick={() => void handleReveal(lead.id)}
                          className="inline-flex items-center gap-1 rounded-full border border-gold-500/40 px-2.5 py-0.5 text-[11px] font-medium text-gold-300 hover:bg-gold-500/10"
                        >
                          <Eye className="h-3 w-3" />
                          Reveal
                        </button>
                      )}
                      {lead.phone && (
                        <span className="inline-flex items-center gap-1 font-mono">
                          <Phone className="h-3.5 w-3.5 text-gold-500" />
                          {lead.phone}
                        </span>
                      )}
                    </div>
                  </div>
                  <div className="text-xs text-muted">
                    {lead.created_at ? new Date(lead.created_at).toLocaleString() : ""}
                  </div>
                </div>

                {(lead.check_in || lead.check_out || lead.guests) && (
                  <div className="mt-3 flex flex-wrap gap-2 text-xs">
                    {lead.check_in && <Badge tone="neutral">Check-in: {lead.check_in}</Badge>}
                    {lead.check_out && <Badge tone="neutral">Check-out: {lead.check_out}</Badge>}
                    {lead.guests && <Badge tone="neutral">Guests: {lead.guests}</Badge>}
                  </div>
                )}

                <p className="mt-3 rounded-xl border border-line bg-sand/40 p-3 text-sm text-ink">
                  {lead.message}
                </p>

                <div className="mt-4 flex flex-wrap items-end gap-3">
                  <div className="space-y-1">
                    <label className="block text-[11px] font-medium text-muted">Status</label>
                    <select
                      value={draftStatus[lead.id] ?? lead.status}
                      onChange={(e) =>
                        setDraftStatus((prev) => ({
                          ...prev,
                          [lead.id]: e.target.value as LeadRow["status"],
                        }))
                      }
                      className="rounded-xl border border-line bg-white px-3 py-2 text-xs text-ink"
                    >
                      <option value="new">New</option>
                      <option value="contacted">Contacted</option>
                      <option value="closed">Closed</option>
                    </select>
                  </div>
                  <div className="min-w-[220px] flex-1 space-y-1">
                    <label className="block text-[11px] font-medium text-muted">Internal notes</label>
                    <input
                      type="text"
                      value={draftNotes[lead.id] ?? ""}
                      onChange={(e) =>
                        setDraftNotes((prev) => ({ ...prev, [lead.id]: e.target.value }))
                      }
                      placeholder="Follow-up notes..."
                      className="w-full rounded-xl border border-line bg-white px-3 py-2 text-xs text-ink"
                    />
                  </div>
                  <Button size="sm" onClick={() => void handleSaveLead(lead.id)}>
                    Save
                  </Button>
                </div>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
