-- Reconciliation: recompute every gold measure straight from the bronze SAP records (independently of silver), next to
-- the "naive" figure a duplicate-prone sum would report. Item grain first, then the measure-level checks.

CREATE OR REPLACE TABLE {{S}}.gold_reconciliation_item COMMENT 'Per STO item reconciliation: each gold quantity next to every SAP source that can reproduce it.' AS
WITH ekko AS (SELECT EBELN, LOEKZ FROM {{S}}.bronze_sap_ekko QUALIFY row_number() OVER (PARTITION BY EBELN ORDER BY _ingest_ts DESC) = 1),
ekpo AS (SELECT EBELN, EBELP, MENGE, LOEKZ FROM {{S}}.bronze_sap_ekpo QUALIFY row_number() OVER (PARTITION BY EBELN, EBELP ORDER BY _ingest_ts DESC) = 1),
req AS (SELECT concat(p.EBELN, '-', p.EBELP) AS k, CASE WHEN p.LOEKZ = 'L' OR h.LOEKZ = 'L' THEN 0 ELSE p.MENGE END AS v
        FROM ekpo p JOIN ekko h ON h.EBELN = p.EBELN),
eket AS (SELECT concat(EBELN, '-', EBELP) AS k, sum(MNG02) AS conf, sum(WAMNG) AS wamng, sum(WEMNG) AS wemng
         FROM (SELECT * FROM {{S}}.bronze_sap_eket QUALIFY row_number() OVER (PARTITION BY EBELN, EBELP, ETENR ORDER BY _ingest_ts DESC) = 1)
         GROUP BY concat(EBELN, '-', EBELP)),
lips_d AS (SELECT * FROM {{S}}.bronze_sap_lips QUALIFY row_number() OVER (PARTITION BY VBELN, POSNR ORDER BY _ingest_ts DESC) = 1),
mains AS (SELECT DISTINCT VBELN, UECHA AS POSNR FROM lips_d WHERE UECHA NOT IN ('', '000000')),
lips AS (SELECT concat(l.VGBEL, '-', lpad(CAST(CAST(l.VGPOS AS INT) AS STRING), 5, '0')) AS k,
                sum(CASE WHEN m.POSNR IS NULL THEN l.LFIMG ELSE 0 END) AS v
         FROM lips_d l LEFT JOIN mains m ON m.VBELN = l.VBELN AND m.POSNR = l.POSNR GROUP BY 1),
lips_naive AS (SELECT concat(VGBEL, '-', lpad(CAST(CAST(VGPOS AS INT) AS STRING), 5, '0')) AS k, sum(LFIMG) AS v
               FROM {{S}}.bronze_sap_lips GROUP BY 1),
md_d AS (SELECT * FROM {{S}}.bronze_sap_matdoc QUALIFY row_number() OVER (PARTITION BY MBLNR, MJAHR, ZEILE ORDER BY _ingest_ts DESC) = 1),
md AS (SELECT concat(d.EBELN, '-', d.EBELP) AS k,
              sum(CASE WHEN r.movement_class = 'GI' THEN d.MENGE * r.quantity_sign ELSE 0 END) AS gi,
              sum(CASE WHEN r.movement_class = 'GR' THEN d.MENGE * r.quantity_sign ELSE 0 END) AS gr
       FROM md_d d JOIN {{S}}.ref_movement_type r ON r.BWART = d.BWART
       WHERE d.EBELN <> '' GROUP BY 1),
md_naive AS (SELECT concat(d.EBELN, '-', d.EBELP) AS k,
                    sum(CASE WHEN r.movement_class = 'GI' THEN d.MENGE * r.quantity_sign ELSE 0 END) AS gi
             FROM {{S}}.bronze_sap_matdoc d JOIN {{S}}.ref_movement_type r ON r.BWART = d.BWART
             WHERE d.EBELN <> '' GROUP BY 1),
ekbe AS (SELECT concat(EBELN, '-', EBELP) AS k,
                sum(CASE WHEN VGABE = '6' THEN CASE WHEN SHKZG = 'H' THEN -MENGE ELSE MENGE END ELSE 0 END) AS gi,
                sum(CASE WHEN VGABE = '1' THEN CASE WHEN SHKZG = 'H' THEN -MENGE ELSE MENGE END ELSE 0 END) AS gr
         FROM (SELECT * FROM {{S}}.bronze_sap_ekbe
               QUALIFY row_number() OVER (PARTITION BY EBELN, EBELP, ZEKKN, VGABE, GJAHR, BELNR, BUZEI ORDER BY _ingest_ts DESC) = 1)
         GROUP BY 1),
vbrk AS (SELECT * FROM {{S}}.bronze_sap_vbrk QUALIFY row_number() OVER (PARTITION BY VBELN ORDER BY _ingest_ts DESC) = 1),
vbrp_d AS (SELECT * FROM {{S}}.bronze_sap_vbrp QUALIFY row_number() OVER (PARTITION BY VBELN, POSNR ORDER BY _ingest_ts DESC) = 1),
vbrp AS (SELECT concat(p.AUBEL, '-', lpad(CAST(CAST(p.AUPOS AS INT) AS STRING), 5, '0')) AS k, sum(p.FKIMG) AS v
         FROM vbrp_d p JOIN vbrk k ON k.VBELN = p.VBELN WHERE k.FKART = 'IV' AND coalesce(k.FKSTO, '') <> 'X' GROUP BY 1),
vbrp_naive AS (SELECT concat(AUBEL, '-', lpad(CAST(CAST(AUPOS AS INT) AS STRING), 5, '0')) AS k, sum(FKIMG) AS v
               FROM {{S}}.bronze_sap_vbrp GROUP BY 1),
j AS (
  SELECT g.sto_item_key, g.sto_number, g.sto_item,
         g.requested_qty AS gold_requested, CAST(coalesce(req.v, 0) AS DECIMAL(13, 3)) AS src_ekpo_requested,
         g.confirmed_qty AS gold_confirmed, CAST(coalesce(eket.conf, 0) AS DECIMAL(13, 3)) AS src_eket_confirmed,
         g.delivery_qty AS gold_delivery, CAST(coalesce(lips.v, 0) AS DECIMAL(13, 3)) AS src_lips_delivery,
         CAST(coalesce(lips_naive.v, 0) AS DECIMAL(13, 3)) AS naive_lips_delivery,
         g.shipped_qty AS gold_shipped, CAST(coalesce(md.gi, 0) AS DECIMAL(13, 3)) AS src_matdoc_gi,
         CAST(coalesce(ekbe.gi, 0) AS DECIMAL(13, 3)) AS src_ekbe_gi, CAST(coalesce(eket.wamng, 0) AS DECIMAL(13, 3)) AS src_eket_issued,
         CAST(coalesce(md_naive.gi, 0) AS DECIMAL(13, 3)) AS naive_matdoc_gi,
         g.received_qty AS gold_received, CAST(coalesce(md.gr, 0) AS DECIMAL(13, 3)) AS src_matdoc_gr,
         CAST(coalesce(ekbe.gr, 0) AS DECIMAL(13, 3)) AS src_ekbe_gr, CAST(coalesce(eket.wemng, 0) AS DECIMAL(13, 3)) AS src_eket_received,
         g.in_transit_qty AS gold_in_transit, CAST(greatest(coalesce(md.gi, 0) - coalesce(md.gr, 0), 0) AS DECIMAL(13, 3)) AS src_in_transit,
         g.billed_qty AS gold_billed, CAST(coalesce(vbrp.v, 0) AS DECIMAL(13, 3)) AS src_vbrp_billed,
         CAST(coalesce(vbrp_naive.v, 0) AS DECIMAL(13, 3)) AS naive_vbrp_billed
  FROM {{S}}.gold_sto_item g
  LEFT JOIN req ON req.k = g.sto_item_key
  LEFT JOIN eket ON eket.k = g.sto_item_key
  LEFT JOIN lips ON lips.k = g.sto_item_key
  LEFT JOIN lips_naive ON lips_naive.k = g.sto_item_key
  LEFT JOIN md ON md.k = g.sto_item_key
  LEFT JOIN md_naive ON md_naive.k = g.sto_item_key
  LEFT JOIN ekbe ON ekbe.k = g.sto_item_key
  LEFT JOIN vbrp ON vbrp.k = g.sto_item_key
  LEFT JOIN vbrp_naive ON vbrp_naive.k = g.sto_item_key
)
SELECT j.*,
       CAST((CASE WHEN gold_requested <> src_ekpo_requested THEN 1 ELSE 0 END)
          + (CASE WHEN gold_confirmed <> src_eket_confirmed THEN 1 ELSE 0 END)
          + (CASE WHEN gold_delivery <> src_lips_delivery THEN 1 ELSE 0 END)
          + (CASE WHEN gold_shipped <> src_matdoc_gi THEN 1 ELSE 0 END)
          + (CASE WHEN gold_shipped <> src_ekbe_gi THEN 1 ELSE 0 END)
          + (CASE WHEN gold_shipped <> src_eket_issued THEN 1 ELSE 0 END)
          + (CASE WHEN gold_received <> src_matdoc_gr THEN 1 ELSE 0 END)
          + (CASE WHEN gold_received <> src_ekbe_gr THEN 1 ELSE 0 END)
          + (CASE WHEN gold_received <> src_eket_received THEN 1 ELSE 0 END)
          + (CASE WHEN gold_in_transit <> src_in_transit THEN 1 ELSE 0 END)
          + (CASE WHEN gold_billed <> src_vbrp_billed THEN 1 ELSE 0 END) AS INT) AS mismatch_count,
       CASE WHEN (gold_requested = src_ekpo_requested AND gold_confirmed = src_eket_confirmed AND gold_delivery = src_lips_delivery
                  AND gold_shipped = src_matdoc_gi AND gold_shipped = src_ekbe_gi AND gold_shipped = src_eket_issued
                  AND gold_received = src_matdoc_gr AND gold_received = src_ekbe_gr AND gold_received = src_eket_received
                  AND gold_in_transit = src_in_transit AND gold_billed = src_vbrp_billed) THEN 'PASS' ELSE 'FAIL' END AS status
FROM j;

CREATE OR REPLACE TABLE {{S}}.gold_reconciliation COMMENT 'Reconciliation of every gold measure against the underlying SAP records (movements by type, PO history, SAP counters, delivery and billing quantities) with PASS/FAIL and the naive figure a duplicate-prone sum would give.' AS
WITH r AS (SELECT * FROM {{S}}.gold_reconciliation_item),
g AS (SELECT * FROM {{S}}.gold_sto_item),
asof AS (SELECT CAST(max(window_to) AS DATE) AS as_of_date FROM {{S}}.ref_extract_control),
md_all AS (SELECT d.*, r.movement_class, r.is_reversal FROM {{S}}.bronze_sap_matdoc d LEFT JOIN {{S}}.ref_movement_type r ON r.BWART = d.BWART),
md_keys AS (SELECT DISTINCT MBLNR, MJAHR, ZEILE, BWART, EBELN, movement_class, is_reversal, SMBLN, SJAHR, SMBLP, MENGE FROM md_all),
rev AS (SELECT k.MBLNR, k.ZEILE, k.MENGE, o.MBLNR AS orig, o.MENGE AS orig_qty, o.BWART AS orig_bwart, m.reverses_bwart, k.BWART
        FROM md_keys k JOIN {{S}}.ref_movement_type m ON m.BWART = k.BWART
        LEFT JOIN md_keys o ON o.MBLNR = k.SMBLN AND o.MJAHR = k.SJAHR AND o.ZEILE = k.SMBLP
        WHERE k.is_reversal),
rev_orig AS (SELECT SMBLN, SJAHR, SMBLP, count(*) AS n FROM md_keys WHERE is_reversal GROUP BY SMBLN, SJAHR, SMBLP),
ekko AS (SELECT * FROM {{S}}.bronze_sap_ekko QUALIFY row_number() OVER (PARTITION BY EBELN ORDER BY _ingest_ts DESC) = 1),
ekpo AS (SELECT * FROM {{S}}.bronze_sap_ekpo QUALIFY row_number() OVER (PARTITION BY EBELN, EBELP ORDER BY _ingest_ts DESC) = 1),
fx AS (SELECT FCURR, max_by(UKURS * TFACT / FFACT, to_date(CAST(99999999 - CAST(GDATU AS BIGINT) AS STRING), 'yyyyMMdd')) AS rate
       FROM {{S}}.bronze_sap_tcurr CROSS JOIN asof
       WHERE KURST = 'M' AND TCURR = 'USD' AND to_date(CAST(99999999 - CAST(GDATU AS BIGINT) AS STRING), 'yyyyMMdd') <= asof.as_of_date
       GROUP BY FCURR),
val AS (SELECT sum(r.src_in_transit * p.NETPR / p.PEINH * CASE WHEN h.WAERS = 'USD' THEN 1 ELSE fx.rate END) AS v
        FROM r JOIN ekpo p ON concat(p.EBELN, '-', p.EBELP) = r.sto_item_key JOIN ekko h ON h.EBELN = p.EBELN
        LEFT JOIN fx ON fx.FCURR = h.WAERS),
awaiting_src AS (SELECT sum(CASE WHEN p.LOEKZ = 'L' OR h.LOEKZ = 'L' OR p.ELIKZ = 'X' THEN 0 ELSE greatest(p.MENGE - r.src_matdoc_gi, 0) END) AS v
                 FROM r JOIN ekpo p ON concat(p.EBELN, '-', p.EBELP) = r.sto_item_key JOIN ekko h ON h.EBELN = p.EBELN),
checks AS (
  SELECT 'ITEM_COUNT' AS check_id, 1 AS check_order, 'STO items' AS measure,
         'Gold item rows vs distinct EBELN/EBELP in EKPO (CDC re-landings collapsed)' AS description,
         CAST((SELECT count(*) FROM g) AS DECIMAL(20, 3)) AS gold_value,
         CAST((SELECT count(DISTINCT EBELN, EBELP) FROM {{S}}.bronze_sap_ekpo) AS DECIMAL(20, 3)) AS source_value,
         'EKPO' AS source_tables, 'count(DISTINCT EBELN, EBELP)' AS source_rule,
         CAST((SELECT count(*) FROM {{S}}.bronze_sap_ekpo) AS DECIMAL(20, 3)) AS naive_value,
         'Counting landed EKPO rows counts every CDC version of a changed item' AS naive_note
  UNION ALL SELECT 'REQ_QTY', 2, 'requested_qty', 'Σ requested vs Σ EKPO.MENGE of the latest version where neither item nor header is deleted',
         (SELECT sum(gold_requested) FROM r), (SELECT sum(src_ekpo_requested) FROM r), 'EKPO, EKKO', 'latest version, LOEKZ <> L',
         CAST((SELECT sum(MENGE) FROM {{S}}.bronze_sap_ekpo) AS DECIMAL(20, 3)), 'Summing all landed versions incl. cancelled items'
  UNION ALL SELECT 'CONF_QTY', 3, 'confirmed_qty', 'Σ confirmed vs Σ EKET.MNG02 (latest schedule-line versions)',
         (SELECT sum(gold_confirmed) FROM r), (SELECT sum(src_eket_confirmed) FROM r), 'EKET', 'Σ MNG02', NULL, NULL
  UNION ALL SELECT 'DLV_QTY', 4, 'delivery_qty', 'Σ in-delivery vs Σ LIPS.LFIMG excluding batch-split main items',
         (SELECT sum(gold_delivery) FROM r), (SELECT sum(src_lips_delivery) FROM r), 'LIPS, LIKP', 'Σ LFIMG where the item is not a batch-split main',
         (SELECT sum(naive_lips_delivery) FROM r), 'Summing every LIPS row counts batch-split main items twice and replayed rows again'
  UNION ALL SELECT 'GI_NET', 5, 'shipped_qty', 'Σ dispatched vs Σ MATDOC GI movements (641/643/351/647 minus 642/644/352/648), deduplicated',
         (SELECT sum(gold_shipped) FROM r), (SELECT sum(src_matdoc_gi) FROM r), 'MATDOC, ref_movement_type', 'Σ MENGE × sign, one row per MBLNR/MJAHR/ZEILE',
         (SELECT sum(naive_matdoc_gi) FROM r), 'Summing every landed MATDOC row applies a replayed reversal twice'
  UNION ALL SELECT 'GI_EKBE', 6, 'shipped_qty', 'Σ dispatched vs Σ EKBE goods issues (VGABE 6, S − H)',
         (SELECT sum(gold_shipped) FROM r), (SELECT sum(src_ekbe_gi) FROM r), 'EKBE', 'VGABE = 6, deduplicated', NULL, NULL
  UNION ALL SELECT 'GI_EKET', 7, 'shipped_qty', 'Σ dispatched vs the SAP-maintained issued counter EKET.WAMNG',
         (SELECT sum(gold_shipped) FROM r), (SELECT sum(src_eket_issued) FROM r), 'EKET', 'Σ WAMNG', NULL, NULL
  UNION ALL SELECT 'GR_NET', 8, 'received_qty', 'Σ received vs Σ MATDOC 101 minus 102 on STO items, deduplicated',
         (SELECT sum(gold_received) FROM r), (SELECT sum(src_matdoc_gr) FROM r), 'MATDOC', 'Σ MENGE × sign, one row per MBLNR/MJAHR/ZEILE',
         CAST((SELECT sum(CASE WHEN movement_class = 'GR' AND NOT is_reversal THEN MENGE ELSE 0 END) FROM md_all WHERE EBELN <> '') AS DECIMAL(20, 3)),
         'Summing GR lines without netting 102 reversals (and with replayed rows)'
  UNION ALL SELECT 'GR_EKBE', 9, 'received_qty', 'Σ received vs Σ EKBE goods receipts (VGABE 1, S − H)',
         (SELECT sum(gold_received) FROM r), (SELECT sum(src_ekbe_gr) FROM r), 'EKBE', 'VGABE = 1, deduplicated', NULL, NULL
  UNION ALL SELECT 'GR_EKET', 10, 'received_qty', 'Σ received vs the SAP-maintained received counter EKET.WEMNG',
         (SELECT sum(gold_received) FROM r), (SELECT sum(src_eket_received) FROM r), 'EKET', 'Σ WEMNG', NULL, NULL
  UNION ALL SELECT 'IN_TRANSIT', 11, 'in_transit_qty', 'Σ in transit vs Σ per item max(MATDOC GI net − GR net, 0)',
         (SELECT sum(gold_in_transit) FROM r), (SELECT sum(src_in_transit) FROM r), 'MATDOC', 'per item GI net − GR net', NULL, NULL
  UNION ALL SELECT 'AWAITING', 12, 'awaiting_shipment_qty', 'Σ awaiting shipment vs Σ open EKPO.MENGE − MATDOC GI net (not deleted, ELIKZ not set)',
         (SELECT sum(awaiting_shipment_qty) FROM g), CAST((SELECT v FROM awaiting_src) AS DECIMAL(20, 3)), 'EKPO, EKKO, MATDOC', 'per item max(MENGE − GI net, 0) on open items', NULL, NULL
  UNION ALL SELECT 'BALANCE', 13, 'quantity bridge', 'Items where requested ≠ received + in transit + awaiting + closed short',
         CAST((SELECT count(*) FROM g WHERE NOT balance_ok) AS DECIMAL(20, 3)), CAST(0 AS DECIMAL(20, 3)), 'gold_sto_item', 'expected 0 items', NULL, NULL
  UNION ALL SELECT 'REV_MATCH', 14, 'reversals', 'Reversal lines whose original exists, has the paired movement type and the same quantity, and is reversed exactly once',
         CAST((SELECT count(*) FROM rev WHERE orig IS NOT NULL AND orig_bwart = reverses_bwart AND orig_qty = MENGE) -
              (SELECT count(*) FROM rev_orig WHERE n > 1) AS DECIMAL(20, 3)),
         CAST((SELECT count(*) FROM rev) AS DECIMAL(20, 3)), 'MATDOC (SMBLN/SJAHR/SMBLP)', 'distinct reversal lines',
         CAST((SELECT count(*) FROM md_all WHERE is_reversal) AS DECIMAL(20, 3)), 'Landed reversal rows incl. the replayed copy (would cancel its original twice)'
  UNION ALL SELECT 'DUP_MOVEMENTS', 15, 'movement lines', 'STO movement lines in silver vs distinct STO lines in MATDOC (replays collapsed; non-STO movements excluded)',
         CAST((SELECT count(*) FROM {{S}}.silver_goods_movement) AS DECIMAL(20, 3)),
         CAST((SELECT count(*) FROM md_keys WHERE EBELN <> '' AND movement_class IS NOT NULL) AS DECIMAL(20, 3)), 'MATDOC', 'distinct MBLNR/MJAHR/ZEILE with EBELN',
         CAST((SELECT count(*) FROM md_all) AS DECIMAL(20, 3)), 'All landed MATDOC rows incl. replays and non-STO movements (601/261)'
  UNION ALL SELECT 'BILLED_QTY', 16, 'billed_qty', 'Σ intercompany billed vs Σ VBRP.FKIMG on IV invoices not cancelled (IVS excluded)',
         (SELECT sum(gold_billed) FROM r), (SELECT sum(src_vbrp_billed) FROM r), 'VBRK, VBRP', 'FKART = IV and FKSTO <> X',
         (SELECT sum(naive_vbrp_billed) FROM r), 'Summing every VBRP row counts the cancelled invoice, its cancellation and a replayed row'
  UNION ALL SELECT 'TYPE_CONSISTENCY', 17, 'transfer_type', 'Items whose derived transfer type disagrees with the document type (UB ↔ Intracompany, NB ↔ Intercompany)',
         CAST((SELECT count(*) FROM g WHERE (document_type = 'UB') <> (transfer_type = 'Intracompany')) AS DECIMAL(20, 3)), CAST(0 AS DECIMAL(20, 3)),
         'EKKO, T001W, T001K', 'expected 0 items', NULL, NULL
  UNION ALL SELECT 'VALUE_USD', 18, 'in_transit_value_usd', 'Σ in-transit value USD vs in-transit qty × EKPO.NETPR / PEINH × TCURR rate at the as-of date',
         CAST((SELECT sum(in_transit_value_usd) FROM g) AS DECIMAL(20, 3)), CAST((SELECT v FROM val) AS DECIMAL(20, 3)), 'EKPO, EKKO, TCURR', 'qty × price / price unit × rate', NULL, NULL
  UNION ALL SELECT 'DOC_ROLLUP', 19, 'document grain', 'Σ in transit at document grain vs item grain (no fan-out between grains)',
         CAST((SELECT sum(in_transit_qty) FROM {{S}}.gold_sto_document) AS DECIMAL(20, 3)), CAST((SELECT sum(in_transit_qty) FROM g) AS DECIMAL(20, 3)),
         'gold_sto_document', 'Σ items', NULL, NULL
  UNION ALL SELECT 'LANE_ROLLUP', 20, 'lane grain', 'Σ outstanding value at lane grain vs item grain',
         CAST((SELECT sum(in_transit_value_usd + awaiting_value_usd) FROM {{S}}.gold_sto_lane) AS DECIMAL(20, 3)),
         CAST((SELECT sum(outstanding_value_usd) FROM g) AS DECIMAL(20, 3)), 'gold_sto_lane', 'Σ items', NULL, NULL
)
SELECT check_id, check_order, measure, description, gold_value, source_value, CAST(gold_value - source_value AS DECIMAL(20, 3)) AS difference,
       CAST(CASE WHEN check_id = 'VALUE_USD' THEN 1 ELSE 0 END AS DECIMAL(20, 3)) AS tolerance,
       CASE WHEN abs(gold_value - source_value) <= CASE WHEN check_id = 'VALUE_USD' THEN 1 ELSE 0 END THEN 'PASS' ELSE 'FAIL' END AS status,
       source_tables, source_rule, naive_value, naive_note, current_timestamp() AS checked_at
FROM checks;
