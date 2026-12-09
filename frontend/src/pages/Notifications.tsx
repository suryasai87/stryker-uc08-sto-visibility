import { ChevronDown, ChevronRight, Mail, MessageSquareShare } from "lucide-react";
import { Fragment, useState } from "react";
import { Link } from "react-router-dom";
import { Badge, Card, Empty, ErrorBanner, PageHeader, Skeleton } from "../components/ui";
import { useApi } from "../lib/api";
import { when } from "../lib/format";
import type { Message } from "../lib/types";

interface Payload { messages: Message[]; adapters: { teams: string; email: string } }

export default function Notifications() {
  const { data, loading, error, reload } = useApi<Payload>("/api/notifications");
  const [open, setOpen] = useState<number | null>(null);
  const d = data?.data;
  return (
    <div className="space-y-4">
      <PageHeader title="Notifications" source={data?.source} note={data?.note}
        subtitle="Every notification the workflow sent: exception detected (Teams to the owner role), assignment (email to the owner), reminders after inactivity and escalations when the SLA passes or the condition persists. Adapters send for real only when configured; otherwise the message is SIMULATED and kept here." />
      {error && <ErrorBanner error={error} onRetry={reload} />}
      {d && (
        <div className="grid gap-3 md:grid-cols-2">
          <Card><div className="flex items-center gap-2"><MessageSquareShare size={16} className="text-primary" /><span className="font-bold">Microsoft Teams</span><Badge tone={d.adapters.teams === "configured" ? "SENT" : "SIMULATED"}>{d.adapters.teams}</Badge></div>
            <p className="mt-1 text-[length:var(--text-ui-sm)] text-muted-foreground">Posts an Adaptive Card to TEAMS_WEBHOOK_URL when it is set in the app environment.</p></Card>
          <Card><div className="flex items-center gap-2"><Mail size={16} className="text-primary" /><span className="font-bold">Email (SMTP)</span><Badge tone={d.adapters.email === "configured" ? "SENT" : "SIMULATED"}>{d.adapters.email}</Badge></div>
            <p className="mt-1 text-[length:var(--text-ui-sm)] text-muted-foreground">Sends through SMTP_HOST / SMTP_FROM when configured.</p></Card>
        </div>
      )}
      <Card title={d ? `${d.messages.length} messages` : "Outbox"}>
        {loading && !d ? <Skeleton rows={6} /> : !d || d.messages.length === 0 ? <Empty>No notifications yet.</Empty> : (
          <div className="overflow-x-auto">
            <table className="data w-full text-[length:var(--text-ui-sm)]" data-testid="outbox">
              <thead><tr><th /><th>When</th><th>Trigger</th><th>Channel</th><th>Recipient</th><th>Case</th><th>Subject</th><th>Status</th></tr></thead>
              <tbody>
                {d.messages.map((m) => (
                  <Fragment key={m.message_id}>
                    <tr className="cursor-pointer" onClick={() => setOpen(open === m.message_id ? null : m.message_id)}>
                      <td>{open === m.message_id ? <ChevronDown size={13} /> : <ChevronRight size={13} />}</td>
                      <td className="mono">{when(m.created_at)}</td><td>{m.trigger}</td><td className="mono">{m.channel}</td><td>{m.recipient}</td>
                      <td>{m.case_id ? <Link className="mono text-primary hover:underline" to={`/exceptions?case=${m.case_id}`} onClick={(e) => e.stopPropagation()}>{m.case_ref ?? m.case_id}</Link> : "–"}</td>
                      <td className="max-w-[420px] truncate">{m.subject}</td><td><Badge>{m.status}</Badge></td>
                    </tr>
                    {open === m.message_id && (
                      <tr><td colSpan={8} className="!whitespace-normal bg-muted/40">
                        <div className="text-[length:var(--text-ui-sm)]">{m.body}</div>
                        <div className="mt-1 text-[length:var(--text-ui-xs)] text-muted-foreground">Adapter: {m.adapter_detail}</div>
                        <pre className="mono mt-2 max-h-64 overflow-auto rounded-md bg-background p-2 text-[11px]">{JSON.stringify(m.payload, null, 2)}</pre>
                      </td></tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
