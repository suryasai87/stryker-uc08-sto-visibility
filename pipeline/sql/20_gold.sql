-- Gold: STO item grain data product, document and lane grains. Every measure is aggregated per source BEFORE joining
-- to the item, so an item with several deliveries / movements / invoices is never fanned out (no double counting).

CREATE OR REPLACE TABLE {{S}}.gold_sto_item COMMENT 'STO item grain data product: requested, confirmed, dispatched, received, in transit, awaiting shipment and outstanding quantities and values, lifecycle status, ageing and traceability to deliveries, material documents and billing.' AS
WITH asof AS (SELECT CAST(max(window_to) AS DATE) AS as_of_date FROM {{S}}.ref_extract_control),
fx AS (
  SELECT f.from_currency, max_by(f.rate, f.valid_from) AS rate
  FROM {{S}}.silver_fx_rate f CROSS JOIN asof
  WHERE f.to_currency = 'USD' AND f.valid_from <= asof.as_of_date
  GROUP BY f.from_currency
),
sch AS (
  SELECT sto_item_key, sum(confirmed_qty) AS confirmed_qty, min(delivery_date) AS requested_delivery_date,
         min(CASE WHEN confirmed_qty < scheduled_qty THEN delivery_date END) AS unconfirmed_delivery_date
  FROM {{S}}.silver_sto_schedule GROUP BY sto_item_key
),
dlv AS (
  SELECT sto_item_key, sum(counted_delivery_qty) AS delivery_qty, count(DISTINCT delivery) AS delivery_count,
         concat_ws(',', array_sort(collect_set(delivery))) AS delivery_list
  FROM {{S}}.silver_delivery_item GROUP BY sto_item_key
),
mv AS (
  SELECT sto_item_key,
         sum(CASE WHEN movement_class = 'GI' THEN signed_qty ELSE 0 END) AS shipped_qty,
         sum(CASE WHEN movement_class = 'GR' THEN signed_qty ELSE 0 END) AS received_qty,
         min(CASE WHEN movement_class = 'GI' AND NOT is_reversal AND NOT is_reversed THEN posting_date END) AS first_gi_date,
         max(CASE WHEN movement_class = 'GI' AND NOT is_reversal AND NOT is_reversed THEN posting_date END) AS last_gi_date,
         max(CASE WHEN movement_class = 'GR' AND NOT is_reversal AND NOT is_reversed THEN posting_date END) AS last_gr_date,
         max(CASE WHEN movement_class = 'GR' AND is_reversal THEN posting_date END) AS last_gr_reversal_date,
         sum(CASE WHEN movement_class = 'GR' AND is_reversal THEN quantity ELSE 0 END) AS gr_reversed_qty,
         max(CASE WHEN is_reversal THEN posting_date END) AS last_reversal_date,
         count(*) AS movement_count,
         sum(CASE WHEN is_reversal THEN 1 ELSE 0 END) AS reversal_count,
         concat_ws(',', array_sort(collect_set(material_document))) AS material_document_list
  FROM {{S}}.silver_goods_movement GROUP BY sto_item_key
),
gi AS (
  SELECT sto_item_key, posting_date,
         sum(quantity) OVER (PARTITION BY sto_item_key ORDER BY posting_date, movement_key
                             ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS cum_qty
  FROM {{S}}.silver_goods_movement
  WHERE movement_class = 'GI' AND NOT is_reversal AND NOT is_reversed
),
fifo AS (
  SELECT gi.sto_item_key, min(gi.posting_date) AS in_transit_since
  FROM gi JOIN mv ON mv.sto_item_key = gi.sto_item_key
  WHERE gi.cum_qty > mv.received_qty
  GROUP BY gi.sto_item_key
),
bill AS (
  SELECT sto_item_key, sum(billed_qty) AS billed_qty, sum(net_value_doc) AS billed_value_doc, sum(net_value_usd) AS billed_value_usd,
         concat_ws(',', array_sort(collect_set(billing_document))) AS billing_document_list
  FROM {{S}}.silver_billing_item WHERE is_effective GROUP BY sto_item_key
),
b AS (
  SELECT i.*, sp.plant_name AS supplying_plant_name, sp.geo_region AS supplying_region,
         rp.plant_name AS receiving_plant_name, rp.geo_region AS receiving_region,
         concat(i.supplying_plant, ' → ', i.receiving_plant) AS lane,
         CAST(coalesce(sch.confirmed_qty, 0) AS DECIMAL(13, 3)) AS confirmed_qty, sch.requested_delivery_date, sch.unconfirmed_delivery_date,
         CAST(coalesce(dlv.delivery_qty, 0) AS DECIMAL(13, 3)) AS delivery_qty,
         CAST(coalesce(dlv.delivery_count, 0) AS INT) AS delivery_count, dlv.delivery_list,
         CAST(coalesce(mv.shipped_qty, 0) AS DECIMAL(13, 3)) AS shipped_qty,
         CAST(coalesce(mv.received_qty, 0) AS DECIMAL(13, 3)) AS received_qty,
         mv.first_gi_date, mv.last_gi_date, mv.last_gr_date, mv.last_gr_reversal_date, mv.last_reversal_date,
         CAST(coalesce(mv.gr_reversed_qty, 0) AS DECIMAL(13, 3)) AS gr_reversed_qty,
         CAST(coalesce(mv.movement_count, 0) AS INT) AS movement_count, CAST(coalesce(mv.reversal_count, 0) AS INT) AS reversal_count,
         mv.material_document_list, fifo.in_transit_since,
         CAST(coalesce(bill.billed_qty, 0) AS DECIMAL(13, 3)) AS billed_qty,
         CAST(coalesce(bill.billed_value_doc, 0) AS DECIMAL(18, 2)) AS billed_value_doc,
         CAST(coalesce(bill.billed_value_usd, 0) AS DECIMAL(18, 2)) AS billed_value_usd, bill.billing_document_list,
         CAST(CASE WHEN i.document_currency = 'USD' THEN 1 ELSE fx.rate END AS DECIMAL(18, 8)) AS fx_rate_to_usd,
         CAST(i.net_price / i.price_unit AS DECIMAL(18, 4)) AS unit_price_doc,
         asof.as_of_date
  FROM {{S}}.silver_sto_item i
  CROSS JOIN asof
  LEFT JOIN {{S}}.silver_plant sp ON sp.plant = i.supplying_plant
  LEFT JOIN {{S}}.silver_plant rp ON rp.plant = i.receiving_plant
  LEFT JOIN sch ON sch.sto_item_key = i.sto_item_key
  LEFT JOIN dlv ON dlv.sto_item_key = i.sto_item_key
  LEFT JOIN mv ON mv.sto_item_key = i.sto_item_key
  LEFT JOIN fifo ON fifo.sto_item_key = i.sto_item_key
  LEFT JOIN bill ON bill.sto_item_key = i.sto_item_key
  LEFT JOIN fx ON fx.from_currency = i.document_currency
),
q AS (
  SELECT b.*,
         CAST(greatest(shipped_qty - received_qty, 0) AS DECIMAL(13, 3)) AS in_transit_qty,
         CAST(CASE WHEN is_deleted OR is_delivery_completed THEN 0 ELSE greatest(requested_qty - shipped_qty, 0) END AS DECIMAL(13, 3)) AS awaiting_shipment_qty,
         CAST(CASE WHEN is_delivery_completed AND NOT is_deleted THEN greatest(requested_qty - shipped_qty, 0) ELSE 0 END AS DECIMAL(13, 3)) AS closed_short_qty,
         CAST(CASE WHEN is_deleted OR is_delivery_completed THEN 0 ELSE greatest(requested_qty - greatest(confirmed_qty, shipped_qty), 0) END AS DECIMAL(13, 3)) AS unconfirmed_qty,
         CAST(greatest(delivery_qty - shipped_qty, 0) AS DECIMAL(13, 3)) AS open_delivery_qty,
         CAST(CASE WHEN transfer_type = 'Intercompany' THEN greatest(shipped_qty - billed_qty, 0) ELSE 0 END AS DECIMAL(13, 3)) AS unbilled_shipped_qty,
         CASE
           WHEN is_deleted AND shipped_qty = 0 THEN 'Cancelled'
           WHEN requested_qty > 0 AND received_qty >= requested_qty THEN 'Completed'
           WHEN is_delivery_completed THEN 'Administratively closed'
           WHEN received_qty > 0 THEN 'Partially received'
           WHEN shipped_qty > 0 AND shipped_qty >= requested_qty THEN 'Fully shipped / in transit'
           WHEN shipped_qty > 0 THEN 'Partially shipped'
           WHEN delivery_qty > 0 THEN 'Delivery created'
           WHEN confirmed_qty > 0 THEN 'Confirmed'
           ELSE 'Created'
         END AS lifecycle_status
  FROM b
)
SELECT q.sto_item_key, q.sto_number, q.sto_item, q.document_type, q.transfer_type,
       q.supplying_plant, q.supplying_plant_name, q.supplying_company_code, q.supplying_region,
       q.receiving_plant, q.receiving_plant_name, q.receiving_company_code, q.receiving_region, q.lane,
       q.material, q.material_description, q.division_code, q.division, q.uom, q.created_on, q.requested_delivery_date,
       CASE WHEN q.unconfirmed_qty > 0 THEN q.unconfirmed_delivery_date END AS unconfirmed_delivery_date,
       q.ordered_qty, q.requested_qty, q.confirmed_qty, q.unconfirmed_qty, q.delivery_qty, q.open_delivery_qty,
       q.shipped_qty, q.received_qty, q.in_transit_qty, q.awaiting_shipment_qty, q.closed_short_qty,
       CAST(q.awaiting_shipment_qty + q.in_transit_qty AS DECIMAL(13, 3)) AS outstanding_transfer_qty,
       q.billed_qty, q.unbilled_shipped_qty,
       q.lifecycle_status, ls.stage_no AS lifecycle_stage_no, ls.is_open, q.is_deleted, q.is_delivery_completed,
       q.document_currency, q.unit_price_doc, q.fx_rate_to_usd,
       CAST(q.requested_qty * q.unit_price_doc AS DECIMAL(18, 2)) AS ordered_value_doc,
       CAST(q.shipped_qty * q.unit_price_doc AS DECIMAL(18, 2)) AS shipped_value_doc,
       CAST(q.in_transit_qty * q.unit_price_doc AS DECIMAL(18, 2)) AS in_transit_value_doc,
       CAST(q.awaiting_shipment_qty * q.unit_price_doc AS DECIMAL(18, 2)) AS awaiting_value_doc,
       CAST(q.requested_qty * q.unit_price_doc * q.fx_rate_to_usd AS DECIMAL(18, 2)) AS ordered_value_usd,
       CAST(q.shipped_qty * q.unit_price_doc * q.fx_rate_to_usd AS DECIMAL(18, 2)) AS shipped_value_usd,
       CAST(q.received_qty * q.unit_price_doc * q.fx_rate_to_usd AS DECIMAL(18, 2)) AS received_value_usd,
       CAST(q.in_transit_qty * q.unit_price_doc * q.fx_rate_to_usd AS DECIMAL(18, 2)) AS in_transit_value_usd,
       CAST(q.awaiting_shipment_qty * q.unit_price_doc * q.fx_rate_to_usd AS DECIMAL(18, 2)) AS awaiting_value_usd,
       CAST((q.awaiting_shipment_qty + q.in_transit_qty) * q.unit_price_doc * q.fx_rate_to_usd AS DECIMAL(18, 2)) AS outstanding_value_usd,
       q.billed_value_doc, q.billed_value_usd,
       q.first_gi_date, q.last_gi_date, q.last_gr_date,
       CASE WHEN q.in_transit_qty > 0 THEN q.in_transit_since END AS in_transit_since,
       CAST(CASE WHEN q.in_transit_qty > 0 THEN datediff(q.as_of_date, q.in_transit_since) ELSE 0 END AS INT) AS in_transit_age_days,
       CASE WHEN q.in_transit_qty <= 0 THEN 'none'
            WHEN datediff(q.as_of_date, q.in_transit_since) <= 7 THEN '0-7 days'
            WHEN datediff(q.as_of_date, q.in_transit_since) <= 14 THEN '8-14 days'
            WHEN datediff(q.as_of_date, q.in_transit_since) <= 30 THEN '15-30 days'
            ELSE '>30 days' END AS ageing_bucket,
       CAST(CASE WHEN q.awaiting_shipment_qty > 0 AND q.requested_delivery_date < q.as_of_date
                 THEN datediff(q.as_of_date, q.requested_delivery_date) ELSE 0 END AS INT) AS days_past_requested_date,
       q.delivery_count, q.delivery_list, q.movement_count, q.reversal_count, q.material_document_list, q.billing_document_list,
       CAST(CASE WHEN q.last_gr_reversal_date IS NOT NULL AND (q.last_gr_date IS NULL OR q.last_gr_date < q.last_gr_reversal_date)
                 THEN least(q.gr_reversed_qty, q.in_transit_qty) ELSE 0 END AS DECIMAL(13, 3)) AS pending_gr_reversal_qty,
       q.last_reversal_date,
       (q.requested_qty = q.received_qty + q.in_transit_qty + q.awaiting_shipment_qty + q.closed_short_qty) AS balance_ok,
       q.as_of_date, current_timestamp() AS built_at
FROM q LEFT JOIN {{S}}.ref_lifecycle_status ls ON ls.status = q.lifecycle_status;

CREATE OR REPLACE TABLE {{S}}.gold_sto_document COMMENT 'STO document grain: item measures summed per STO with the document lifecycle status.' AS
SELECT g.sto_number, max(g.document_type) AS document_type, max(g.transfer_type) AS transfer_type,
       max(g.supplying_plant) AS supplying_plant, max(g.receiving_plant) AS receiving_plant, max(g.lane) AS lane,
       max(i.ordering_company_code) AS ordering_company_code, min(g.created_on) AS created_on, max(g.document_currency) AS document_currency,
       concat_ws(', ', array_sort(collect_set(g.division))) AS divisions,
       CAST(count(*) AS INT) AS item_count, CAST(sum(CASE WHEN g.is_open THEN 1 ELSE 0 END) AS INT) AS open_item_count,
       sum(g.requested_qty) AS requested_qty, sum(g.confirmed_qty) AS confirmed_qty, sum(g.shipped_qty) AS shipped_qty,
       sum(g.received_qty) AS received_qty, sum(g.in_transit_qty) AS in_transit_qty, sum(g.awaiting_shipment_qty) AS awaiting_shipment_qty,
       sum(g.outstanding_transfer_qty) AS outstanding_transfer_qty, sum(g.ordered_value_usd) AS ordered_value_usd,
       sum(g.in_transit_value_usd) AS in_transit_value_usd, sum(g.outstanding_value_usd) AS outstanding_value_usd,
       max(g.in_transit_age_days) AS max_in_transit_age_days,
       CASE
         WHEN bool_and(g.lifecycle_status = 'Cancelled') THEN 'Cancelled'
         WHEN bool_and(g.lifecycle_status IN ('Completed', 'Cancelled')) THEN 'Completed'
         WHEN bool_and(g.lifecycle_status IN ('Completed', 'Administratively closed', 'Cancelled')) THEN 'Administratively closed'
         WHEN sum(g.received_qty) > 0 THEN 'Partially received'
         WHEN sum(g.shipped_qty) > 0 AND sum(g.awaiting_shipment_qty) = 0 THEN 'Fully shipped / in transit'
         WHEN sum(g.shipped_qty) > 0 THEN 'Partially shipped'
         WHEN sum(g.delivery_qty) > 0 THEN 'Delivery created'
         WHEN sum(g.confirmed_qty) > 0 THEN 'Confirmed'
         ELSE 'Created'
       END AS document_status,
       CAST(sum(g.delivery_count) AS INT) AS delivery_count, max(g.as_of_date) AS as_of_date
FROM {{S}}.gold_sto_item g
JOIN {{S}}.silver_sto_item i ON i.sto_item_key = g.sto_item_key
GROUP BY g.sto_number;

CREATE OR REPLACE TABLE {{S}}.gold_sto_lane COMMENT 'Plant-to-plant lane summary (supplying → receiving): volumes, values and in-transit exposure per lane.' AS
SELECT g.lane, g.supplying_plant, max(g.supplying_plant_name) AS supplying_plant_name, g.receiving_plant,
       max(g.receiving_plant_name) AS receiving_plant_name, max(g.transfer_type) AS transfer_type,
       max(sp.latitude) AS supplying_lat, max(sp.longitude) AS supplying_lon, max(rp.latitude) AS receiving_lat, max(rp.longitude) AS receiving_lon,
       CAST(count(DISTINCT g.sto_number) AS INT) AS sto_count, CAST(count(*) AS INT) AS item_count,
       CAST(sum(CASE WHEN g.is_open THEN 1 ELSE 0 END) AS INT) AS open_item_count,
       sum(g.requested_qty) AS requested_qty, sum(g.shipped_qty) AS shipped_qty, sum(g.received_qty) AS received_qty,
       sum(g.in_transit_qty) AS in_transit_qty, sum(g.awaiting_shipment_qty) AS awaiting_shipment_qty,
       sum(g.ordered_value_usd) AS ordered_value_usd, sum(g.in_transit_value_usd) AS in_transit_value_usd,
       sum(g.awaiting_value_usd) AS awaiting_value_usd, max(g.in_transit_age_days) AS max_in_transit_age_days,
       concat_ws(', ', array_sort(collect_set(g.division))) AS divisions
FROM {{S}}.gold_sto_item g
LEFT JOIN {{S}}.silver_plant sp ON sp.plant = g.supplying_plant
LEFT JOIN {{S}}.silver_plant rp ON rp.plant = g.receiving_plant
GROUP BY g.lane, g.supplying_plant, g.receiving_plant;
