import { AnimatePresence, motion } from "framer-motion";
import { BellRing, Check, Clock, MessageSquare, Pencil, Play, ShieldAlert, ThumbsDown, UserPlus } from "lucide-react";
import { useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Badge, Btn, Card, cx, Empty, ErrorBanner, Field, inputCls, PageHeader, PriorityBadge, Select, Skeleton, useToast } from "../components/ui";
import { ApiError, send, useApi } from "../lib/api";
import { AppContext } from "../lib/context";
import { day, qty, usd, when } from "../lib/format";
import type { Case, CaseEvent, Message, Rule } from "../lib/types";

interface ListPayload { cases: Case[]; rules: Rule[]; roles: Record<string, string>; statuses: string[]; priorities: string[] }
interface DetailPayload { case: Case | null; events: CaseEvent[]; notifications: Message[] }

const EVENT_ICON: Record<string, ReactNode> = {
  detected: <ShieldAlert size={13} className="text-warning" />, decision: <Check size={13} className="text-success" />, assigned: <UserPlus size={13} className="text-info" />,
  status: <Play size={13} className="text-primary" />, comment: <MessageSquare size={13} />, escalated: <BellRing size={13} className="text-destructive" />,
  reminder: <Clock size={13} className="text-warning" />, "re-evaluated": <Pencil size={13} />, "auto-resolved": <Check size={13} className="text-success" />, priority: <Pencil size={13} />,
};

function sla(c: Case): { label: string; cls: string } {
  if (!["Open", "In progress"].includes(c.status)) return { label: "–", cls: "" };
  const ms = new Date(c.due_at).getTime() - Date.now();
  const h = Math.round(ms / 36e5);
  if (ms < 0) return { label: `overdue ${-h}h`, cls: "text-destructive font-bold" };
  return { label: h > 48 ? `${Math.round(h / 24)}d left` : `${h}h left`, cls: h < 12 ? "text-warning" : "text-muted-foreground" };
}

function CaseDetail({ caseId, rules, roles, onChanged }: { caseId: number; rules: Rule[]; roles: Record<string, string>; onChanged: () => void }) {
  const { me } = useContext(AppContext);
  const toast = useToast();
  const { data, loading, error, reload } = useApi<DetailPayload>(`/api/exceptions/${caseId}`);
  const [busy, setBusy] = useState<string | null>(null);
  const [mode, setMode] = useState<"none" | "override" | "reject" | "approve">("none");
  const [reason, setReason] = useState("");
  const [prio, setPrio] = useState("");
  const [cause, setCause] = useState("");
  const [ownerRole, setOwnerRole] = useState("");
  const [owner, setOwner] = useState("");
  const [note, setNote] = useState("");
  const [commentText, setCommentText] = useState("");
  const c = data?.data?.case;
  useEffect(() => {
    setMode("none");
    setReason("");
    setNote("");
    setCommentText("");
  }, [caseId]);
  useEffect(() => {
    if (c) {
      setPrio(c.priority);
      setCause(c.root_cause);
      setOwnerRole(c.owner_role);
      setOwner(c.owner_email ?? "");
    }
  }, [c?.case_id, c?.version]); // eslint-disable-line react-hooks/exhaustive-deps
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (loading && !c) return <Skeleton rows={8} />;
  if (!c) return <Empty>{data?.note ?? "Case not available."}</Empty>;
  const perms = me?.permissions ?? {};
  const open = ["Open", "In progress"].includes(c.status);
  const canDecide = perms.decide && (perms.assign || c.rule_code === "IC_BILLING_MISSING");
  const rule = rules.find((r) => r.rule_code === c.rule_code);

  async function act(key: string, path: string, body: unknown, ok: string) {
    setBusy(key);
    try {
      await send("POST", `/api/exceptions/${caseId}/${path}`, body);
      toast(ok);
      setMode("none");
      setReason("");
      await reload();
      onChanged();
    } catch (e) {
      toast(e instanceof ApiError ? e.detail : String(e), "error");
      if (e instanceof ApiError && e.status === 409) await reload();
    } finally {
      setBusy(null);
    }
  }

  const decide = (decision: string) =>
    act(decision, "decision", { decision, reason, expected_version: c.version, ...(decision === "override" ? { priority: prio, root_cause: cause, owner_role: ownerRole } : {}) },
      `${c.case_ref}: recommendation ${decision === "approve" ? "approved" : decision === "override" ? "overridden" : "rejected"}`);

  return (
    <div className="space-y-4" data-testid="case-detail">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="flex flex-wrap items-center gap-2"><span className="mono text-[length:var(--text-ui-lg)] font-extrabold">{c.case_ref}</span><PriorityBadge p={c.priority} /><Badge>{c.status}</Badge><Badge>{c.decision}</Badge>
            {c.escalation_level > 0 && <Badge tone="FAIL">escalated L{c.escalation_level}</Badge>}</div>
          <div className="mt-1 text-[length:var(--text-ui-base)] font-bold">{rule?.name ?? c.rule_code}</div>
          <div className="text-[length:var(--text-ui-sm)] text-muted-foreground">{rule?.summary}</div>
        </div>
        <div className="text-right text-[length:var(--text-ui-sm)]">
          <Link className="mono text-primary hover:underline" to={`/stos/${c.sto_number}`}>STO {c.sto_number}/{c.sto_item}</Link>
          <div className="mono text-muted-foreground">{c.lane} · {c.transfer_type}</div>
          <div className="text-muted-foreground">{c.material} · {c.division}</div>
        </div>
      </div>
      <div className="grid grid-cols-2 gap-2 md:grid-cols-4 text-[length:var(--text-ui-sm)]">
        {[["Metric", `${qty(c.metric_value)} ${c.metric_label}`], ["Exposure", c.value_usd === null ? "restricted" : usd(c.value_usd)], ["Condition since", day(c.condition_since)],
          ["Due (SLA)", <span key="d" className={sla(c).cls}>{when(c.due_at)} · {sla(c).label}</span>], ["Owner role", roles[c.owner_role] ?? c.owner_role], ["Owner", c.owner_email ?? "unassigned"],
          ["Detected", when(c.detected_at)], ["Source data", c.data_source]].map(([k, v]) => (
          <div key={String(k)} className="rounded-md bg-muted/60 px-2 py-1.5"><div className="text-[length:var(--text-ui-xs)] text-muted-foreground">{k}</div><div className="font-semibold">{v}</div></div>
        ))}
      </div>

      <div className="rounded-lg border border-primary/30 bg-primary/5 p-3" data-testid="recommendation">
        <div className="mb-1 text-[length:var(--text-ui-xs)] font-bold uppercase tracking-wide text-primary">Rule recommendation</div>
        <div className="grid gap-1 text-[length:var(--text-ui-sm)] md:grid-cols-[120px_1fr]">
          <span className="text-muted-foreground">Priority</span><span><PriorityBadge p={c.recommended_priority} /></span>
          <span className="text-muted-foreground">Root cause</span><span>{c.recommended_root_cause}</span>
          <span className="text-muted-foreground">Action</span><span>{c.recommended_action}</span>
          <span className="text-muted-foreground">Owner role</span><span>{roles[c.recommended_owner_role]}</span>
          {c.decision !== "Pending" && (<><span className="text-muted-foreground">Decision</span><span><Badge>{c.decision}</Badge> by {c.decided_by} · “{c.decision_reason}”</span></>)}
          {c.decision === "Overridden" && (<><span className="text-muted-foreground">Effective</span><span><PriorityBadge p={c.priority} /> {c.root_cause} · {roles[c.owner_role]}</span></>)}
        </div>
        {open && canDecide && (
          <div className="mt-3 space-y-2">
            <div className="flex flex-wrap gap-2">
              <Btn variant={mode === "approve" ? "primary" : "secondary"} icon={<Check size={13} />} onClick={() => setMode("approve")} data-testid="btn-approve">Approve</Btn>
              <Btn variant={mode === "override" ? "primary" : "secondary"} icon={<Pencil size={13} />} onClick={() => setMode("override")} data-testid="btn-override">Override</Btn>
              <Btn variant={mode === "reject" ? "danger" : "secondary"} icon={<ThumbsDown size={13} />} onClick={() => setMode("reject")} data-testid="btn-reject">Reject</Btn>
            </div>
            <AnimatePresence>
              {mode !== "none" && (
                <motion.div initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }} exit={{ opacity: 0, height: 0 }} className="space-y-2 overflow-hidden">
                  {mode === "override" && (
                    <div className="grid gap-2 md:grid-cols-3">
                      <Select name="priority" label="Priority" value={prio} onChange={setPrio} options={["P1", "P2", "P3"]} allLabel={null} />
                      <Select name="owner_role" label="Owner role" value={ownerRole} onChange={setOwnerRole} options={Object.keys(roles).filter((r) => r !== "admin" && r !== "viewer")} allLabel={null} />
                      <Field label="Root cause"><input name="root_cause" className={inputCls} value={cause} onChange={(e) => setCause(e.target.value)} /></Field>
                    </div>
                  )}
                  <Field label="Reason (required, recorded in the history)">
                    <textarea name="reason" data-testid="decision-reason" className={`${inputCls} min-h-[60px]`} value={reason} onChange={(e) => setReason(e.target.value)}
                      placeholder={mode === "reject" ? "Why this is not an exception" : "Why you agree / what you changed"} />
                  </Field>
                  <Btn variant={mode === "reject" ? "danger" : "primary"} busy={busy === mode} disabled={reason.trim().length < 3} onClick={() => decide(mode)} data-testid="btn-confirm-decision">
                    Confirm {mode}
                  </Btn>
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        )}
        {open && !canDecide && <div className="mt-2 text-[length:var(--text-ui-xs)] text-muted-foreground">Your role cannot decide on this recommendation.</div>}
      </div>

      {open && (
        <div className="grid gap-3 md:grid-cols-2">
          {perms.assign && (
            <div className="rounded-lg border border-border p-3">
              <div className="mb-2 text-[length:var(--text-ui-sm)] font-bold">Assign owner</div>
              <div className="flex gap-2">
                <input name="owner_email" aria-label="Owner email" className={`${inputCls} flex-1`} placeholder="owner email address" value={owner} onChange={(e) => setOwner(e.target.value)} data-testid="owner-email" />
                <Btn icon={<UserPlus size={13} />} busy={busy === "assign"} disabled={!owner.includes("@")} data-testid="btn-assign"
                  onClick={() => act("assign", "assign", { owner_email: owner, expected_version: c.version }, `${c.case_ref} assigned to ${owner}`)}>Assign</Btn>
              </div>
            </div>
          )}
          {perms.update_status && (
            <div className="rounded-lg border border-border p-3">
              <div className="mb-2 text-[length:var(--text-ui-sm)] font-bold">Status</div>
              <div className="flex flex-wrap gap-2">
                {c.status === "Open" && <Btn icon={<Play size={13} />} busy={busy === "progress"} onClick={() => act("progress", "status", { status: "In progress", expected_version: c.version }, `${c.case_ref} in progress`)}>Start work</Btn>}
                <input name="resolution" aria-label="Resolution note" className={`${inputCls} flex-1`} placeholder="Resolution note (required)" value={note} onChange={(e) => setNote(e.target.value)} data-testid="resolution-note" />
                <Btn variant="primary" icon={<Check size={13} />} busy={busy === "resolve"} disabled={note.trim().length < 3} data-testid="btn-resolve"
                  onClick={() => act("resolve", "status", { status: "Resolved", note, expected_version: c.version }, `${c.case_ref} resolved`)}>Resolve</Btn>
              </div>
            </div>
          )}
        </div>
      )}
      {!open && perms.assign && (
        <Btn icon={<Play size={13} />} busy={busy === "reopen"} onClick={() => act("reopen", "status", { status: "Open", note: "Reopened", expected_version: c.version }, `${c.case_ref} reopened`)}>Reopen</Btn>
      )}
      {c.resolution && <div className="rounded-md bg-muted px-3 py-2 text-[length:var(--text-ui-sm)]"><span className="font-bold">Resolution:</span> {c.resolution}</div>}

      {perms.comment && (
        <div className="flex gap-2">
          <input name="comment" aria-label="Comment" className={`${inputCls} flex-1`} placeholder="Add a comment for the team" value={commentText} onChange={(e) => setCommentText(e.target.value)} data-testid="comment-text" />
          <Btn icon={<MessageSquare size={13} />} busy={busy === "comment"} disabled={!commentText.trim()} data-testid="btn-comment"
            onClick={async () => { await act("comment", "comment", { text: commentText }, "Comment added"); setCommentText(""); }}>Comment</Btn>
        </div>
      )}

      <div className="grid gap-3 xl:grid-cols-2">
        <div>
          <div className="mb-2 text-[length:var(--text-ui-sm)] font-bold">History</div>
          <ol className="space-y-1.5" data-testid="case-history">
            {(data?.data?.events ?? []).map((e) => (
              <li key={e.event_id} className="flex gap-2 rounded-md border border-border px-2 py-1.5 text-[length:var(--text-ui-sm)]">
                <span className="mt-0.5">{EVENT_ICON[e.event_type] ?? <Clock size={13} />}</span>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap justify-between gap-2"><span className="font-semibold">{e.event_type}{e.from_value || e.to_value ? `: ${e.from_value ?? "–"} → ${e.to_value ?? "–"}` : ""}</span><span className="mono text-[length:var(--text-ui-xs)] text-muted-foreground">{when(e.at)}</span></div>
                  <div className="text-muted-foreground">{e.actor}{e.reason ? ` · ${e.reason}` : ""}</div>
                </div>
              </li>
            ))}
          </ol>
        </div>
        <div>
          <div className="mb-2 text-[length:var(--text-ui-sm)] font-bold">Facts from gold</div>
          <table className="data w-full text-[length:var(--text-ui-sm)]"><tbody>
            {Object.entries(c.facts ?? {}).map(([k, v]) => <tr key={k}><td className="text-muted-foreground">{k}</td><td className="mono">{String(v ?? "–")}</td></tr>)}
          </tbody></table>
          <div className="mb-2 mt-3 text-[length:var(--text-ui-sm)] font-bold">Notifications</div>
          <ul className="space-y-1">
            {(data?.data?.notifications ?? []).map((m) => (
              <li key={m.message_id} className="flex flex-wrap items-center gap-2 text-[length:var(--text-ui-xs)]"><Badge>{m.status}</Badge><span className="mono">{m.channel}</span><span>{m.recipient}</span><span className="text-muted-foreground">{m.trigger}</span></li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}

export default function Exceptions() {
  const [params, setParams] = useSearchParams();
  const { me } = useContext(AppContext);
  const toast = useToast();
  const [status, setStatus] = useState("open");
  const [rule, setRule] = useState("");
  const { data, loading, error, reload } = useApi<ListPayload>(`/api/exceptions?${status ? `status=${encodeURIComponent(status)}` : ""}${rule ? `&rule_code=${rule}` : ""}`);
  const [busy, setBusy] = useState<string | null>(null);
  const cases = useMemo(() => data?.data?.cases ?? [], [data]);
  const selected = Number(params.get("case")) || cases[0]?.case_id || null;
  const d = data?.data;

  async function run(key: string, path: string, label: (r: Record<string, unknown>) => string) {
    setBusy(key);
    try {
      const r = await send<{ data: Record<string, unknown> }>("POST", path);
      toast(label(r.data));
      await reload();
    } catch (e) {
      toast(e instanceof ApiError ? e.detail : String(e), "error");
    } finally {
      setBusy(null);
    }
  }
  const len = (v: unknown) => (Array.isArray(v) ? v.length : 0);
  return (
    <div className="space-y-4">
      <PageHeader title="Exceptions" source={data?.source} note={data?.note} restricted={!!data?.values_restricted}
        subtitle="Operational follow-up on STOs that need attention. Rules on gold recommend a priority, root cause and owner; a person approves, overrides or rejects with a reason, assigns an owner and works the case. Every change is recorded."
        actions={<>
          {me?.permissions.detect && <Btn variant="primary" icon={<ShieldAlert size={13} />} busy={busy === "detect"} data-testid="btn-detect"
            onClick={() => run("detect", "/api/exceptions/detect", (r) => `Detection: ${len(r.created)} new, ${len(r.refreshed)} re-evaluated, ${len(r.auto_resolved)} auto-resolved`)}>Run detection</Btn>}
          {me?.permissions.run_reminders && <Btn icon={<BellRing size={13} />} busy={busy === "remind"} data-testid="btn-reminders"
            onClick={() => run("remind", "/api/notifications/run-reminders", (r) => `Follow-ups: ${len(r.reminded)} reminders, ${len(r.escalated)} escalations`)}>Run reminders</Btn>}
        </>} />
      {error && <ErrorBanner error={error} onRetry={reload} />}
      <div className="flex flex-wrap items-end gap-3">
        <Select name="status" label="Status" value={status} onChange={setStatus} options={["open", "Open", "In progress", "Resolved", "Dismissed"]} allLabel="All" />
        <Select name="rule" label="Rule" value={rule} onChange={setRule} options={(d?.rules ?? []).map((r) => r.rule_code)} />
      </div>
      <div className="grid gap-4 xl:grid-cols-[minmax(380px,0.9fr)_1.4fr]">
        <Card title={`${cases.length} cases`} className="!p-2">
          {loading && !d ? <Skeleton rows={8} /> : cases.length === 0 ? <Empty>No cases for this filter.</Empty> : (
            <ul className="max-h-[72vh] space-y-1 overflow-y-auto" data-testid="case-list">
              {cases.map((c) => {
                const s = sla(c);
                return (
                  <li key={c.case_id}>
                    <button onClick={() => setParams({ case: String(c.case_id) }, { replace: true })} data-testid={`case-${c.case_ref}`}
                      className={cx("w-full rounded-lg border px-3 py-2 text-left transition-colors", selected === c.case_id ? "border-primary/60 bg-primary/10" : "border-transparent hover:bg-muted")}>
                      <div className="flex items-center justify-between gap-2">
                        <span className="flex items-center gap-2"><PriorityBadge p={c.priority} /><span className="mono font-bold">{c.case_ref}</span><Badge>{c.status}</Badge></span>
                        <span className={cx("text-[length:var(--text-ui-xs)]", s.cls)}>{s.label}</span>
                      </div>
                      <div className="mt-1 text-[length:var(--text-ui-sm)] font-semibold">{(d?.rules ?? []).find((r) => r.rule_code === c.rule_code)?.name}</div>
                      <div className="flex justify-between text-[length:var(--text-ui-xs)] text-muted-foreground">
                        <span className="mono">{c.sto_number}/{c.sto_item} · {c.lane}</span><span>{c.value_usd === null ? "" : usd(c.value_usd, true)}</span>
                      </div>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </Card>
        <Card>{selected ? <CaseDetail caseId={selected} rules={d?.rules ?? []} roles={d?.roles ?? {}} onChanged={reload} /> : <Empty>Select a case.</Empty>}</Card>
      </div>
    </div>
  );
}
