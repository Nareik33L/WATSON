"""Fictional Excel opportunity rows for the synthetic environment.

Every company, owner, opportunity, and note is invented. Identifiers use a
syn_xl_ prefix. HubSpot deal ids, when present, are the synthetic syn_dl_
ids from the S2 pack. Nothing here is copied from Helios, a real workbook,
or a live portal.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import date

PACK_LABEL = "synthetic-excel-s3"
WORKBOOK_TITLE = "Synthetic opportunity workbook"
OPPORTUNITY_SHEET = "Opportunities"
NOTES_SHEET = "Workbook notes"

MAPPED_COLUMNS = (
    "excel_opportunity_id",
    "hubspot_deal_id",
    "company_name",
    "opportunity_name",
    "deal_value",
    "currency",
    "owner",
    "stage",
    "probability",
    "close_date",
    "forecast_category",
    "last_contact_date",
    "next_step",
    "follow_up_date",
    "commercial_notes",
)
UNMAPPED_COLUMNS = ("internal_code",)
WORKBOOK_COLUMNS = MAPPED_COLUMNS + UNMAPPED_COLUMNS

VERSIONS = {
    "v1": {
        "version": "v1",
        "effective_date": date(2026, 3, 2),
        "filename": "opportunities_v1.xlsx",
        "label": "Baseline overlap and discrepancies",
    },
    "v2": {
        "version": "v2",
        "effective_date": date(2026, 3, 16),
        "filename": "opportunities_v2.xlsx",
        "label": "Excel-only Torvik value and next-step change",
    },
    "v3": {
        "version": "v3",
        "effective_date": date(2026, 3, 23),
        "filename": "opportunities_v3.xlsx",
        "label": "Excel Westmere close date and notes change",
    },
}

TRAILING_NOTE = (
    "Internal working note: Marlow Textiles is Excel-only. "
    "Do not treat this row as an opportunity."
)
COVER_NOTES = (
    "Synthetic sales environment. Fictional local workbook. "
    "Not a live customer file. Not uploaded to OneDrive."
)

# Baseline rows. Later versions copy these and change only the named fields.
_V1_ROWS = (
    {
        "excel_opportunity_id": "syn_xl_westmere_berth",
        "hubspot_deal_id": "syn_dl_westmere_berth",
        "company_name": "Westmere Ports",
        "opportunity_name": "Berth planning rollout",
        "deal_value": "240000",
        "currency": "GBP",
        "owner": "Mira Chen",
        "stage": "Proposal",
        "probability": "50",
        "close_date": "2026-04-10",
        "forecast_category": "Pipeline",
        "last_contact_date": "2026-02-20",
        "next_step": "Chase the operations director for a revised berth window.",
        "follow_up_date": "2026-03-10",
        "commercial_notes": "Workbook still shows the earlier April close. Operations asked for a two-week slip after the February review.",
        "internal_code": "XL-WP-01",
    },
    {
        "excel_opportunity_id": "syn_xl_alder_pilot",
        "hubspot_deal_id": "syn_dl_alder_pilot",
        "company_name": "Alder Circuit Boards",
        "opportunity_name": "Line telemetry pilot",
        "deal_value": "86000",
        "currency": "GBP",
        "owner": "Owen Briggs",
        "stage": "Negotiation",
        "probability": "70",
        "close_date": "2026-03-28",
        "forecast_category": "Best case",
        "last_contact_date": "2026-03-01",
        "next_step": "Hold the booked technical review.",
        "follow_up_date": "2026-03-04",
        "commercial_notes": "Pilot scope agreed. Finance wants the sensor list before legal review.",
        "internal_code": "XL-AC-01",
    },
    {
        "excel_opportunity_id": "syn_xl_harbour_plant",
        "hubspot_deal_id": "",
        "company_name": "Harbour & Pike Foods",
        "opportunity_name": "PlantOS two site rollout",
        "deal_value": "210000",
        "currency": "GBP",
        "owner": "Lena Cho",
        "stage": "Proposal",
        "probability": "45",
        "close_date": "2026-04-17",
        "forecast_category": "Pipeline",
        "last_contact_date": "2026-02-18",
        "next_step": "Send a phased payment schedule to Elena Pike.",
        "follow_up_date": "2026-03-06",
        "commercial_notes": "Sales sheet carries 210000 after the second-site licence was added. HubSpot deal id left blank on this row.",
        "internal_code": "XL-HP-01",
    },
    {
        "excel_opportunity_id": "syn_xl_redfern_quality",
        "hubspot_deal_id": "",
        "company_name": "Redfern Clinics",
        "opportunity_name": "QS cleanroom",
        "deal_value": "132000",
        "currency": "GBP",
        "owner": "Mira Chen",
        "stage": "Commit",
        "probability": "80",
        "close_date": "2026-04-03",
        "forecast_category": "Commit",
        "last_contact_date": "2026-02-19",
        "next_step": "Wait for the validation outline from quality.",
        "follow_up_date": "2026-03-05",
        "commercial_notes": "Forecast moved to Commit on the sheet after the clinic board meeting. Validation outline is still outstanding.",
        "internal_code": "XL-RC-01",
    },
    {
        "excel_opportunity_id": "syn_xl_northline_fleet",
        "hubspot_deal_id": "syn_dl_northline_fleet",
        "company_name": "Northline Castings",
        "opportunity_name": "Fleet Control — foundry",
        "deal_value": "198000",
        "currency": "GBP",
        "owner": "Owen Briggs",
        "stage": "Proposal",
        "probability": "40",
        "close_date": "2026-03-27",
        "forecast_category": "Pipeline",
        "last_contact_date": "2026-02-24",
        "next_step": "Confirm decision criteria.",
        "follow_up_date": "2026-03-09",
        "commercial_notes": "Workbook still uses the original 27 March close. Procurement is comparing Fieldnote on price.",
        "internal_code": "XL-NC-01",
    },
    {
        "excel_opportunity_id": "syn_xl_quill_energy",
        "hubspot_deal_id": "syn_dl_quill_energy",
        "company_name": "Quill Analytics",
        "opportunity_name": "Energy Monitor — estate",
        "deal_value": "154000",
        "currency": "GBP",
        "owner": "Lena Cho",
        "stage": "Negotiation",
        "probability": "high",
        "close_date": "2026-04-09",
        "forecast_category": "Best case",
        "last_contact_date": "2026-02-27",
        "next_step": "Send security pack Friday.",
        "follow_up_date": "2026-03-06",
        "commercial_notes": "Probability entered as high rather than a number. Security pack is the remaining commercial gate.",
        "internal_code": "XL-QA-01",
    },
    {
        "excel_opportunity_id": "syn_xl_bramley_telemetry",
        "hubspot_deal_id": "syn_dl_bramley_telemetry",
        "company_name": "Bramley Cold Store",
        "opportunity_name": "Cold-store telemetry",
        "deal_value": "74000",
        "currency": "GBP",
        "owner": "Jordan Ellis",
        "stage": "Proposal",
        "probability": "55",
        "close_date": "2026-04-15",
        "forecast_category": "Pipeline",
        "last_contact_date": "2026-02-28",
        "next_step": "Send the revised sensor schedule.",
        "follow_up_date": "2026-03-11",
        "commercial_notes": "Sheet owner is Jordan Ellis after the East region handover. Sensor schedule already went out on 28 February.",
        "internal_code": "XL-BC-01",
    },
    {
        "excel_opportunity_id": "syn_xl_pinfold_energy",
        "hubspot_deal_id": "syn_dl_pinfold_energy",
        "company_name": "Pinfold Water",
        "opportunity_name": "Energy Monitor — treatment works",
        "deal_value": "118000",
        "currency": "GBP",
        "owner": "Lena Cho",
        "stage": "Negotiation",
        "probability": "75",
        "close_date": "2026-02-27",
        "forecast_category": "Best case",
        "last_contact_date": "2026-02-20",
        "next_step": "Chase the signed order form.",
        "follow_up_date": "2026-03-03",
        "commercial_notes": "Workbook still shows Negotiation and Best case. Delivery handover is not recorded on this sheet.",
        "internal_code": "XL-PW-01",
    },
    {
        "excel_opportunity_id": "syn_xl_sable_fleet",
        "hubspot_deal_id": "syn_dl_sable_fleet",
        "company_name": "Sable Renewables",
        "opportunity_name": "Fleet Control — service vans",
        "deal_value": "91000",
        "currency": "GBP",
        "owner": "Mira Chen",
        "stage": "Closed Lost",
        "probability": "0",
        "close_date": "2026-03-01",
        "forecast_category": "Closed",
        "last_contact_date": "2026-02-25",
        "next_step": "Record the lost reason after the pilot window call.",
        "follow_up_date": "2026-03-04",
        "commercial_notes": "Sheet marked Closed Lost after Sable asked for a shorter pilot than we can staff. No lost-reason code on the row.",
        "internal_code": "XL-SR-01",
    },
    {
        "excel_opportunity_id": "syn_xl_torvik_camera",
        "hubspot_deal_id": "syn_dl_torvik_camera",
        "company_name": "Torvik Marine",
        "opportunity_name": "Berth camera upgrade",
        "deal_value": "67000",
        "currency": "GBP",
        "owner": "Owen Briggs",
        "stage": "Negotiation",
        "probability": "65",
        "close_date": "2026-04-08",
        "forecast_category": "Best case",
        "last_contact_date": "2026-02-28",
        "next_step": "Confirm camera coverage with operations.",
        "follow_up_date": "2026-03-07",
        "commercial_notes": "Coverage questions still open. Night-shift cameras are not in the current price.",
        "internal_code": "XL-TM-01",
    },
    {
        "excel_opportunity_id": "syn_xl_alder_discovery",
        "hubspot_deal_id": "syn_dl_alder_discovery",
        "company_name": "Alder Circuit Boards",
        "opportunity_name": "Second-site discovery",
        "deal_value": "45000",
        "currency": "GBP",
        "owner": "Owen Briggs",
        "stage": "Discovery",
        "probability": "20",
        "close_date": "",
        "forecast_category": "Pipeline",
        "last_contact_date": "2026-02-25",
        "next_step": "Book a second-site walkthrough.",
        "follow_up_date": "2026-03-12",
        "commercial_notes": "Close date left blank. Discovery meeting happened, but the sheet does not record who attended.",
        "internal_code": "XL-AC-02",
    },
    {
        "excel_opportunity_id": "syn_xl_westmere_won",
        "hubspot_deal_id": "syn_dl_westmere_won",
        "company_name": "Westmere Ports",
        "opportunity_name": "Berth access control renewal",
        "deal_value": "42000",
        "currency": "GBP",
        "owner": "Mira Chen",
        "stage": "Closed Won",
        "probability": "100",
        "close_date": "2026-01-30",
        "forecast_category": "Closed",
        "last_contact_date": "2026-01-28",
        "next_step": "Hand over to delivery.",
        "follow_up_date": "2026-02-06",
        "commercial_notes": "Renewal signed. Delivery kickoff still needs a named Westmere contact.",
        "internal_code": "XL-WP-02",
    },
    {
        "excel_opportunity_id": "syn_xl_quill_lost",
        "hubspot_deal_id": "syn_dl_quill_lost",
        "company_name": "Quill Analytics",
        "opportunity_name": "Energy Monitor — archive store",
        "deal_value": "38000",
        "currency": "GBP",
        "owner": "Lena Cho",
        "stage": "Closed Lost",
        "probability": "0",
        "close_date": "2026-01-28",
        "forecast_category": "Closed",
        "last_contact_date": "2026-01-27",
        "next_step": "No open action.",
        "follow_up_date": "",
        "commercial_notes": "Archive store evaluation stopped. Keep the estate opportunity separate.",
        "internal_code": "XL-QA-02",
    },
    {
        "excel_opportunity_id": "syn_xl_harbour_spares",
        "hubspot_deal_id": "syn_dl_harbour_spares",
        "company_name": "Harbour & Pike Foods",
        "opportunity_name": "Plant OS — spares kit",
        "deal_value": "TBC",
        "currency": "GBP",
        "owner": "Lena Cho",
        "stage": "Qualification",
        "probability": "15",
        "close_date": "2026-04-30",
        "forecast_category": "Pipeline",
        "last_contact_date": "2026-02-17",
        "next_step": "Confirm the spares list.",
        "follow_up_date": "2026-03-13",
        "commercial_notes": "Value left as TBC until the spares list is confirmed. Do not treat this as a zero-value kit.",
        "internal_code": "XL-HP-02",
    },
    {
        "excel_opportunity_id": "syn_xl_redfern_training",
        "hubspot_deal_id": "syn_dl_redfern_training",
        "company_name": "Redfern Clinics",
        "opportunity_name": "Quality Suite training add-on",
        "deal_value": "22000",
        "currency": "GBP",
        "owner": "",
        "stage": "Proposal",
        "probability": "35",
        "close_date": "2026-04-21",
        "forecast_category": "Pipeline",
        "last_contact_date": "2026-02-27",
        "next_step": "Replace the departed champion.",
        "follow_up_date": "2026-03-08",
        "commercial_notes": "Owner cell is blank after the champion left. Training add-on still needs a named seller.",
        "internal_code": "XL-RC-02",
    },
    {
        "excel_opportunity_id": "syn_xl_northline_renewal",
        "hubspot_deal_id": "syn_dl_northline_renewal",
        "company_name": "Northline Castings",
        "opportunity_name": "Fleet Control — maintenance renewal",
        "deal_value": "54000",
        "currency": "GBP",
        "owner": "Owen Briggs",
        "stage": "Commit",
        "probability": "85",
        "close_date": "31/02/2027",
        "forecast_category": "Commit",
        "last_contact_date": "2026-03-01",
        "next_step": "Collect the signed renewal.",
        "follow_up_date": "2026-03-14",
        "commercial_notes": "Close date typed as 31/02/2027. Legal still has the renewal paperwork.",
        "internal_code": "XL-NC-02",
    },
    {
        "excel_opportunity_id": "syn_xl_bramley_racking",
        "hubspot_deal_id": "syn_dl_bramley_racking",
        "company_name": "Bramley Cold Store",
        "opportunity_name": "Racking sensors",
        "deal_value": "29000",
        "currency": "GBP",
        "owner": "Jordan Ellis",
        "stage": "Discovery",
        "probability": "25",
        "close_date": "2026-05-14",
        "forecast_category": "Pipeline",
        "last_contact_date": "2026-02-19",
        "next_step": "Book the site survey.",
        "follow_up_date": "2026-03-18",
        "commercial_notes": "Same HubSpot deal id is also written on the spare-bay row. Site survey is not booked.",
        "internal_code": "XL-BC-02",
    },
    {
        "excel_opportunity_id": "syn_xl_bramley_spare",
        "hubspot_deal_id": "syn_dl_bramley_racking",
        "company_name": "Bramley Cold Store",
        "opportunity_name": "Racking sensors — spare bay",
        "deal_value": "12000",
        "currency": "GBP",
        "owner": "Jordan Ellis",
        "stage": "Qualification",
        "probability": "10",
        "close_date": "2026-05-28",
        "forecast_category": "Pipeline",
        "last_contact_date": "2026-02-21",
        "next_step": "Confirm whether the spare bay is in this year's budget.",
        "follow_up_date": "2026-03-20",
        "commercial_notes": "Spare-bay sensors copied the racking HubSpot id. Treat the duplicated id as unresolved.",
        "internal_code": "XL-BC-03",
    },
    {
        "excel_opportunity_id": "syn_xl_torvik_tablets",
        "hubspot_deal_id": "HS-NOT-A-DEAL",
        "company_name": "Torvik Marine",
        "opportunity_name": "Crew tablets",
        "deal_value": "16000",
        "currency": "EUR",
        "owner": "Owen Briggs",
        "stage": "Qualification",
        "probability": "20",
        "close_date": "2026-05-01",
        "forecast_category": "Pipeline",
        "last_contact_date": "2026-02-23",
        "next_step": "Confirm the crew count.",
        "follow_up_date": "2026-03-17",
        "commercial_notes": "HubSpot id typed as HS-NOT-A-DEAL. Sheet currency is EUR while the rest of the book is GBP.",
        "internal_code": "XL-TM-02",
    },
    {
        "excel_opportunity_id": "syn_xl_marlow_dyehouse",
        "hubspot_deal_id": "",
        "company_name": "Marlow Textiles",
        "opportunity_name": "Plant OS — dye house",
        "deal_value": "98000",
        "currency": "GBP",
        "owner": "Lena Cho",
        "stage": "Discovery",
        "probability": "30",
        "close_date": "2026-05-20",
        "forecast_category": "Pipeline",
        "last_contact_date": "2026-02-26",
        "next_step": "Walk the dye-house line with the plant engineer.",
        "follow_up_date": "2026-03-19",
        "commercial_notes": "Excel-only opportunity. No HubSpot deal exists for Marlow Textiles in the synthetic pack.",
        "internal_code": "XL-MT-01",
    },
    {
        "excel_opportunity_id": "syn_xl_unnamed_hold",
        "hubspot_deal_id": "syn_dl_absent_from_pack",
        "company_name": "Quill Analytics",
        "opportunity_name": "",
        "deal_value": "12000",
        "currency": "GBP",
        "owner": "Lena Cho",
        "stage": "Verbal yes",
        "probability": "90",
        "close_date": "2026-04-18",
        "forecast_category": "Best case",
        "last_contact_date": "2026-02-22",
        "next_step": "Ask Lena to name the hold row.",
        "follow_up_date": "2026-03-15",
        "commercial_notes": "Opportunity name left blank. Stage entered as Verbal yes, which is not a known pipeline stage.",
        "internal_code": "XL-QA-03",
    },
)


def rows_for_version(version: str) -> tuple[dict, ...]:
    if version not in VERSIONS:
        raise ValueError(f"Unknown synthetic Excel version {version}.")
    rows = [deepcopy(row) for row in _V1_ROWS]
    if version in {"v2", "v3"}:
        torvik = _row(rows, "syn_xl_torvik_camera")
        torvik["deal_value"] = "79000"
        torvik["next_step"] = "Price the night-shift cameras and send the revised coverage plan."
        torvik["last_contact_date"] = "2026-03-12"
        torvik["follow_up_date"] = "2026-03-18"
        torvik["commercial_notes"] = (
            "Excel value moved to 79000 after operations added night-shift cameras. "
            "HubSpot has not been updated."
        )
    if version == "v3":
        westmere = _row(rows, "syn_xl_westmere_berth")
        westmere["close_date"] = "2026-05-01"
        westmere["last_contact_date"] = "2026-03-18"
        westmere["follow_up_date"] = "2026-03-25"
        westmere["commercial_notes"] = (
            "Excel close date moved to 1 May after the berth window slipped again. "
            "HubSpot still shows the February close-date change."
        )
        westmere["next_step"] = "Confirm the May berth window with the operations director."
    return tuple(rows)


def version_for_date(as_of: date) -> str:
    chosen = "v1"
    for key, meta in VERSIONS.items():
        if as_of >= meta["effective_date"]:
            chosen = key
    return chosen


def _row(rows: list[dict], excel_id: str) -> dict:
    for row in rows:
        if row["excel_opportunity_id"] == excel_id:
            return row
    raise KeyError(excel_id)
