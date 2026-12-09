export interface StoItem {
  sto_item_key: string; sto_number: string; sto_item: string; document_type: string; transfer_type: string;
  supplying_plant: string; supplying_plant_name: string; supplying_company_code: string; supplying_region: string;
  receiving_plant: string; receiving_plant_name: string; receiving_company_code: string; receiving_region: string; lane: string;
  material: string; material_description: string; division_code: string; division: string; uom: string;
  created_on: string; requested_delivery_date: string | null;
  ordered_qty: number; requested_qty: number; confirmed_qty: number; unconfirmed_qty: number; delivery_qty: number; open_delivery_qty: number;
  shipped_qty: number; received_qty: number; in_transit_qty: number; awaiting_shipment_qty: number; closed_short_qty: number;
  outstanding_transfer_qty: number; billed_qty: number; unbilled_shipped_qty: number;
  lifecycle_status: string; lifecycle_stage_no: number; is_open: boolean; is_deleted: boolean; is_delivery_completed: boolean;
  document_currency: string; unit_price_doc: number | null; fx_rate_to_usd: number | null;
  ordered_value_doc: number | null; shipped_value_doc: number | null; in_transit_value_doc: number | null; awaiting_value_doc: number | null;
  ordered_value_usd: number | null; shipped_value_usd: number | null; received_value_usd: number | null; in_transit_value_usd: number | null;
  awaiting_value_usd: number | null; outstanding_value_usd: number | null; billed_value_doc: number | null; billed_value_usd: number | null;
  first_gi_date: string | null; last_gi_date: string | null; last_gr_date: string | null; in_transit_since: string | null;
  in_transit_age_days: number; ageing_bucket: string; days_past_requested_date: number;
  delivery_count: number; delivery_list: string | null; movement_count: number; reversal_count: number;
  material_document_list: string | null; billing_document_list: string | null; pending_gr_reversal_qty: number;
  last_reversal_date: string | null; balance_ok: boolean; as_of_date: string;
  timeline?: Stage[];
}

export interface Stage {
  stage: string; state: "done" | "partial" | "current" | "pending" | "skipped"; date: string | null; detail: string;
  events: { date: string; label: string; qty: number; ref: string; reversal: boolean; reversed: boolean }[];
}

export interface StoDocument {
  sto_number: string; document_type: string; transfer_type: string; supplying_plant: string; receiving_plant: string; lane: string;
  ordering_company_code: string; created_on: string; document_currency: string; divisions: string; item_count: number; open_item_count: number;
  requested_qty: number; confirmed_qty: number; shipped_qty: number; received_qty: number; in_transit_qty: number; awaiting_shipment_qty: number;
  outstanding_transfer_qty: number; ordered_value_usd: number | null; in_transit_value_usd: number | null; outstanding_value_usd: number | null;
  max_in_transit_age_days: number; document_status: string; delivery_count: number; as_of_date: string;
}

export interface Case {
  case_id: number; case_ref: string; rule_code: string; sto_item_key: string; sto_number: string; sto_item: string;
  supplying_plant: string; receiving_plant: string; lane: string; division: string; transfer_type: string; material: string; material_description: string;
  metric_label: string; metric_value: number; value_usd: number | null; facts: Record<string, unknown>; condition_since: string | null;
  detected_at: string; last_evaluated_at: string; recommended_priority: string; recommended_root_cause: string; recommended_action: string;
  recommended_owner_role: string; decision: string; decision_reason: string | null; decided_by: string | null; decided_at: string | null;
  priority: string; root_cause: string; owner_role: string; owner_email: string | null; status: string; resolution: string | null;
  due_at: string; escalation_level: number; last_reminder_at: string | null; last_activity_at: string; data_source: string; version: number;
}

export interface CaseEvent { event_id: number; case_id: number; event_type: string; actor: string; from_value: string | null; to_value: string | null; reason: string | null; details: Record<string, unknown>; at: string }

export interface Message {
  message_id: number; case_id: number | null; case_ref?: string | null; trigger: string; channel: string; recipient: string; recipient_role: string | null;
  subject: string; body: string; payload: Record<string, unknown>; status: string; adapter_detail: string | null; created_at: string; sent_at: string | null;
}

export interface Rule { rule_code: string; name: string; owner_role: string; summary: string }
