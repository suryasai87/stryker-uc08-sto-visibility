-- Silver: conformed, deduplicated, reversal-paired. {{S}} = catalog.schema. Statements end with a semicolon at line end.
-- Dedup rule everywhere: keep the latest landed version per SAP key (QUALIFY row_number() over (... order by _ingest_ts desc) = 1).

CREATE OR REPLACE TABLE {{S}}.silver_plant COMMENT 'Conformed plants with company code (via T001K), company currency, geo region and coordinates.' AS
WITH w AS (SELECT * FROM {{S}}.bronze_sap_t001w QUALIFY row_number() OVER (PARTITION BY WERKS ORDER BY _ingest_ts DESC) = 1),
k AS (SELECT * FROM {{S}}.bronze_sap_t001k QUALIFY row_number() OVER (PARTITION BY BWKEY ORDER BY _ingest_ts DESC) = 1),
c AS (SELECT * FROM {{S}}.bronze_sap_t001 QUALIFY row_number() OVER (PARTITION BY BUKRS ORDER BY _ingest_ts DESC) = 1)
SELECT w.WERKS AS plant, w.NAME1 AS plant_name, w.ORT01 AS city, w.LAND1 AS country, w.REGIO AS region_code,
       k.BUKRS AS company_code, c.BUTXT AS company_name, c.WAERS AS company_currency,
       CASE WHEN w.LAND1 IN ('US', 'CA', 'MX', 'BR', 'AR', 'CL', 'CO') THEN 'Americas'
            WHEN w.LAND1 IN ('JP', 'CN', 'AU', 'NZ', 'IN', 'SG', 'KR', 'MY', 'TH') THEN 'APAC'
            ELSE 'EMEA' END AS geo_region,
       w.KUNNR AS plant_customer, w.LIFNR AS plant_vendor, g.latitude, g.longitude, g.plant_role
FROM w LEFT JOIN k ON k.BWKEY = w.BWKEY LEFT JOIN c ON c.BUKRS = k.BUKRS
LEFT JOIN {{S}}.ref_plant_geo g ON g.WERKS = w.WERKS;

CREATE OR REPLACE TABLE {{S}}.silver_material COMMENT 'Conformed materials with English description and division (business unit) text.' AS
WITH m AS (SELECT * FROM {{S}}.bronze_sap_mara QUALIFY row_number() OVER (PARTITION BY MATNR ORDER BY _ingest_ts DESC) = 1),
t AS (SELECT * FROM {{S}}.bronze_sap_makt WHERE SPRAS = 'E' QUALIFY row_number() OVER (PARTITION BY MATNR ORDER BY _ingest_ts DESC) = 1),
d AS (SELECT * FROM {{S}}.bronze_sap_tspat WHERE SPRAS = 'E' QUALIFY row_number() OVER (PARTITION BY SPART ORDER BY _ingest_ts DESC) = 1)
SELECT m.MATNR AS material, t.MAKTX AS material_description, m.MTART AS material_type, m.MATKL AS material_group,
       m.MEINS AS base_uom, m.SPART AS division_code, d.VTEXT AS division, m.PRDHA AS product_hierarchy,
       m.BRGEW AS gross_weight, m.GEWEI AS weight_unit
FROM m LEFT JOIN t ON t.MATNR = m.MATNR LEFT JOIN d ON d.SPART = m.SPART;

CREATE OR REPLACE TABLE {{S}}.silver_fx_rate COMMENT 'Conformed average exchange rates (TCURR type M) with the inverted SAP date decoded and ratios applied.' AS
SELECT FCURR AS from_currency, TCURR AS to_currency,
       to_date(CAST(99999999 - CAST(GDATU AS BIGINT) AS STRING), 'yyyyMMdd') AS valid_from,
       CAST(UKURS * TFACT / FFACT AS DECIMAL(18, 8)) AS rate
FROM {{S}}.bronze_sap_tcurr
WHERE KURST = 'M'
QUALIFY row_number() OVER (PARTITION BY FCURR, TCURR, GDATU ORDER BY _ingest_ts DESC) = 1;

CREATE OR REPLACE TABLE {{S}}.silver_sto_item COMMENT 'Conformed STO items: latest EKPO version joined to the latest EKKO, with supplying/receiving company codes and the derived transfer type.' AS
WITH h AS (SELECT * FROM {{S}}.bronze_sap_ekko QUALIFY row_number() OVER (PARTITION BY EBELN ORDER BY _ingest_ts DESC) = 1),
pv AS (SELECT EBELN, EBELP, count(*) AS versions FROM {{S}}.bronze_sap_ekpo GROUP BY EBELN, EBELP),
p AS (SELECT * FROM {{S}}.bronze_sap_ekpo QUALIFY row_number() OVER (PARTITION BY EBELN, EBELP ORDER BY _ingest_ts DESC) = 1)
SELECT concat(p.EBELN, '-', p.EBELP) AS sto_item_key, p.EBELN AS sto_number, p.EBELP AS sto_item,
       h.BSART AS document_type, h.BUKRS AS ordering_company_code, h.RESWK AS supplying_plant, p.WERKS AS receiving_plant,
       sp.company_code AS supplying_company_code, rp.company_code AS receiving_company_code,
       CASE WHEN sp.company_code = rp.company_code THEN 'Intracompany' ELSE 'Intercompany' END AS transfer_type,
       h.BEDAT AS created_on, h.ERNAM AS created_by, h.WAERS AS document_currency, h.EKGRP AS purchasing_group,
       p.MATNR AS material, m.material_description, m.division_code, m.division,
       p.MENGE AS ordered_qty, p.MEINS AS uom, p.NETPR AS net_price, p.PEINH AS price_unit,
       CASE WHEN h.LOEKZ = 'L' THEN 'L' ELSE p.LOEKZ END AS deletion_indicator, p.ELIKZ AS delivery_completed_indicator,
       (p.LOEKZ = 'L' OR h.LOEKZ = 'L') AS is_deleted, (p.ELIKZ = 'X') AS is_delivery_completed,
       CASE WHEN p.LOEKZ = 'L' OR h.LOEKZ = 'L' THEN CAST(0 AS DECIMAL(13, 3)) ELSE p.MENGE END AS requested_qty,
       p.AEDAT AS changed_on, CAST(pv.versions AS INT) AS source_versions, p._extract_batch AS source_batch
FROM p
JOIN h ON h.EBELN = p.EBELN
JOIN pv ON pv.EBELN = p.EBELN AND pv.EBELP = p.EBELP
LEFT JOIN {{S}}.silver_plant sp ON sp.plant = h.RESWK
LEFT JOIN {{S}}.silver_plant rp ON rp.plant = p.WERKS
LEFT JOIN {{S}}.silver_material m ON m.material = p.MATNR;

CREATE OR REPLACE TABLE {{S}}.silver_sto_schedule COMMENT 'Conformed STO schedule lines (latest EKET version).' AS
SELECT concat(EBELN, '-', EBELP) AS sto_item_key, EBELN AS sto_number, EBELP AS sto_item, ETENR AS schedule_line,
       EINDT AS delivery_date, SLFDT AS stat_delivery_date, MENGE AS scheduled_qty, MNG02 AS confirmed_qty,
       WAMNG AS sap_issued_qty, WEMNG AS sap_received_qty
FROM {{S}}.bronze_sap_eket
QUALIFY row_number() OVER (PARTITION BY EBELN, EBELP, ETENR ORDER BY _ingest_ts DESC) = 1;

CREATE OR REPLACE TABLE {{S}}.silver_delivery_item COMMENT 'Conformed delivery items (LIPS + LIKP, latest versions) with the STO reference normalised and batch-split main items flagged as not counted.' AS
WITH i AS (SELECT * FROM {{S}}.bronze_sap_lips QUALIFY row_number() OVER (PARTITION BY VBELN, POSNR ORDER BY _ingest_ts DESC) = 1),
h AS (SELECT * FROM {{S}}.bronze_sap_likp QUALIFY row_number() OVER (PARTITION BY VBELN ORDER BY _ingest_ts DESC) = 1),
mains AS (SELECT DISTINCT VBELN, UECHA AS POSNR FROM i WHERE UECHA IS NOT NULL AND UECHA <> '000000' AND UECHA <> '')
SELECT i.VBELN AS delivery, i.POSNR AS delivery_item,
       concat(i.VGBEL, '-', lpad(CAST(CAST(i.VGPOS AS INT) AS STRING), 5, '0')) AS sto_item_key,
       i.VGBEL AS sto_number, lpad(CAST(CAST(i.VGPOS AS INT) AS STRING), 5, '0') AS sto_item,
       h.LFART AS delivery_type, i.PSTYV AS item_category, i.MATNR AS material, i.WERKS AS supplying_plant, i.CHARG AS batch,
       i.LFIMG AS delivery_qty_raw, i.MEINS AS uom, i.UECHA AS higher_level_item,
       (mains.POSNR IS NOT NULL) AS is_batch_split_main,
       (i.UECHA IS NOT NULL AND i.UECHA <> '000000' AND i.UECHA <> '') AS is_batch_split_sub,
       CASE WHEN mains.POSNR IS NOT NULL THEN CAST(0 AS DECIMAL(13, 3)) ELSE i.LFIMG END AS counted_delivery_qty,
       h.ERDAT AS created_on, h.LFDAT AS planned_delivery_date, h.WADAT AS planned_gi_date, h.WADAT_IST AS actual_gi_date,
       h.WBSTK AS goods_movement_status,
       CASE h.TRATY WHEN '0001' THEN 'Road' WHEN '0004' THEN 'Sea' WHEN '0006' THEN 'Air' ELSE h.TRATY END AS transport_type,
       h.BOLNR AS bill_of_lading
FROM i JOIN h ON h.VBELN = i.VBELN
LEFT JOIN mains ON mains.VBELN = i.VBELN AND mains.POSNR = i.POSNR
WHERE i.VGTYP = 'V';

CREATE OR REPLACE TABLE {{S}}.silver_goods_movement COMMENT 'STO goods movements: MATDOC deduplicated by document key, classified by ref_movement_type, signed, and each reversal paired with the one line it cancels.' AS
WITH copies AS (SELECT MBLNR, MJAHR, ZEILE, count(*) AS landed FROM {{S}}.bronze_sap_matdoc GROUP BY MBLNR, MJAHR, ZEILE),
md AS (SELECT * FROM {{S}}.bronze_sap_matdoc QUALIFY row_number() OVER (PARTITION BY MBLNR, MJAHR, ZEILE ORDER BY _ingest_ts DESC) = 1),
sto AS (SELECT sto_number, sto_item FROM {{S}}.silver_sto_item),
cls AS (
  SELECT md.*, r.movement_name, r.movement_class, r.procedure, r.quantity_sign, r.is_reversal, c.landed
  FROM md
  JOIN {{S}}.ref_movement_type r ON r.BWART = md.BWART AND r.movement_class IS NOT NULL
  JOIN sto ON sto.sto_number = md.EBELN AND sto.sto_item = md.EBELP
  JOIN copies c ON c.MBLNR = md.MBLNR AND c.MJAHR = md.MJAHR AND c.ZEILE = md.ZEILE
),
rev AS (
  SELECT concat(SMBLN, '/', SJAHR, '/', SMBLP) AS original_key,
         min(concat(MBLNR, '/', MJAHR, '/', ZEILE)) AS reversal_key
  FROM cls WHERE is_reversal GROUP BY concat(SMBLN, '/', SJAHR, '/', SMBLP)
)
SELECT concat(cls.MBLNR, '/', cls.MJAHR, '/', cls.ZEILE) AS movement_key, cls.MBLNR AS material_document, cls.MJAHR AS doc_year,
       cls.ZEILE AS doc_line, cls.BWART AS movement_type, cls.movement_name, cls.movement_class, cls.procedure,
       concat(cls.EBELN, '-', cls.EBELP) AS sto_item_key, cls.EBELN AS sto_number, cls.EBELP AS sto_item,
       nullif(cls.VBELN_IM, '') AS delivery, nullif(cls.VBELP_IM, '') AS delivery_item, cls.MATNR AS material,
       cls.WERKS AS plant, cls.CHARG AS batch, cls.MENGE AS quantity, cls.quantity_sign,
       CAST(cls.MENGE * cls.quantity_sign AS DECIMAL(13, 3)) AS signed_qty,
       cls.DMBTR AS amount_local, cls.WAERS AS local_currency, cls.BUDAT AS posting_date, cls.CPUDT AS entry_date,
       cls.is_reversal,
       CASE WHEN cls.is_reversal THEN concat(cls.SMBLN, '/', cls.SJAHR, '/', cls.SMBLP) END AS reverses_movement_key,
       rev.reversal_key AS reversed_by_movement_key,
       (rev.reversal_key IS NOT NULL) AS is_reversed,
       (cls.XAUTO = 'X') AS is_auto_line,
       CAST(cls.landed AS INT) AS landed_copies
FROM cls
LEFT JOIN rev ON rev.original_key = concat(cls.MBLNR, '/', cls.MJAHR, '/', cls.ZEILE);

CREATE OR REPLACE TABLE {{S}}.silver_po_history COMMENT 'Deduplicated EKBE purchase-order history for STO items, signed (S posting +, H reversal -).' AS
SELECT concat_ws('/', EBELN, EBELP, ZEKKN, VGABE, GJAHR, BELNR, BUZEI) AS history_key,
       concat(EBELN, '-', EBELP) AS sto_item_key, EBELN AS sto_number, EBELP AS sto_item,
       VGABE AS event_type, BEWTP AS history_category, BWART AS movement_type, BELNR AS material_document, BUZEI AS doc_line,
       BUDAT AS posting_date, MENGE AS quantity,
       CAST(CASE WHEN SHKZG = 'H' THEN -MENGE ELSE MENGE END AS DECIMAL(13, 3)) AS signed_qty,
       nullif(VBELN_ST, '') AS delivery, WERKS AS plant
FROM {{S}}.bronze_sap_ekbe
QUALIFY row_number() OVER (PARTITION BY EBELN, EBELP, ZEKKN, VGABE, GJAHR, BELNR, BUZEI ORDER BY _ingest_ts DESC) = 1;

CREATE OR REPLACE TABLE {{S}}.silver_billing_item COMMENT 'Intercompany billing items (VBRP + VBRK, deduplicated) with cancelled originals and cancellation documents flagged as not effective.' AS
WITH k AS (SELECT * FROM {{S}}.bronze_sap_vbrk QUALIFY row_number() OVER (PARTITION BY VBELN ORDER BY _ingest_ts DESC) = 1),
p AS (SELECT * FROM {{S}}.bronze_sap_vbrp QUALIFY row_number() OVER (PARTITION BY VBELN, POSNR ORDER BY _ingest_ts DESC) = 1),
fx AS (SELECT * FROM {{S}}.silver_fx_rate WHERE to_currency = 'USD'),
j AS (
  SELECT p.*, k.FKART, k.FKDAT, k.BUKRS, k.WAERK, k.FKSTO,
         CASE WHEN k.WAERK = 'USD' THEN CAST(1 AS DECIMAL(18, 8)) ELSE fx.rate END AS usd_rate
  FROM p JOIN k ON k.VBELN = p.VBELN
  LEFT JOIN fx ON fx.from_currency = k.WAERK AND fx.valid_from <= k.FKDAT
  QUALIFY row_number() OVER (PARTITION BY p.VBELN, p.POSNR ORDER BY fx.valid_from DESC NULLS LAST) = 1
)
SELECT VBELN AS billing_document, POSNR AS billing_item, FKART AS billing_type, FKDAT AS billing_date,
       BUKRS AS billing_company_code,
       concat(AUBEL, '-', lpad(CAST(CAST(AUPOS AS INT) AS STRING), 5, '0')) AS sto_item_key,
       AUBEL AS sto_number, lpad(CAST(CAST(AUPOS AS INT) AS STRING), 5, '0') AS sto_item,
       VGBEL AS delivery, VGPOS AS delivery_item, MATNR AS material, FKIMG AS billed_qty, NETWR AS net_value_doc,
       WAERK AS document_currency, CAST(NETWR * usd_rate AS DECIMAL(18, 2)) AS net_value_usd,
       (FKSTO = 'X') AS is_cancelled, (FKART = 'IVS') AS is_cancellation,
       (FKART = 'IV' AND coalesce(FKSTO, '') <> 'X') AS is_effective
FROM j;
