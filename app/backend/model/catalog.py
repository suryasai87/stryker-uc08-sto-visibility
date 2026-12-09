"""Single source of truth for every table this use case owns.

Used by: the medallion build (DDL + UC comments), the refresh job, the app's data-model endpoint (domains, primary
keys, declared logical relationships) and the tests. Pure Python, no third-party imports, so a serverless job can load
it as well as the app.

Bronze and reference tables carry explicit types (they are created with DDL, then loaded). Silver and gold tables are
built by CTAS from `pipeline/sql/*.sql`; their columns here only carry comments, applied with one ALTER per table.
"""
from __future__ import annotations

UC_SCHEMA = "stryker_uc08_sto_visibility"
PG_SCHEMA = "stryker_uc08_sto_visibility"

META_COLS = [
    ("_extract_batch", "STRING", "Extract batch id that landed this row (see ref_extract_control); overlapping delta windows can land the same SAP record twice"),
    ("_ingest_ts", "TIMESTAMP", "Ingestion timestamp of this row version; silver keeps the latest version per SAP key"),
]


def _b(name, comment, pk, cols, domain, source="SAP S/4HANA"):
    return {"name": name, "layer": "bronze", "comment": comment, "primary_key": pk, "domain": domain,
            "source": source, "columns": [(c, t, d) for c, t, d in cols] + META_COLS}


def _r(name, comment, pk, cols, domain):
    return {"name": name, "layer": "reference", "comment": comment, "primary_key": pk, "domain": domain,
            "source": "Governed reference (this repo)", "columns": [(c, t, d) for c, t, d in cols]}


def _d(name, layer, comment, pk, cols, domain):
    return {"name": name, "layer": layer, "comment": comment, "primary_key": pk, "domain": domain,
            "source": "Derived", "columns": [(c, None, d) for c, d in cols]}


# ---------------------------------------------------------------------------------------------------------------------
# Bronze: SAP extracts as landed (real SAP field names; ≤100 rows each)
# ---------------------------------------------------------------------------------------------------------------------
BRONZE = [
    _b("bronze_sap_t001", "SAP T001 company codes as landed. Company code = legal entity; drives intra- vs intercompany classification.",
       ["BUKRS"], [
           ("BUKRS", "STRING", "Company code (legal entity)"),
           ("BUTXT", "STRING", "Company name"),
           ("ORT01", "STRING", "City"),
           ("LAND1", "STRING", "Country key (ISO 3166-1 alpha-2)"),
           ("WAERS", "STRING", "Company code (local) currency"),
           ("SPRAS", "STRING", "Language key"),
       ], "Organisation"),
    _b("bronze_sap_t001k", "SAP T001K valuation area to company code assignment as landed. Plant → company code goes T001W.BWKEY → T001K.BUKRS.",
       ["BWKEY"], [
           ("BWKEY", "STRING", "Valuation area (equals the plant when valuation is at plant level)"),
           ("BUKRS", "STRING", "Company code the valuation area belongs to"),
       ], "Organisation"),
    _b("bronze_sap_t001w", "SAP T001W plants as landed: global Stryker manufacturing plants and distribution centres that supply or receive STOs.",
       ["WERKS"], [
           ("WERKS", "STRING", "Plant"),
           ("NAME1", "STRING", "Plant name"),
           ("ORT01", "STRING", "City"),
           ("LAND1", "STRING", "Country key"),
           ("REGIO", "STRING", "Region / state / province"),
           ("BWKEY", "STRING", "Valuation area (→ T001K → company code)"),
           ("KUNNR", "STRING", "Customer number of the plant (sold-to on intercompany deliveries and billing)"),
           ("LIFNR", "STRING", "Vendor number of the plant (supplier on intercompany STOs)"),
           ("VKORG", "STRING", "Sales organisation used when this plant ships an STO"),
       ], "Organisation"),
    _b("bronze_sap_tspat", "SAP TSPAT division texts as landed. Division (MARA.SPART) is the Stryker business-unit dimension; nothing is filtered by it.",
       ["SPRAS", "SPART"], [
           ("SPRAS", "STRING", "Language key"),
           ("SPART", "STRING", "Division"),
           ("VTEXT", "STRING", "Division description"),
       ], "Material"),
    _b("bronze_sap_mara", "SAP MARA general material data as landed (Stryker implants, instruments and capital equipment).",
       ["MATNR"], [
           ("MATNR", "STRING", "Material number (catalogue number)"),
           ("MTART", "STRING", "Material type (FERT finished product, HAWA trading good)"),
           ("MATKL", "STRING", "Material group"),
           ("MEINS", "STRING", "Base unit of measure"),
           ("SPART", "STRING", "Division (OR Orthopaedics, MS MedSurg, NT Neurotechnology)"),
           ("PRDHA", "STRING", "Product hierarchy"),
           ("BRGEW", "DECIMAL(13,3)", "Gross weight per base unit"),
           ("GEWEI", "STRING", "Weight unit"),
           ("ERSDA", "DATE", "Created on"),
       ], "Material"),
    _b("bronze_sap_makt", "SAP MAKT material descriptions as landed.",
       ["MATNR", "SPRAS"], [
           ("MATNR", "STRING", "Material number"),
           ("SPRAS", "STRING", "Language key"),
           ("MAKTX", "STRING", "Material description"),
       ], "Material"),
    _b("bronze_sap_marc", "SAP MARC plant data for material as landed: which plant makes (E) or receives by stock transfer (F/SOBSL 40) each material.",
       ["MATNR", "WERKS"], [
           ("MATNR", "STRING", "Material number"),
           ("WERKS", "STRING", "Plant"),
           ("BESKZ", "STRING", "Procurement type (E in-house production, F external procurement)"),
           ("SOBSL", "STRING", "Special procurement type (40 = stock transfer from another plant)"),
           ("DISPO", "STRING", "MRP controller"),
           ("PRCTR", "STRING", "Profit centre"),
       ], "Material"),
    _b("bronze_sap_ekko", "SAP EKKO purchasing document header as landed: stock transport orders (BSART UB intracompany, NB with supplying plant intercompany).",
       ["EBELN"], [
           ("EBELN", "STRING", "Purchasing document number (STO number)"),
           ("BUKRS", "STRING", "Company code of the ordering (receiving) entity"),
           ("BSTYP", "STRING", "Purchasing document category (F = purchase order)"),
           ("BSART", "STRING", "Document type (UB stock transport order, NB standard PO used cross-company)"),
           ("LOEKZ", "STRING", "Deletion indicator at header (L = deleted)"),
           ("AEDAT", "DATE", "Last changed on"),
           ("ERNAM", "STRING", "Created by (SAP user / batch id)"),
           ("LIFNR", "STRING", "Vendor = supplying plant's vendor (intercompany only)"),
           ("RESWK", "STRING", "Supplying (issuing) plant"),
           ("EKORG", "STRING", "Purchasing organisation"),
           ("EKGRP", "STRING", "Purchasing group"),
           ("WAERS", "STRING", "Document currency"),
           ("BEDAT", "DATE", "Purchasing document date (STO created)"),
       ], "Stock transport orders"),
    _b("bronze_sap_ekpo", "SAP EKPO purchasing document items as landed (CDC: a changed item lands again with a newer _ingest_ts).",
       ["EBELN", "EBELP"], [
           ("EBELN", "STRING", "STO number"),
           ("EBELP", "STRING", "STO item (5 digits)"),
           ("BUKRS", "STRING", "Company code"),
           ("LOEKZ", "STRING", "Deletion indicator (L = item cancelled)"),
           ("MATNR", "STRING", "Material number"),
           ("TXZ01", "STRING", "Short text"),
           ("WERKS", "STRING", "Receiving plant"),
           ("LGORT", "STRING", "Receiving storage location"),
           ("MATKL", "STRING", "Material group"),
           ("MENGE", "DECIMAL(13,3)", "Ordered quantity"),
           ("MEINS", "STRING", "Order unit"),
           ("NETPR", "DECIMAL(15,2)", "Net price in document currency (valuation price for UB, transfer price for intercompany)"),
           ("PEINH", "INT", "Price unit (NETPR is per PEINH units)"),
           ("NETWR", "DECIMAL(15,2)", "Net order value in document currency"),
           ("PSTYP", "STRING", "Item category (7 = stock transfer, 0 = standard used cross-company)"),
           ("ELIKZ", "STRING", "Delivery completed indicator (X = no further deliveries expected)"),
           ("UNTTO", "DECIMAL(3,1)", "Under-delivery tolerance %"),
           ("AEDAT", "DATE", "Item changed on"),
       ], "Stock transport orders"),
    _b("bronze_sap_eket", "SAP EKET scheduling agreement / STO schedule lines as landed, incl. the ATP-committed quantity and SAP's own issued/received counters.",
       ["EBELN", "EBELP", "ETENR"], [
           ("EBELN", "STRING", "STO number"),
           ("EBELP", "STRING", "STO item"),
           ("ETENR", "STRING", "Schedule line number"),
           ("EINDT", "DATE", "Item delivery date (requested arrival)"),
           ("SLFDT", "DATE", "Statistics-relevant delivery date"),
           ("MENGE", "DECIMAL(13,3)", "Scheduled quantity"),
           ("MNG02", "DECIMAL(13,3)", "Committed (ATP-confirmed) quantity"),
           ("WAMNG", "DECIMAL(13,3)", "Issued quantity (SAP cumulative GI counter)"),
           ("WEMNG", "DECIMAL(13,3)", "Quantity of goods received (SAP cumulative GR counter)"),
       ], "Stock transport orders"),
    _b("bronze_sap_ekbe", "SAP EKBE purchasing document history as landed: one row per goods issue (VGABE 6) and goods receipt (VGABE 1) against an STO item.",
       ["EBELN", "EBELP", "ZEKKN", "VGABE", "GJAHR", "BELNR", "BUZEI"], [
           ("EBELN", "STRING", "STO number"),
           ("EBELP", "STRING", "STO item"),
           ("ZEKKN", "STRING", "Account assignment sequence"),
           ("VGABE", "STRING", "Transaction / event type (1 goods receipt, 6 goods issue for stock transfer)"),
           ("GJAHR", "STRING", "Material document year"),
           ("BELNR", "STRING", "Material document number"),
           ("BUZEI", "STRING", "Material document item"),
           ("BEWTP", "STRING", "PO history category (E goods receipt, U goods issue)"),
           ("BWART", "STRING", "Movement type"),
           ("BUDAT", "DATE", "Posting date"),
           ("MENGE", "DECIMAL(13,3)", "Quantity"),
           ("SHKZG", "STRING", "Debit/credit from the PO-history view (S posting, H reversal)"),
           ("DMBTR", "DECIMAL(15,2)", "Amount in local currency"),
           ("WAERS", "STRING", "Local currency"),
           ("MATNR", "STRING", "Material number"),
           ("WERKS", "STRING", "Plant of the posting"),
           ("VBELN_ST", "STRING", "Delivery (stock transfer) the movement was posted for"),
           ("VBELP_ST", "STRING", "Delivery item"),
       ], "Movements & history"),
    _b("bronze_sap_likp", "SAP LIKP outbound delivery header as landed (NL replenishment delivery intracompany, NLCC intercompany).",
       ["VBELN"], [
           ("VBELN", "STRING", "Delivery number"),
           ("LFART", "STRING", "Delivery type (NL intracompany, NLCC cross-company)"),
           ("VSTEL", "STRING", "Shipping point"),
           ("VKORG", "STRING", "Sales organisation"),
           ("KUNNR", "STRING", "Ship-to = receiving plant's customer number"),
           ("ERDAT", "DATE", "Delivery created on"),
           ("LFDAT", "DATE", "Planned delivery (arrival) date"),
           ("WADAT", "DATE", "Planned goods issue date"),
           ("WADAT_IST", "DATE", "Actual goods issue date (null until posted)"),
           ("WBSTK", "STRING", "Total goods movement status (A not yet, B partially, C completely processed)"),
           ("TRATY", "STRING", "Means of transport type (0001 road, 0004 sea, 0006 air)"),
           ("BOLNR", "STRING", "Bill of lading / airway bill"),
           ("BTGEW", "DECIMAL(15,3)", "Total weight"),
           ("GEWEI", "STRING", "Weight unit"),
       ], "Deliveries"),
    _b("bronze_sap_lips", "SAP LIPS delivery items as landed. Batch-split main items (with sub-items UECHA) carry the cumulative quantity and are not goods-movement relevant.",
       ["VBELN", "POSNR"], [
           ("VBELN", "STRING", "Delivery number"),
           ("POSNR", "STRING", "Delivery item (6 digits; 9000xx = batch-split sub-item)"),
           ("PSTYV", "STRING", "Delivery item category (NLN intracompany, NLC cross-company)"),
           ("MATNR", "STRING", "Material number"),
           ("ARKTX", "STRING", "Item description"),
           ("WERKS", "STRING", "Supplying plant"),
           ("LGORT", "STRING", "Issuing storage location"),
           ("CHARG", "STRING", "Batch (lot)"),
           ("LFIMG", "DECIMAL(13,3)", "Actual delivery quantity"),
           ("MEINS", "STRING", "Base unit"),
           ("VGBEL", "STRING", "Reference document = STO number"),
           ("VGPOS", "STRING", "Reference item = STO item (6 digits, normalised to 5 in silver)"),
           ("VGTYP", "STRING", "Reference document category (V = purchase order)"),
           ("UECHA", "STRING", "Higher-level item of a batch-split sub-item (000000 when none)"),
           ("KCMENG", "DECIMAL(13,3)", "Cumulative batch quantity of all split items (on the main item)"),
       ], "Deliveries"),
    _b("bronze_sap_matdoc", "SAP MATDOC material document lines as landed: STO goods issues (641/643/351/647), receipts (101), reversals (642/644/102) plus unrelated movements.",
       ["MBLNR", "MJAHR", "ZEILE"], [
           ("MBLNR", "STRING", "Material document number"),
           ("MJAHR", "STRING", "Material document year"),
           ("ZEILE", "STRING", "Material document item"),
           ("BWART", "STRING", "Movement type"),
           ("XAUTO", "STRING", "Item automatically created (X = system-generated receiving line of a one-step 647)"),
           ("MATNR", "STRING", "Material number"),
           ("WERKS", "STRING", "Plant of the posting"),
           ("LGORT", "STRING", "Storage location"),
           ("CHARG", "STRING", "Batch"),
           ("SHKZG", "STRING", "Debit/credit indicator (S receipt, H issue)"),
           ("MENGE", "DECIMAL(13,3)", "Quantity in base unit (always positive; direction from movement type)"),
           ("MEINS", "STRING", "Base unit"),
           ("DMBTR", "DECIMAL(15,2)", "Amount in local currency"),
           ("WAERS", "STRING", "Local currency"),
           ("BUKRS", "STRING", "Company code of the posting plant"),
           ("EBELN", "STRING", "STO number (empty for movements unrelated to an STO)"),
           ("EBELP", "STRING", "STO item"),
           ("VBELN_IM", "STRING", "Delivery the movement was posted for"),
           ("VBELP_IM", "STRING", "Delivery item"),
           ("SMBLN", "STRING", "Reversed material document (on reversal lines)"),
           ("SJAHR", "STRING", "Year of the reversed material document"),
           ("SMBLP", "STRING", "Item of the reversed material document"),
           ("UMWRK", "STRING", "Receiving plant of a transfer"),
           ("BUDAT", "DATE", "Posting date"),
           ("CPUDT", "DATE", "Entry date"),
           ("USNAM", "STRING", "Posted by"),
       ], "Movements & history"),
    _b("bronze_sap_vbrk", "SAP VBRK billing header as landed: intercompany invoices (IV), their cancellations (IVS) and cancelled originals (FKSTO = X).",
       ["VBELN"], [
           ("VBELN", "STRING", "Billing document"),
           ("FKART", "STRING", "Billing type (IV intercompany invoice, IVS cancellation)"),
           ("VBTYP", "STRING", "SD document category (5 intercompany invoice, 6 intercompany cancellation)"),
           ("WAERK", "STRING", "Document currency"),
           ("VKORG", "STRING", "Sales organisation (supplying entity)"),
           ("FKDAT", "DATE", "Billing date"),
           ("BUKRS", "STRING", "Company code of the supplying (billing) entity"),
           ("KUNAG", "STRING", "Sold-to = receiving plant's customer"),
           ("NETWR", "DECIMAL(15,2)", "Net value in document currency"),
           ("KURRF", "DECIMAL(9,5)", "Exchange rate for FI postings"),
           ("FKSTO", "STRING", "Billing document is cancelled (X)"),
           ("SFAKN", "STRING", "Cancelled billing document (on a cancellation)"),
       ], "Intercompany billing"),
    _b("bronze_sap_vbrp", "SAP VBRP billing items as landed; reference the delivery item (VGBEL/VGPOS) and the STO item (AUBEL/AUPOS).",
       ["VBELN", "POSNR"], [
           ("VBELN", "STRING", "Billing document"),
           ("POSNR", "STRING", "Billing item"),
           ("FKIMG", "DECIMAL(13,3)", "Billed quantity"),
           ("VRKME", "STRING", "Sales unit"),
           ("NETWR", "DECIMAL(15,2)", "Net value of the item in document currency"),
           ("MATNR", "STRING", "Material number"),
           ("WERKS", "STRING", "Supplying plant"),
           ("VGBEL", "STRING", "Reference delivery"),
           ("VGPOS", "STRING", "Reference delivery item"),
           ("AUBEL", "STRING", "Sales/purchase document = STO number"),
           ("AUPOS", "STRING", "STO item (6 digits)"),
       ], "Intercompany billing"),
    _b("bronze_sap_tcurr", "SAP TCURR exchange rates as landed (GDATU is SAP's inverted date: 99999999 − yyyymmdd).",
       ["KURST", "FCURR", "TCURR", "GDATU"], [
           ("KURST", "STRING", "Exchange rate type (M = average rate)"),
           ("FCURR", "STRING", "From currency"),
           ("TCURR", "STRING", "To currency"),
           ("GDATU", "STRING", "Valid-from date in SAP inverted format"),
           ("UKURS", "DECIMAL(12,5)", "Exchange rate"),
           ("FFACT", "INT", "Ratio for the from-currency units"),
           ("TFACT", "INT", "Ratio for the to-currency units"),
       ], "Organisation"),
]

# ---------------------------------------------------------------------------------------------------------------------
# Reference: governed, reusable definitions (cross-division; no business-unit filters)
# ---------------------------------------------------------------------------------------------------------------------
REFERENCE = [
    _r("ref_movement_type", "Governed movement-type reference: classifies each SAP movement type for STO reporting (GI vs GR, sign, reversal pairing, one- vs two-step). Reused by every division.",
       ["BWART"], [
           ("BWART", "STRING", "SAP movement type"),
           ("movement_name", "STRING", "SAP description"),
           ("movement_class", "STRING", "GI (goods issue to stock in transit) or GR (goods receipt); NULL = not STO relevant"),
           ("quantity_sign", "INT", "+1 adds to the measure, -1 reverses it"),
           ("is_reversal", "BOOLEAN", "True for reversal movement types (642/644/352/648/102)"),
           ("reverses_bwart", "STRING", "Movement type this one reverses"),
           ("procedure", "STRING", "two-step (via stock in transit), one-step (647) or without delivery (351)"),
           ("transfer_scope", "STRING", "Intracompany, Intercompany or Both"),
       ], "Common definitions"),
    _r("ref_plant_geo", "Plant geo-coordinates and role for the lane map (enrichment; not in SAP T001W).",
       ["WERKS"], [
           ("WERKS", "STRING", "Plant"),
           ("latitude", "DOUBLE", "Latitude (WGS84)"),
           ("longitude", "DOUBLE", "Longitude (WGS84)"),
           ("plant_role", "STRING", "Manufacturing plant or distribution centre"),
       ], "Organisation"),
    _r("ref_extract_control", "Extract control: the SAP extract batches that landed bronze. The latest window end is the reporting as-of date for ageing.",
       ["batch_id"], [
           ("batch_id", "STRING", "Extract batch id"),
           ("extract_type", "STRING", "FULL or DELTA"),
           ("source_system", "STRING", "SAP system / client"),
           ("window_from", "TIMESTAMP", "Change window start"),
           ("window_to", "TIMESTAMP", "Change window end (high-water mark)"),
           ("ingested_at", "TIMESTAMP", "When the batch landed"),
           ("note", "STRING", "Operational note"),
       ], "Common definitions"),
    _r("ref_lifecycle_status", "Common STO lifecycle statuses with their deterministic rule and precedence (first matching rule wins). Same for every division.",
       ["status"], [
           ("status", "STRING", "Lifecycle status"),
           ("precedence", "INT", "Evaluation order (1 = checked first)"),
           ("stage_no", "INT", "Position on the lifecycle timeline"),
           ("rule", "STRING", "Deterministic rule on the gold measures"),
           ("meaning", "STRING", "Business meaning"),
           ("is_open", "BOOLEAN", "True while a transfer requirement is still outstanding"),
       ], "Common definitions"),
    _r("ref_metric_dictionary", "Common STO metric dictionary: business measure, definition, SAP source, formula and the reconciliation check that proves it. Designed for reuse across divisions.",
       ["metric_id"], [
           ("metric_id", "STRING", "Metric id (column name in gold)"),
           ("business_measure", "STRING", "Business name"),
           ("category", "STRING", "Quantity, Value, Ageing, Status, Traceability"),
           ("definition", "STRING", "What the measure means to the business"),
           ("sap_source", "STRING", "SAP tables and fields it comes from"),
           ("formula", "STRING", "How gold computes it"),
           ("grain", "STRING", "STO item unless stated"),
           ("unit", "STRING", "Unit"),
           ("lifecycle_stage", "STRING", "Lifecycle stage the measure describes"),
           ("recon_check", "STRING", "gold_reconciliation check that proves it"),
           ("reuse_note", "STRING", "Why it is division-agnostic"),
           ("version", "STRING", "Definition version"),
       ], "Common definitions"),
]

# ---------------------------------------------------------------------------------------------------------------------
# Silver: conformed, deduplicated, reversal-netted
# ---------------------------------------------------------------------------------------------------------------------
SILVER = [
    _d("silver_plant", "silver", "Conformed plants with company code (via T001K), company currency, geo region and coordinates.", ["plant"], [
        ("plant", "Plant (T001W.WERKS)"), ("plant_name", "Plant name"), ("city", "City"), ("country", "Country key"),
        ("region_code", "Region / state"), ("company_code", "Company code (T001K.BUKRS)"), ("company_name", "Company name"),
        ("company_currency", "Company code currency"), ("geo_region", "Americas / EMEA / APAC"), ("plant_customer", "Plant's customer number"),
        ("plant_vendor", "Plant's vendor number"), ("latitude", "Latitude"), ("longitude", "Longitude"), ("plant_role", "Manufacturing plant or distribution centre"),
    ], "Organisation"),
    _d("silver_material", "silver", "Conformed materials with English description and division (business unit) text.", ["material"], [
        ("material", "Material number"), ("material_description", "Description (MAKT, EN)"), ("material_type", "Material type"),
        ("material_group", "Material group"), ("base_uom", "Base unit"), ("division_code", "Division code (MARA.SPART)"),
        ("division", "Division name (TSPAT)"), ("product_hierarchy", "Product hierarchy"), ("gross_weight", "Gross weight"), ("weight_unit", "Weight unit"),
    ], "Material"),
    _d("silver_fx_rate", "silver", "Conformed average exchange rates (TCURR type M) with the inverted SAP date decoded and ratios applied.", ["from_currency", "to_currency", "valid_from"], [
        ("from_currency", "From currency"), ("to_currency", "To currency"), ("valid_from", "Valid-from date (decoded from GDATU)"),
        ("rate", "Units of to-currency per 1 unit of from-currency (UKURS × TFACT / FFACT)"),
    ], "Organisation"),
    _d("silver_sto_item", "silver", "Conformed STO items: latest EKPO version joined to the latest EKKO, with supplying/receiving company codes and the derived transfer type.", ["sto_item_key"], [
        ("sto_item_key", "STO number-item key"), ("sto_number", "STO number (EBELN)"), ("sto_item", "STO item (EBELP)"),
        ("document_type", "EKKO.BSART"), ("ordering_company_code", "EKKO.BUKRS (receiving entity)"), ("supplying_plant", "EKKO.RESWK"),
        ("receiving_plant", "EKPO.WERKS"), ("supplying_company_code", "Company code of the supplying plant"),
        ("receiving_company_code", "Company code of the receiving plant"), ("transfer_type", "Intracompany when both plants share a company code, else Intercompany"),
        ("created_on", "EKKO.BEDAT"), ("created_by", "EKKO.ERNAM"), ("document_currency", "EKKO.WAERS"), ("purchasing_group", "EKKO.EKGRP"),
        ("material", "EKPO.MATNR"), ("material_description", "Description"), ("division_code", "Division code"), ("division", "Division"),
        ("ordered_qty", "EKPO.MENGE as ordered"), ("uom", "EKPO.MEINS"), ("net_price", "EKPO.NETPR"), ("price_unit", "EKPO.PEINH"),
        ("deletion_indicator", "EKPO.LOEKZ (or EKKO.LOEKZ)"), ("delivery_completed_indicator", "EKPO.ELIKZ"),
        ("is_deleted", "Item or header deleted (cancelled)"), ("is_delivery_completed", "Delivery completed set (no further shipments)"),
        ("requested_qty", "Ordered quantity on active items (0 when cancelled)"), ("changed_on", "EKPO.AEDAT"),
        ("source_versions", "Number of landed EKPO versions collapsed into this row"), ("source_batch", "Extract batch of the kept version"),
    ], "Stock transport orders"),
    _d("silver_sto_schedule", "silver", "Conformed STO schedule lines (latest EKET version).", ["sto_item_key", "schedule_line"], [
        ("sto_item_key", "STO number-item key"), ("sto_number", "STO number"), ("sto_item", "STO item"), ("schedule_line", "EKET.ETENR"),
        ("delivery_date", "EKET.EINDT"), ("stat_delivery_date", "EKET.SLFDT"), ("scheduled_qty", "EKET.MENGE"),
        ("confirmed_qty", "EKET.MNG02 committed quantity"), ("sap_issued_qty", "EKET.WAMNG"), ("sap_received_qty", "EKET.WEMNG"),
    ], "Stock transport orders"),
    _d("silver_delivery_item", "silver", "Conformed delivery items (LIPS + LIKP, latest versions) with the STO reference normalised and batch-split main items flagged as not counted.", ["delivery", "delivery_item"], [
        ("delivery", "LIPS.VBELN"), ("delivery_item", "LIPS.POSNR"), ("sto_item_key", "STO number-item key"), ("sto_number", "LIPS.VGBEL"),
        ("sto_item", "LIPS.VGPOS normalised to 5 digits"), ("delivery_type", "LIKP.LFART"), ("item_category", "LIPS.PSTYV"),
        ("material", "LIPS.MATNR"), ("supplying_plant", "LIPS.WERKS"), ("batch", "LIPS.CHARG"), ("delivery_qty_raw", "LIPS.LFIMG as landed"),
        ("uom", "LIPS.MEINS"), ("higher_level_item", "LIPS.UECHA"), ("is_batch_split_main", "Main item of a batch split (quantity carried by sub-items)"),
        ("is_batch_split_sub", "Batch-split sub-item"), ("counted_delivery_qty", "Quantity counted toward the STO (0 for batch-split main items)"),
        ("created_on", "LIKP.ERDAT"), ("planned_delivery_date", "LIKP.LFDAT"), ("planned_gi_date", "LIKP.WADAT"), ("actual_gi_date", "LIKP.WADAT_IST"),
        ("goods_movement_status", "LIKP.WBSTK"), ("transport_type", "Road / Sea / Air (LIKP.TRATY)"), ("bill_of_lading", "LIKP.BOLNR"),
    ], "Deliveries"),
    _d("silver_goods_movement", "silver", "STO goods movements: MATDOC deduplicated by document key, classified by ref_movement_type, signed, and each reversal paired with the one line it cancels.", ["movement_key"], [
        ("movement_key", "MBLNR/MJAHR/ZEILE"), ("material_document", "MATDOC.MBLNR"), ("doc_year", "MATDOC.MJAHR"), ("doc_line", "MATDOC.ZEILE"),
        ("movement_type", "MATDOC.BWART"), ("movement_name", "Movement type name"), ("movement_class", "GI or GR"), ("procedure", "two-step / one-step / without delivery"),
        ("sto_item_key", "STO number-item key"), ("sto_number", "MATDOC.EBELN"), ("sto_item", "MATDOC.EBELP"), ("delivery", "MATDOC.VBELN_IM"),
        ("delivery_item", "MATDOC.VBELP_IM"), ("material", "MATDOC.MATNR"), ("plant", "Posting plant"), ("batch", "Batch"),
        ("quantity", "MATDOC.MENGE (positive)"), ("quantity_sign", "+1 / -1 from the movement type"), ("signed_qty", "quantity × sign: originals add, reversals subtract"),
        ("amount_local", "MATDOC.DMBTR"), ("local_currency", "MATDOC.WAERS"), ("posting_date", "MATDOC.BUDAT"), ("entry_date", "MATDOC.CPUDT"),
        ("is_reversal", "Reversal line"), ("reverses_movement_key", "Key of the line this reversal cancels (SMBLN/SJAHR/SMBLP)"),
        ("reversed_by_movement_key", "Key of the reversal that cancelled this line"), ("is_reversed", "Original line cancelled by a reversal"),
        ("is_auto_line", "System-generated line (XAUTO = X)"), ("landed_copies", "How many times this SAP line landed in bronze (duplicates collapsed to one)"),
    ], "Movements & history"),
    _d("silver_po_history", "silver", "Deduplicated EKBE purchase-order history for STO items, signed (S posting +, H reversal −).", ["history_key"], [
        ("history_key", "EKBE key"), ("sto_item_key", "STO number-item key"), ("sto_number", "EKBE.EBELN"), ("sto_item", "EKBE.EBELP"),
        ("event_type", "EKBE.VGABE (1 GR, 6 GI)"), ("history_category", "EKBE.BEWTP"), ("movement_type", "EKBE.BWART"), ("material_document", "EKBE.BELNR"),
        ("doc_line", "EKBE.BUZEI"), ("posting_date", "EKBE.BUDAT"), ("quantity", "EKBE.MENGE"), ("signed_qty", "Signed quantity"),
        ("delivery", "EKBE.VBELN_ST"), ("plant", "EKBE.WERKS"),
    ], "Movements & history"),
    _d("silver_billing_item", "silver", "Intercompany billing items (VBRP + VBRK, deduplicated) with cancelled originals and cancellation documents flagged as not effective.", ["billing_document", "billing_item"], [
        ("billing_document", "VBRP.VBELN"), ("billing_item", "VBRP.POSNR"), ("billing_type", "VBRK.FKART"), ("billing_date", "VBRK.FKDAT"),
        ("billing_company_code", "VBRK.BUKRS (supplying entity)"), ("sto_item_key", "STO number-item key"), ("sto_number", "VBRP.AUBEL"),
        ("sto_item", "VBRP.AUPOS normalised to 5 digits"), ("delivery", "VBRP.VGBEL"), ("delivery_item", "VBRP.VGPOS"), ("material", "VBRP.MATNR"),
        ("billed_qty", "VBRP.FKIMG"), ("net_value_doc", "VBRP.NETWR"), ("document_currency", "VBRK.WAERK"), ("net_value_usd", "Net value in USD at the billing-date rate"),
        ("is_cancelled", "Original invoice later cancelled (VBRK.FKSTO = X)"), ("is_cancellation", "Cancellation document (IVS)"),
        ("is_effective", "Counts toward billed quantity/value"),
    ], "Intercompany billing"),
]

# ---------------------------------------------------------------------------------------------------------------------
# Gold: STO item and document grain, lanes, reconciliation
# ---------------------------------------------------------------------------------------------------------------------
GOLD_ITEM_COLS = [
    ("sto_item_key", "STO number-item key"), ("sto_number", "STO number"), ("sto_item", "STO item"), ("document_type", "UB / NB"),
    ("transfer_type", "Intracompany or Intercompany"), ("supplying_plant", "Supplying plant"), ("supplying_plant_name", "Supplying plant name"),
    ("supplying_company_code", "Supplying company code"), ("supplying_region", "Supplying geo region"), ("receiving_plant", "Receiving plant"),
    ("receiving_plant_name", "Receiving plant name"), ("receiving_company_code", "Receiving company code"), ("receiving_region", "Receiving geo region"),
    ("lane", "Supplying → receiving plant lane"), ("material", "Material"), ("material_description", "Material description"),
    ("division_code", "Division code"), ("division", "Division (business unit dimension)"), ("uom", "Unit of measure"),
    ("created_on", "STO created"), ("requested_delivery_date", "Earliest schedule-line delivery date"),
    ("unconfirmed_delivery_date", "Earliest delivery date of a schedule line not fully confirmed (open items with unconfirmed quantity)"),
    ("ordered_qty", "Ordered quantity (EKPO.MENGE)"), ("requested_qty", "Requested: ordered on active items"),
    ("confirmed_qty", "Confirmed (ATP-committed) quantity"), ("unconfirmed_qty", "Requested not yet confirmed (open items)"),
    ("delivery_qty", "In delivery: counted delivery quantity"), ("open_delivery_qty", "Delivered but not yet goods-issued"),
    ("shipped_qty", "Dispatched: goods issue net of reversals"), ("received_qty", "Received: goods receipt net of reversals"),
    ("in_transit_qty", "In transit: dispatched − received"), ("awaiting_shipment_qty", "Awaiting shipment: requested − dispatched on open items"),
    ("closed_short_qty", "Not to be shipped because the item was administratively closed"),
    ("outstanding_transfer_qty", "Outstanding transfer requirement: awaiting shipment + in transit"),
    ("billed_qty", "Intercompany billed quantity (effective invoices)"), ("unbilled_shipped_qty", "Intercompany dispatched but not billed"),
    ("lifecycle_status", "Lifecycle status (ref_lifecycle_status precedence)"), ("lifecycle_stage_no", "Timeline stage number"), ("is_open", "Transfer requirement still outstanding"),
    ("is_deleted", "Cancelled item"), ("is_delivery_completed", "Delivery-completed indicator set"),
    ("document_currency", "Document currency"), ("unit_price_doc", "Net price per unit (NETPR / PEINH)"), ("fx_rate_to_usd", "Rate to USD at the as-of date"),
    ("ordered_value_doc", "Requested value, document currency"), ("shipped_value_doc", "Dispatched value, document currency"),
    ("in_transit_value_doc", "In-transit value, document currency"), ("awaiting_value_doc", "Awaiting-shipment value, document currency"),
    ("ordered_value_usd", "Requested value, USD"), ("shipped_value_usd", "Dispatched value, USD"), ("received_value_usd", "Received value, USD"),
    ("in_transit_value_usd", "In-transit value, USD"), ("awaiting_value_usd", "Awaiting-shipment value, USD"), ("outstanding_value_usd", "Outstanding value, USD"),
    ("billed_value_doc", "Effective billed value, billing currency"), ("billed_value_usd", "Effective billed value, USD"),
    ("first_gi_date", "First effective goods issue"), ("last_gi_date", "Last effective goods issue"), ("last_gr_date", "Last goods receipt"),
    ("in_transit_since", "Posting date of the oldest goods issue not yet received (FIFO)"), ("in_transit_age_days", "Days since in_transit_since at the as-of date"),
    ("ageing_bucket", "0-7, 8-14, 15-30, >30 days, or none"), ("days_past_requested_date", "Days the awaiting quantity is past the requested delivery date"),
    ("delivery_count", "Distinct deliveries"), ("delivery_list", "Deliveries (comma separated)"), ("movement_count", "STO movement lines after dedup"),
    ("reversal_count", "Reversal lines"), ("material_document_list", "Material documents (comma separated)"), ("billing_document_list", "Effective billing documents"),
    ("pending_gr_reversal_qty", "GR quantity reversed and not re-posted"), ("last_reversal_date", "Posting date of the last reversal"),
    ("balance_ok", "requested = received + in transit + awaiting + closed short"), ("as_of_date", "Reporting as-of date (extract high-water mark)"),
    ("built_at", "Gold build timestamp"),
]

GOLD = [
    _d("gold_sto_item", "gold", "STO item grain data product: requested, confirmed, dispatched, received, in transit, awaiting shipment and outstanding quantities and values, lifecycle status, ageing and traceability to deliveries, material documents and billing.", ["sto_item_key"], GOLD_ITEM_COLS, "STO data products"),
    _d("gold_sto_document", "gold", "STO document grain: item measures summed per STO with the document lifecycle status.", ["sto_number"], [
        ("sto_number", "STO number"), ("document_type", "UB / NB"), ("transfer_type", "Intracompany or Intercompany"), ("supplying_plant", "Supplying plant"),
        ("receiving_plant", "Receiving plant"), ("lane", "Lane"), ("ordering_company_code", "Ordering company code"), ("created_on", "Created"),
        ("document_currency", "Document currency"), ("divisions", "Divisions on the document"), ("item_count", "Items"), ("open_item_count", "Open items"),
        ("requested_qty", "Requested"), ("confirmed_qty", "Confirmed"), ("shipped_qty", "Dispatched"), ("received_qty", "Received"), ("in_transit_qty", "In transit"),
        ("awaiting_shipment_qty", "Awaiting shipment"), ("outstanding_transfer_qty", "Outstanding"), ("ordered_value_usd", "Requested value USD"),
        ("in_transit_value_usd", "In-transit value USD"), ("outstanding_value_usd", "Outstanding value USD"), ("max_in_transit_age_days", "Oldest in-transit age"),
        ("document_status", "Document lifecycle status"), ("delivery_count", "Distinct deliveries"), ("as_of_date", "As-of date"),
    ], "STO data products"),
    _d("gold_sto_lane", "gold", "Plant-to-plant lane summary (supplying → receiving): volumes, values and in-transit exposure per lane.", ["lane"], [
        ("lane", "Supplying → receiving lane"), ("supplying_plant", "Supplying plant"), ("supplying_plant_name", "Supplying plant name"),
        ("receiving_plant", "Receiving plant"), ("receiving_plant_name", "Receiving plant name"), ("transfer_type", "Intracompany or Intercompany"),
        ("supplying_lat", "Supplying latitude"), ("supplying_lon", "Supplying longitude"), ("receiving_lat", "Receiving latitude"), ("receiving_lon", "Receiving longitude"),
        ("sto_count", "STOs"), ("item_count", "Items"), ("open_item_count", "Open items"), ("requested_qty", "Requested"), ("shipped_qty", "Dispatched"),
        ("received_qty", "Received"), ("in_transit_qty", "In transit"), ("awaiting_shipment_qty", "Awaiting shipment"), ("ordered_value_usd", "Requested value USD"),
        ("in_transit_value_usd", "In-transit value USD"), ("awaiting_value_usd", "Awaiting value USD"), ("max_in_transit_age_days", "Oldest in-transit age"),
        ("divisions", "Divisions moving on the lane"),
    ], "STO data products"),
    _d("gold_reconciliation", "gold", "Reconciliation of every gold measure against the underlying SAP records (movements by type, PO history, SAP counters, delivery and billing quantities) with PASS/FAIL and the naive figure a duplicate-prone sum would give.", ["check_id"], [
        ("check_id", "Check id"), ("check_order", "Display order"), ("measure", "Gold measure checked"), ("description", "What is compared"),
        ("gold_value", "Value in gold"), ("source_value", "Value recomputed from SAP records"), ("difference", "gold − source"),
        ("tolerance", "Allowed absolute difference"), ("status", "PASS or FAIL"), ("source_tables", "SAP tables used"),
        ("source_rule", "How the source value is recomputed"), ("naive_value", "What a naive sum would report (duplicates, batch-split mains, cancelled bills)"),
        ("naive_note", "Why the naive figure is wrong"), ("checked_at", "Check timestamp"),
    ], "Reconciliation"),
    _d("gold_reconciliation_item", "gold", "Per STO item reconciliation: each gold quantity next to every SAP source that can reproduce it.", ["sto_item_key"], [
        ("sto_item_key", "STO number-item key"), ("sto_number", "STO number"), ("sto_item", "STO item"),
        ("gold_requested", "Gold requested"), ("src_ekpo_requested", "EKPO latest version MENGE (active)"),
        ("gold_confirmed", "Gold confirmed"), ("src_eket_confirmed", "EKET MNG02 (latest)"),
        ("gold_delivery", "Gold delivery qty"), ("src_lips_delivery", "LIPS LFIMG excl. batch-split mains"), ("naive_lips_delivery", "LIPS LFIMG of every landed row"),
        ("gold_shipped", "Gold dispatched"), ("src_matdoc_gi", "MATDOC GI net (dedup)"), ("src_ekbe_gi", "EKBE VGABE 6 net (dedup)"), ("src_eket_issued", "EKET WAMNG"),
        ("naive_matdoc_gi", "MATDOC GI net over every landed row"),
        ("gold_received", "Gold received"), ("src_matdoc_gr", "MATDOC GR net (dedup)"), ("src_ekbe_gr", "EKBE VGABE 1 net (dedup)"), ("src_eket_received", "EKET WEMNG"),
        ("gold_in_transit", "Gold in transit"), ("src_in_transit", "MATDOC GI net − GR net"),
        ("gold_billed", "Gold billed"), ("src_vbrp_billed", "VBRP FKIMG on effective invoices"), ("naive_vbrp_billed", "VBRP FKIMG of every landed row"),
        ("mismatch_count", "Number of sources that disagree with gold"), ("status", "PASS or FAIL"),
    ], "Reconciliation"),
]

TABLES = BRONZE + REFERENCE + SILVER + GOLD
BY_NAME = {t["name"]: t for t in TABLES}

# ---------------------------------------------------------------------------------------------------------------------
# Lakebase (Postgres) — the app's operational state. DDL lives in backend/migrations.py; comments here.
# ---------------------------------------------------------------------------------------------------------------------
LAKEBASE = {
    "app_user_role": ("Role assignments (who may act as which persona); the deployer is bootstrapped as admin.", ["email", "role"], "App administration"),
    "role_audit": ("Every role grant / revoke with actor and reason.", ["audit_id"], "App administration"),
    "rule_config": ("Exception rule thresholds and SLA settings, editable by admins (changes land in config_history).", ["rule_code", "param"], "Exception workflow"),
    "config_history": ("History of every rule threshold change.", ["change_id"], "Exception workflow"),
    "exception_case": ("Operational exception cases detected by the rules on gold (in transit too long, GR missing, reversal pending, ...), with the rule recommendation, the human decision, owner and status.", ["case_id"], "Exception workflow"),
    "exception_event": ("Change history of every exception case: detection, decision, assignment, status, comment, reminder, escalation.", ["event_id"], "Exception workflow"),
    "notification_outbox": ("Notification outbox (Teams adaptive card / email); SIMULATED when no adapter is configured.", ["message_id"], "Exception workflow"),
    "serving_sto_item": ("Serving copy of gold_sto_item for fast lookup (refreshed from UC; the warehouse is the fallback).", ["sto_item_key"], "Serving copies"),
    "serving_sto_document": ("Serving copy of gold_sto_document.", ["sto_number"], "Serving copies"),
    "serving_sto_lane": ("Serving copy of gold_sto_lane.", ["lane"], "Serving copies"),
    "serving_goods_movement": ("Serving copy of silver_goods_movement for the STO detail trace.", ["movement_key"], "Serving copies"),
    "serving_delivery_item": ("Serving copy of silver_delivery_item for the STO detail trace.", ["delivery", "delivery_item"], "Serving copies"),
    "serving_billing_item": ("Serving copy of silver_billing_item for the STO detail trace.", ["billing_document", "billing_item"], "Serving copies"),
    "serving_po_history": ("Serving copy of silver_po_history for the STO detail trace.", ["history_key"], "Serving copies"),
    "serving_sto_schedule": ("Serving copy of silver_sto_schedule for the STO detail trace.", ["sto_item_key", "schedule_line"], "Serving copies"),
    "serving_sync_log": ("Each gold → Lakebase serving refresh: tables, row counts, gold build timestamp.", ["sync_id"], "Serving copies"),
    "job_trigger_log": ("Refresh-job runs triggered from the app.", ["trigger_id"], "App administration"),
}

SERVING_TABLES = {  # Lakebase serving table → UC source table
    "serving_sto_item": "gold_sto_item",
    "serving_sto_document": "gold_sto_document",
    "serving_sto_lane": "gold_sto_lane",
    "serving_goods_movement": "silver_goods_movement",
    "serving_delivery_item": "silver_delivery_item",
    "serving_billing_item": "silver_billing_item",
    "serving_po_history": "silver_po_history",
    "serving_sto_schedule": "silver_sto_schedule",
}
SERVED_BY = {uc: pg for pg, uc in SERVING_TABLES.items()}

# ---------------------------------------------------------------------------------------------------------------------
# Declared logical relationships (from = referencing / many end). Validated by tests against the real columns.
# ---------------------------------------------------------------------------------------------------------------------
RELATIONSHIPS = [
    ("bronze_sap_ekpo.EBELN", "bronze_sap_ekko.EBELN", "STO header"),
    ("bronze_sap_eket.(EBELN,EBELP)", "bronze_sap_ekpo.(EBELN,EBELP)", "schedule line of"),
    ("bronze_sap_ekbe.(EBELN,EBELP)", "bronze_sap_ekpo.(EBELN,EBELP)", "PO history of"),
    ("bronze_sap_ekbe.(BELNR,GJAHR,BUZEI)", "bronze_sap_matdoc.(MBLNR,MJAHR,ZEILE)", "material document"),
    ("bronze_sap_lips.VBELN", "bronze_sap_likp.VBELN", "delivery header"),
    ("bronze_sap_lips.VGBEL", "bronze_sap_ekko.EBELN", "delivers STO"),
    ("bronze_sap_matdoc.(EBELN,EBELP)", "bronze_sap_ekpo.(EBELN,EBELP)", "posted for STO item"),
    ("bronze_sap_matdoc.VBELN_IM", "bronze_sap_likp.VBELN", "posted for delivery"),
    ("bronze_sap_vbrp.VBELN", "bronze_sap_vbrk.VBELN", "billing header"),
    ("bronze_sap_vbrp.VGBEL", "bronze_sap_likp.VBELN", "bills delivery"),
    ("bronze_sap_ekko.RESWK", "bronze_sap_t001w.WERKS", "supplying plant"),
    ("bronze_sap_ekpo.WERKS", "bronze_sap_t001w.WERKS", "receiving plant"),
    ("bronze_sap_ekpo.MATNR", "bronze_sap_mara.MATNR", "material"),
    ("bronze_sap_makt.MATNR", "bronze_sap_mara.MATNR", "description of"),
    ("bronze_sap_marc.MATNR", "bronze_sap_mara.MATNR", "plant data of"),
    ("bronze_sap_marc.WERKS", "bronze_sap_t001w.WERKS", "plant"),
    ("bronze_sap_t001w.BWKEY", "bronze_sap_t001k.BWKEY", "valuation area"),
    ("bronze_sap_t001k.BUKRS", "bronze_sap_t001.BUKRS", "company code"),
    ("bronze_sap_mara.SPART", "bronze_sap_tspat.SPART", "division"),
    ("bronze_sap_matdoc.BWART", "ref_movement_type.BWART", "classified by"),
    ("ref_plant_geo.WERKS", "bronze_sap_t001w.WERKS", "geo of"),
    ("silver_sto_item.supplying_plant", "silver_plant.plant", "supplying plant"),
    ("silver_sto_item.receiving_plant", "silver_plant.plant", "receiving plant"),
    ("silver_sto_item.material", "silver_material.material", "material"),
    ("silver_sto_schedule.sto_item_key", "silver_sto_item.sto_item_key", "schedule of"),
    ("silver_delivery_item.sto_item_key", "silver_sto_item.sto_item_key", "delivers"),
    ("silver_goods_movement.sto_item_key", "silver_sto_item.sto_item_key", "moves"),
    ("silver_goods_movement.reverses_movement_key", "silver_goods_movement.movement_key", "reverses"),
    ("silver_goods_movement.(delivery,delivery_item)", "silver_delivery_item.(delivery,delivery_item)", "posted for delivery item"),
    ("silver_po_history.sto_item_key", "silver_sto_item.sto_item_key", "history of"),
    ("silver_billing_item.sto_item_key", "silver_sto_item.sto_item_key", "bills"),
    ("gold_sto_item.sto_item_key", "silver_sto_item.sto_item_key", "built from"),
    ("gold_sto_item.sto_number", "gold_sto_document.sto_number", "item of"),
    ("gold_sto_item.lane", "gold_sto_lane.lane", "on lane"),
    ("gold_reconciliation_item.sto_item_key", "gold_sto_item.sto_item_key", "reconciles"),
    ("gold_sto_item.lifecycle_status", "ref_lifecycle_status.status", "status rule"),
    ("lb:exception_case.sto_item_key", "gold_sto_item.sto_item_key", "exception on"),
    ("lb:exception_event.case_id", "lb:exception_case.case_id", "event of"),
    ("lb:notification_outbox.case_id", "lb:exception_case.case_id", "notifies about"),
    ("lb:exception_case.rule_code", "lb:rule_config.rule_code", "detected by"),
    ("lb:serving_sto_item.sto_item_key", "gold_sto_item.sto_item_key", "serving copy of"),
]

DOMAIN_SUMMARY = {
    "Organisation": "Company codes, plants, valuation areas and exchange rates: who ships to whom, in which currency.",
    "Material": "Stryker materials with their division (Orthopaedics, MedSurg, Neurotechnology) and plant data.",
    "Stock transport orders": "STO headers, items and schedule lines: what was requested and confirmed.",
    "Deliveries": "Outbound deliveries created for STOs, incl. batch splits.",
    "Movements & history": "Goods issues, receipts and their reversals (MATDOC) and the PO history (EKBE).",
    "Intercompany billing": "Intercompany invoices and cancellations for cross-company STOs.",
    "Common definitions": "Governed, division-agnostic definitions: movement types, lifecycle statuses, metrics, extract control.",
    "STO data products": "Gold STO item, document and lane data products.",
    "Reconciliation": "Proof that every gold measure ties back to SAP records with no duplication.",
    "Exception workflow": "Exceptions, decisions, owners, comments, notifications and rule thresholds (Lakebase).",
    "Serving copies": "Lakebase copies of gold/silver for fast lookups (warehouse fallback).",
    "App administration": "Roles, audit and job triggers (Lakebase).",
}


def bronze_and_reference():
    return BRONZE + REFERENCE


def comment_sql(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"
