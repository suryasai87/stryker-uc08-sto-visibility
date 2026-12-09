import { Database, KeyRound, Play, RefreshCw, Save, SlidersHorizontal, UserMinus, UserPlus } from "lucide-react";
import { useContext, useState } from "react";
import { Badge, Btn, Card, Empty, ErrorBanner, Field, inputCls, PageHeader, Select, Skeleton, useToast } from "../components/ui";
import { ApiError, send, useApi } from "../lib/api";
import { AppContext } from "../lib/context";
import { when } from "../lib/format";

interface RolesPayload { assignments: { email: string; role: string; granted_by: string; granted_at: string; reason: string | null }[]; audit: { audit_id: number; email: string; role: string; action: string; actor: string; reason: string | null; at: string }[]; roles: Record<string, string> }
interface ConfigPayload { config: { rule_code: string; param: string; value: number; unit: string; description: string; updated_by: string; updated_at: string }[]; history: { change_id: number; rule_code: string; param: string; old_value: number | null; new_value: number; actor: string; reason: string; at: string }[] }
interface RunsPayload { runs: { trigger_id: number; job_id: string; run_id: number | null; actor: string; triggered_at: string; last_state: string | null; run_page_url: string | null }[]; job_id: string | null }
interface StatusPayload { startup: { state: string; steps: { step: string; ok: boolean; seconds: number; result?: string; error?: string }[] }; lakebase: { connected: boolean; last_error: string | null }; warehouse: { ok: boolean; error: string | null; warehouse_id: string | null }; serving_syncs: { sync_id: number; started_at: string; status: string; tables: Record<string, number>; gold_built_at: string | null; actor: string; error: string | null }[]; adapters: Record<string, string>; serving_ready: boolean }

function ConfigRow({ c, onSaved }: { c: ConfigPayload["config"][number]; onSaved: () => void }) {
  const toast = useToast();
  const [v, setV] = useState(String(c.value));
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const dirty = Number(v) !== Number(c.value);
  return (
    <tr>
      <td className="mono">{c.rule_code}</td><td className="mono">{c.param}</td><td className="!whitespace-normal min-w-[240px] text-muted-foreground">{c.description}</td>
      <td><input name={`${c.rule_code}.${c.param}`} aria-label={`${c.rule_code} ${c.param}`} className={`${inputCls} w-24`} value={v} onChange={(e) => setV(e.target.value)} /> <span className="text-[length:var(--text-ui-xs)] text-muted-foreground">{c.unit}</span></td>
      <td>{dirty && <input name="reason" aria-label="Reason" className={`${inputCls} w-48`} placeholder="Reason (required)" value={reason} onChange={(e) => setReason(e.target.value)} />}</td>
      <td>{dirty && <Btn variant="primary" icon={<Save size={12} />} busy={busy} disabled={reason.trim().length < 3}
        onClick={async () => {
          setBusy(true);
          try {
            await send("PUT", "/api/admin/config", { rule_code: c.rule_code, param: c.param, value: Number(v), reason });
            toast(`${c.rule_code}.${c.param} = ${v}`);
            setReason("");
            onSaved();
          } catch (e) {
            toast(e instanceof ApiError ? e.detail : String(e), "error");
          } finally {
            setBusy(false);
          }
        }}>Save</Btn>}</td>
      <td className="text-[length:var(--text-ui-xs)] text-muted-foreground">{c.updated_by}<br />{when(c.updated_at)}</td>
    </tr>
  );
}

export default function Admin() {
  const { me, bump } = useContext(AppContext);
  const toast = useToast();
  const isAdmin = !!me?.permissions.admin;
  const roles = useApi<RolesPayload>(isAdmin ? "/api/admin/roles" : null);
  const config = useApi<ConfigPayload>("/api/admin/config");
  const runs = useApi<RunsPayload>("/api/admin/refresh");
  const status = useApi<StatusPayload>("/api/admin/status");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("sto_coordinator");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState<string | null>(null);

  async function act(key: string, fn: () => Promise<unknown>, ok: string, after?: () => void) {
    setBusy(key);
    try {
      await fn();
      toast(ok);
      after?.();
    } catch (e) {
      toast(e instanceof ApiError ? e.detail : String(e), "error");
    } finally {
      setBusy(null);
    }
  }
  const roleChange = (action: "grant" | "revoke", e = email, r = role, why = reason) =>
    act(`${action}-${e}-${r}`, () => send("POST", "/api/admin/roles", { email: e, role: r, action, reason: why }), `${action === "grant" ? "Granted" : "Revoked"} ${r} ${action === "grant" ? "to" : "from"} ${e}`,
      () => { roles.reload(); bump(); });

  if (!isAdmin) {
    return (
      <div className="space-y-4">
        <PageHeader title="Admin" subtitle="Roles, rule thresholds, the refresh job and the serving copy." />
        <Empty>Admin is restricted to app admins. {me?.view_as ? "You are viewing as another role: switch View as back to Admin." : `You are signed in as ${me?.role_label ?? "a viewer"}.`}</Empty>
        {config.data && <Card title="Current rule thresholds (read only)"><table className="data w-full text-[length:var(--text-ui-sm)]"><tbody>{config.data.data.config.map((c) => <tr key={c.rule_code + c.param}><td className="mono">{c.rule_code}.{c.param}</td><td className="num mono">{c.value}</td><td>{c.unit}</td></tr>)}</tbody></table></Card>}
      </div>
    );
  }
  const st = status.data?.data;
  return (
    <div className="space-y-4">
      <PageHeader title="Admin" source={roles.data?.source} subtitle="Assign personas, tune exception thresholds (every change is audited), rebuild the medallion and refresh the Lakebase serving copy." />
      <div className="grid gap-4 xl:grid-cols-2">
        <Card title={<span className="flex items-center gap-2"><KeyRound size={15} />Roles</span>} testId="roles">
          <div className="grid gap-2 md:grid-cols-[1.4fr_1fr_1.4fr_auto]">
            <Field label="Email"><input name="email" className={inputCls} value={email} onChange={(e) => setEmail(e.target.value)} placeholder="owner email address" data-testid="role-email" /></Field>
            <Select name="role" label="Role" value={role} onChange={setRole} options={Object.keys(roles.data?.data.roles ?? {})} allLabel={null} />
            <Field label="Reason"><input name="role-reason" className={inputCls} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why (audited)" data-testid="role-reason" /></Field>
            <div className="flex items-end"><Btn variant="primary" icon={<UserPlus size={13} />} busy={busy === `grant-${email}-${role}`} disabled={!email.includes("@") || reason.trim().length < 3} onClick={() => roleChange("grant")} data-testid="btn-grant">Grant</Btn></div>
          </div>
          {roles.error && <ErrorBanner error={roles.error} />}
          {roles.loading && !roles.data ? <Skeleton rows={3} /> : (
            <table className="data mt-3 w-full text-[length:var(--text-ui-sm)]" data-testid="role-assignments">
              <thead><tr><th>Email</th><th>Role</th><th>Granted by</th><th>When</th><th /></tr></thead>
              <tbody>
                {(roles.data?.data.assignments ?? []).map((a) => (
                  <tr key={a.email + a.role}><td>{a.email}</td><td><Badge tone="Confirmed">{roles.data?.data.roles[a.role] ?? a.role}</Badge></td><td>{a.granted_by}</td><td className="mono text-[length:var(--text-ui-xs)]">{when(a.granted_at)}</td>
                    <td><Btn variant="ghost" icon={<UserMinus size={12} />} busy={busy === `revoke-${a.email}-${a.role}`}
                      onClick={() => { const why = window.prompt(`Reason to revoke ${a.role} from ${a.email}`) ?? ""; if (why.trim().length >= 3) void roleChange("revoke", a.email, a.role, why); }}>Revoke</Btn></td></tr>
                ))}
              </tbody>
            </table>
          )}
          <div className="mt-3 text-[length:var(--text-ui-sm)] font-bold">Audit</div>
          <ul className="mt-1 max-h-48 space-y-1 overflow-y-auto text-[length:var(--text-ui-xs)]" data-testid="role-audit">
            {(roles.data?.data.audit ?? []).map((a) => <li key={a.audit_id}><span className="mono">{when(a.at)}</span> · <b>{a.action}</b> {a.role} · {a.email} · by {a.actor}{a.reason ? ` · ${a.reason}` : ""}</li>)}
          </ul>
        </Card>
        <Card title={<span className="flex items-center gap-2"><Database size={15} />Pipeline and serving</span>} testId="pipeline-admin">
          <div className="flex flex-wrap gap-2">
            <Btn variant="primary" icon={<Play size={13} />} busy={busy === "refresh"} data-testid="btn-refresh-job"
              onClick={() => act("refresh", () => send("POST", "/api/admin/refresh"), "Refresh job started", () => runs.reload())}>Run refresh job</Btn>
            <Btn icon={<RefreshCw size={13} />} busy={busy === "sync"} data-testid="btn-serving-sync"
              onClick={() => act("sync", () => send("POST", "/api/admin/serving-sync"), "Serving copy refreshed from gold", () => { status.reload(); bump(); })}>Refresh Lakebase serving copy</Btn>
            <Btn variant="ghost" icon={<RefreshCw size={13} />} onClick={() => { runs.reload(); status.reload(); }}>Reload status</Btn>
          </div>
          <div className="mt-3 text-[length:var(--text-ui-sm)] font-bold">Refresh job runs {runs.data?.data.job_id ? <span className="mono font-normal text-muted-foreground">job {runs.data.data.job_id}</span> : null}</div>
          <ul className="mt-1 space-y-1 text-[length:var(--text-ui-xs)]" data-testid="job-runs">
            {(runs.data?.data.runs ?? []).length === 0 ? <li className="text-muted-foreground">No runs triggered from the app yet.</li> : (runs.data?.data.runs ?? []).map((r) => (
              <li key={r.trigger_id} className="flex flex-wrap items-center gap-2"><span className="mono">{when(r.triggered_at)}</span><Badge tone={r.last_state === "SUCCESS" ? "PASS" : r.last_state === "FAILED" ? "FAIL" : "Pending"}>{r.last_state ?? "PENDING"}</Badge>
                <span>run {r.run_id}</span><span className="text-muted-foreground">by {r.actor}</span>{r.run_page_url && <a className="text-primary hover:underline" href={r.run_page_url} target="_blank" rel="noreferrer">open run</a>}</li>
            ))}
          </ul>
          <div className="mt-3 text-[length:var(--text-ui-sm)] font-bold">Serving syncs</div>
          <ul className="mt-1 space-y-1 text-[length:var(--text-ui-xs)]" data-testid="serving-syncs">
            {(st?.serving_syncs ?? []).map((s) => (
              <li key={s.sync_id}><span className="mono">{when(s.started_at)}</span> · <Badge tone={s.status === "SUCCEEDED" ? "PASS" : s.status === "FAILED" ? "FAIL" : "Pending"}>{s.status}</Badge> · {Object.entries(s.tables ?? {}).map(([k, v]) => `${k.replace("serving_", "")} ${v}`).join(", ")} · {s.actor}{s.error ? ` · ${s.error}` : ""}</li>
            ))}
          </ul>
          {st && (
            <div className="mt-3 grid grid-cols-2 gap-2 text-[length:var(--text-ui-xs)]">
              <div className="rounded-md bg-muted/60 p-2">Lakebase: <b>{st.lakebase.connected ? "connected" : "not connected"}</b>{st.lakebase.last_error ? ` · ${st.lakebase.last_error}` : ""}</div>
              <div className="rounded-md bg-muted/60 p-2">Warehouse <span className="mono">{st.warehouse.warehouse_id}</span>: <b>{st.warehouse.ok ? "ok" : "unavailable"}</b></div>
              <div className="rounded-md bg-muted/60 p-2">Serving copy: <b>{st.serving_ready ? "loaded" : "not loaded"}</b></div>
              <div className="rounded-md bg-muted/60 p-2">Adapters: Teams <b>{st.adapters.teams}</b> · email <b>{st.adapters.email}</b></div>
              <div className="col-span-2 rounded-md bg-muted/60 p-2">Startup <b>{st.startup.state}</b>: {st.startup.steps.map((s) => `${s.step} ${s.ok ? "ok" : "failed"} (${s.seconds}s)`).join(" · ")}</div>
            </div>
          )}
        </Card>
      </div>
      <Card title={<span className="flex items-center gap-2"><SlidersHorizontal size={15} />Exception rule thresholds</span>} testId="rule-config">
        {config.error && <ErrorBanner error={config.error} />}
        <div className="overflow-x-auto">
          <table className="data w-full text-[length:var(--text-ui-sm)]">
            <thead><tr><th>Rule</th><th>Parameter</th><th>Meaning</th><th>Value</th><th /><th /><th>Last change</th></tr></thead>
            <tbody>{(config.data?.data.config ?? []).map((c) => <ConfigRow key={c.rule_code + c.param} c={c} onSaved={() => config.reload()} />)}</tbody>
          </table>
        </div>
        <div className="mt-3 text-[length:var(--text-ui-sm)] font-bold">Threshold history</div>
        <ul className="mt-1 space-y-1 text-[length:var(--text-ui-xs)]" data-testid="config-history">
          {(config.data?.data.history ?? []).length === 0 ? <li className="text-muted-foreground">No changes yet (seed values).</li> : (config.data?.data.history ?? []).map((h) => (
            <li key={h.change_id}><span className="mono">{when(h.at)}</span> · {h.rule_code}.{h.param}: {h.old_value} → <b>{h.new_value}</b> · {h.actor} · {h.reason}</li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
