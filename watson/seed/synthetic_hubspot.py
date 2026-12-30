"""Fictional HubSpot-shaped synthetic pack.

Every company, contact, owner, deal, and activity is invented. Identifiers use
a syn_ prefix. Email addresses use example.com. Nothing here is copied from
Helios, the HubSpot stand-in, a real portal, or a real workbook.
"""

from __future__ import annotations

PACK_LABEL = "synthetic-hubspot-s2"

OWNERS = (
    {"id": "syn_own_mira", "firstName": "Mira", "lastName": "Chen", "email": "mira.chen@example.com"},
    {"id": "syn_own_owen", "firstName": "Owen", "lastName": "Briggs", "email": "owen.briggs@example.com"},
    {"id": "syn_own_lena", "firstName": "Lena", "lastName": "Cho", "email": "lena.cho@example.com"},
)

PIPELINES = (
    {
        "id": "syn_pipe_sales",
        "label": "Synthetic sales",
        "stages": (
            {"id": "qualification", "label": "Qualification"},
            {"id": "discovery", "label": "Discovery"},
            {"id": "proposal", "label": "Proposal"},
            {"id": "negotiation", "label": "Negotiation"},
            {"id": "commit", "label": "Commit"},
            {"id": "closedwon", "label": "Closed Won"},
            {"id": "closedlost", "label": "Closed Lost"},
        ),
    },
)

COMPANIES = (
    {"id": "syn_co_westmere", "name": "Westmere Ports", "industry": "Ports", "region": "UK South", "modified": "2026-02-10T09:00:00Z"},
    {"id": "syn_co_alder", "name": "Alder Circuit Boards", "industry": "Electronics", "region": "UK Midlands", "modified": "2026-02-11T09:00:00Z"},
    {"id": "syn_co_harbour", "name": "Harbour & Pike Foods", "industry": "Food manufacturing", "region": "UK North", "modified": "2026-02-12T09:00:00Z"},
    {"id": "syn_co_redfern", "name": "Redfern Clinics", "industry": "Healthcare", "region": "UK South", "modified": "2026-02-12T10:00:00Z"},
    {"id": "syn_co_northline", "name": "Northline Castings", "industry": "Foundry", "region": "UK North", "modified": "2026-02-13T09:00:00Z"},
    {"id": "syn_co_quill", "name": "Quill Analytics", "industry": "Software", "region": "UK South", "modified": "2026-02-13T10:00:00Z"},
    {"id": "syn_co_bramley", "name": "Bramley Cold Store", "industry": "Logistics", "region": "UK East", "modified": "2026-02-14T09:00:00Z"},
    {"id": "syn_co_ellison", "name": "Ellison Tools", "industry": "Industrial", "region": "UK Midlands", "modified": "2026-02-14T10:00:00Z"},
    {"id": "syn_co_pinfold", "name": "Pinfold Water", "industry": "Utilities", "region": "UK West", "modified": "2026-02-15T09:00:00Z"},
    {"id": "syn_co_sable", "name": "Sable Renewables", "industry": "Energy", "region": "UK Scotland", "modified": "2026-02-15T10:00:00Z"},
    {"id": "syn_co_torvik", "name": "Torvik Marine", "industry": "Marine", "region": "UK South", "modified": "2026-02-16T09:00:00Z"},
)

CONTACTS = (
    {"id": "syn_ct_westmere_ops", "firstname": "Hannah", "lastname": "Cole", "role": "operations director", "company": "syn_co_westmere", "deal": "syn_dl_westmere_berth", "modified": "2026-02-10T09:10:00Z"},
    {"id": "syn_ct_alder_eng", "firstname": "Ravi", "lastname": "Mehta", "role": "technical evaluator", "company": "syn_co_alder", "deal": "syn_dl_alder_pilot", "modified": "2026-02-11T09:10:00Z"},
    {"id": "syn_ct_harbour_fd", "firstname": "Elena", "lastname": "Pike", "role": "economic buyer", "company": "syn_co_harbour", "deal": "syn_dl_harbour_plant", "modified": "2026-02-12T09:10:00Z"},
    {"id": "syn_ct_redfern_qa", "firstname": "Noah", "lastname": "Baird", "role": "technical evaluator", "company": "syn_co_redfern", "deal": "syn_dl_redfern_quality", "modified": "2026-02-12T10:10:00Z"},
    {"id": "syn_ct_northline_proc", "firstname": "Amelia", "lastname": "Grant", "role": "procurement", "company": "syn_co_northline", "deal": "syn_dl_northline_fleet", "modified": "2026-02-13T09:10:00Z"},
    {"id": "syn_ct_northline_champ", "firstname": "Chris", "lastname": "Adeyemi", "role": "champion", "company": "syn_co_northline", "deal": "syn_dl_northline_fleet", "modified": "2026-02-13T09:20:00Z"},
    {"id": "syn_ct_quill_sec", "firstname": "Sofia", "lastname": "Lang", "role": "technical evaluator", "company": "syn_co_quill", "deal": "syn_dl_quill_energy", "modified": "2026-02-13T10:10:00Z"},
    {"id": "syn_ct_bramley_ops", "firstname": "Callum", "lastname": "Reid", "role": "champion", "company": "syn_co_bramley", "deal": "syn_dl_bramley_telemetry", "modified": "2026-02-14T09:10:00Z"},
    {"id": "syn_ct_ellison_qa", "firstname": "Isla", "lastname": "Fraser", "role": "technical evaluator", "company": "syn_co_ellison", "deal": "syn_dl_ellison_quality", "modified": "2026-02-14T10:10:00Z"},
    {"id": "syn_ct_pinfold_pm", "firstname": "Marcus", "lastname": "Dunn", "role": "economic buyer", "company": "syn_co_pinfold", "deal": "syn_dl_pinfold_energy", "modified": "2026-02-15T09:10:00Z"},
    {"id": "syn_ct_sable_fleet", "firstname": "Priya", "lastname": "Nair", "role": "champion", "company": "syn_co_sable", "deal": "syn_dl_sable_fleet", "modified": "2026-02-15T10:10:00Z"},
    {"id": "syn_ct_torvik_ops", "firstname": "Jonas", "lastname": "Holm", "role": "operations director", "company": "syn_co_torvik", "deal": "syn_dl_torvik_camera", "modified": "2026-02-16T09:10:00Z"},
    {"id": "syn_ct_redfern_departed", "firstname": "Helen", "lastname": "Crowe", "role": "departed champion", "company": "syn_co_redfern", "deal": "syn_dl_redfern_training", "modified": "2026-02-18T09:10:00Z"},
)

DEALS = (
    {
        "id": "syn_dl_westmere_berth",
        "company": "syn_co_westmere",
        "owner": "syn_own_mira",
        "versions": (
            {"modified": "2026-02-10T11:00:00Z", "name": "Berth planning rollout", "stage": "proposal", "value": "240000", "close": "2026-04-10", "next_step": "Book the operations review."},
            {"modified": "2026-02-20T11:00:00Z", "name": "Berth planning rollout", "stage": "proposal", "value": "240000", "close": "2026-04-24", "next_step": "Follow up with the operations director."},
        ),
    },
    {
        "id": "syn_dl_alder_pilot",
        "company": "syn_co_alder",
        "owner": "syn_own_owen",
        "versions": (
            {"modified": "2026-02-11T11:00:00Z", "name": "Line telemetry pilot", "stage": "negotiation", "value": "86000", "close": "2026-03-28", "next_step": "Hold the booked technical review."},
        ),
    },
    {
        "id": "syn_dl_harbour_plant",
        "company": "syn_co_harbour",
        "owner": "syn_own_lena",
        "versions": (
            {"modified": "2026-02-24T11:00:00Z", "name": "Plant OS — two sites", "stage": "proposal", "value": "185000", "close": "2026-04-17", "next_step": ""},
            {"modified": "2026-03-09T11:00:00Z", "name": "Plant OS — two sites", "stage": "proposal", "value": "185000", "close": "2026-04-17", "next_step": "Prepare the three-year price and phased payment schedule."},
        ),
    },
    {
        "id": "syn_dl_redfern_quality",
        "company": "syn_co_redfern",
        "owner": "syn_own_mira",
        "versions": (
            {"modified": "2026-02-18T11:00:00Z", "name": "Quality Suite — clean rooms", "stage": "negotiation", "value": "132000", "close": "2026-04-03", "next_step": "Agree who writes the validation outline."},
        ),
    },
    {
        "id": "syn_dl_northline_fleet",
        "company": "syn_co_northline",
        "owner": "syn_own_owen",
        "versions": (
            {"modified": "2026-02-13T11:00:00Z", "name": "Fleet Control — foundry", "stage": "proposal", "value": "198000", "close": "2026-03-27", "next_step": "Confirm decision criteria."},
            {"modified": "2026-02-26T11:00:00Z", "name": "Fleet Control — foundry", "stage": "proposal", "value": "198000", "close": "2026-04-17", "next_step": "Confirm decision criteria and implementation timetable."},
            {"modified": "2026-03-18T11:00:00Z", "name": "Fleet Control — foundry", "stage": "proposal", "value": "186000", "close": "2026-04-17", "next_step": "Confirm decision criteria and implementation timetable."},
        ),
    },
    {
        "id": "syn_dl_quill_energy",
        "company": "syn_co_quill",
        "owner": "syn_own_lena",
        "versions": (
            {"modified": "2026-02-27T11:00:00Z", "name": "Energy Monitor — estate", "stage": "negotiation", "value": "154000", "close": "2026-04-09", "next_step": "Send security pack Friday."},
        ),
    },
    {
        "id": "syn_dl_bramley_telemetry",
        "company": "syn_co_bramley",
        "owner": "syn_own_mira",
        "versions": (
            {"modified": "2026-02-19T11:00:00Z", "name": "Cold-store telemetry", "stage": "proposal", "value": "74000", "close": "2026-04-15", "next_step": "Send the revised sensor schedule."},
        ),
    },
    {
        "id": "syn_dl_ellison_quality",
        "company": "syn_co_ellison",
        "owner": "syn_own_owen",
        "versions": (
            {"modified": "2026-02-21T11:00:00Z", "name": "Quality Suite — toolroom", "stage": "discovery", "value": "61000", "close": "2026-05-08", "next_step": "Confirm the toolroom audit scope."},
        ),
    },
    {
        "id": "syn_dl_pinfold_energy",
        "company": "syn_co_pinfold",
        "owner": "syn_own_lena",
        "versions": (
            {"modified": "2026-02-06T11:00:00Z", "name": "Energy Monitor — treatment works", "stage": "commit", "value": "118000", "close": "2026-02-27", "next_step": "Issue the order form."},
            {"modified": "2026-02-27T15:00:00Z", "name": "Energy Monitor — treatment works", "stage": "closedwon", "value": "118000", "close": "2026-02-27", "next_step": "Hand over to delivery."},
        ),
    },
    {
        "id": "syn_dl_sable_fleet",
        "company": "syn_co_sable",
        "owner": "syn_own_mira",
        "versions": (
            {"modified": "2026-02-22T11:00:00Z", "name": "Fleet Control — service vans", "stage": "proposal", "value": "91000", "close": "2026-04-02", "next_step": "Review the pilot scope."},
        ),
    },
    {
        "id": "syn_dl_torvik_camera",
        "company": "syn_co_torvik",
        "owner": "syn_own_owen",
        "versions": (
            {"modified": "2026-02-23T11:00:00Z", "name": "Berth camera upgrade", "stage": "negotiation", "value": "67000", "close": "2026-04-08", "next_step": "Confirm camera coverage with operations."},
        ),
    },
    {
        "id": "syn_dl_alder_discovery",
        "company": "syn_co_alder",
        "owner": "syn_own_owen",
        "versions": (
            {"modified": "2026-02-25T11:00:00Z", "name": "Second-site discovery", "stage": "discovery", "value": "45000", "close": "2026-05-22", "next_step": ""},
        ),
    },
    {
        "id": "syn_dl_westmere_won",
        "company": "syn_co_westmere",
        "owner": "syn_own_mira",
        "versions": (
            {"modified": "2026-01-20T11:00:00Z", "name": "Berth access control renewal", "stage": "closedwon", "value": "42000", "close": "2026-01-30", "next_step": "Hand over to delivery."},
        ),
    },
    {
        "id": "syn_dl_quill_lost",
        "company": "syn_co_quill",
        "owner": "syn_own_lena",
        "versions": (
            {"modified": "2026-01-22T11:00:00Z", "name": "Energy Monitor — archive store", "stage": "closedlost", "value": "38000", "close": "2026-01-28", "next_step": "No open action."},
        ),
    },
    {
        "id": "syn_dl_harbour_spares",
        "company": "syn_co_harbour",
        "owner": "syn_own_lena",
        "versions": (
            {"modified": "2026-02-17T11:00:00Z", "name": "Plant OS — spares kit", "stage": "qualification", "value": "18000", "close": "2026-04-30", "next_step": "Confirm the spares list."},
        ),
    },
    {
        "id": "syn_dl_redfern_training",
        "company": "syn_co_redfern",
        "owner": "syn_own_mira",
        "versions": (
            {"modified": "2026-02-18T12:00:00Z", "name": "Quality Suite — training add-on", "stage": "proposal", "value": "22000", "close": "2026-04-21", "next_step": "Replace the departed champion."},
            {"modified": "2026-02-28T12:00:00Z", "name": "Quality Suite training add-on", "stage": "proposal", "value": "22000", "close": "2026-04-21", "next_step": "Replace the departed champion."},
        ),
    },
    {
        "id": "syn_dl_northline_renewal",
        "company": "syn_co_northline",
        "owner": "syn_own_owen",
        "versions": (
            {"modified": "2026-02-16T11:00:00Z", "name": "Fleet Control — maintenance renewal", "stage": "commit", "value": "54000", "close": "2026-03-20", "next_step": "Collect the signed renewal."},
        ),
    },
    {
        "id": "syn_dl_bramley_racking",
        "company": "syn_co_bramley",
        "owner": "syn_own_mira",
        "versions": (
            {"modified": "2026-02-19T12:00:00Z", "name": "Racking sensors", "stage": "discovery", "value": "29000", "close": "2026-05-14", "next_step": "Book the site survey."},
        ),
    },
    {
        "id": "syn_dl_torvik_tablets",
        "company": "syn_co_torvik",
        "owner": "syn_own_owen",
        "versions": (
            {"modified": "2026-02-23T12:00:00Z", "name": "Crew tablets", "stage": "qualification", "value": "16000", "close": "2026-05-01", "next_step": "Confirm the crew count."},
        ),
    },
)

ACTIVITIES = (
    {"id": "syn_mt_westmere_review", "kind": "meetings", "company": "syn_co_westmere", "deal": "syn_dl_westmere_berth", "occurred": "2026-02-27T10:00:00Z", "props": {"hs_meeting_title": "Westmere operations review completed", "hs_meeting_outcome": "COMPLETED", "hs_meeting_direction": "CUSTOMER"}},
    {"id": "syn_tk_westmere_follow", "kind": "tasks", "company": "syn_co_westmere", "deal": "syn_dl_westmere_berth", "occurred": "2026-02-27T11:00:00Z", "due": "2026-03-18", "props": {"hs_task_subject": "Follow up with the operations director", "hs_task_status": "NOT_STARTED", "hs_task_type": "TODO"}},
    {"id": "syn_nt_westmere_later", "kind": "notes", "company": "syn_co_westmere", "deal": "syn_dl_westmere_berth", "occurred": "2026-03-20T09:00:00Z", "props": {"hs_note_body": "Left a voicemail. No reply."}},
    {"id": "syn_cl_alder_scope", "kind": "calls", "company": "syn_co_alder", "deal": "syn_dl_alder_pilot", "occurred": "2026-03-01T14:00:00Z", "props": {"hs_call_title": "Alder confirmed pilot scope", "hs_call_direction": "OUTBOUND", "hs_call_status": "COMPLETED"}},
    {"id": "syn_mt_alder_booked", "kind": "meetings", "company": "syn_co_alder", "deal": "syn_dl_alder_pilot", "occurred": "2026-03-01T16:00:00Z", "props": {"hs_meeting_title": "Alder technical review booked", "hs_meeting_outcome": "SCHEDULED", "hs_meeting_direction": "CUSTOMER"}},
    {"id": "syn_em_harbour_proposal", "kind": "emails", "company": "syn_co_harbour", "deal": "syn_dl_harbour_plant", "occurred": "2026-02-24T09:30:00Z", "props": {"hs_email_subject": "Harbour proposal for two sites", "hs_email_direction": "EMAIL", "hs_email_status": "SENT"}},
    {"id": "syn_em_harbour_pricing", "kind": "emails", "company": "syn_co_harbour", "deal": "syn_dl_harbour_plant", "occurred": "2026-03-06T08:45:00Z", "props": {"hs_email_subject": "Finance asked for a three-year price and phased payment schedule", "hs_email_direction": "INCOMING_EMAIL", "hs_email_status": "RECEIVED"}},
    {"id": "syn_cl_redfern_objection", "kind": "calls", "company": "syn_co_redfern", "deal": "syn_dl_redfern_quality", "occurred": "2026-02-25T15:00:00Z", "props": {"hs_call_title": "Quality lead said Commit needs a validation outline", "hs_call_direction": "INBOUND", "hs_call_status": "COMPLETED"}},
    {"id": "syn_em_redfern_outline", "kind": "emails", "company": "syn_co_redfern", "deal": "syn_dl_redfern_quality", "occurred": "2026-02-26T09:15:00Z", "props": {"hs_email_subject": "Please send the validation outline", "hs_email_direction": "INCOMING_EMAIL", "hs_email_status": "RECEIVED"}},
    {"id": "syn_nt_redfern_objection", "kind": "notes", "company": "syn_co_redfern", "deal": "syn_dl_redfern_quality", "occurred": "2026-02-26T10:00:00Z", "props": {"hs_note_body": "Customer objection: validation outline still missing."}},
    {"id": "syn_em_northline_competitor", "kind": "emails", "company": "syn_co_northline", "deal": "syn_dl_northline_fleet", "occurred": "2026-02-24T13:00:00Z", "props": {"hs_email_subject": "Procurement is also evaluating Fieldnote on price and implementation time", "hs_email_direction": "INCOMING_EMAIL", "hs_email_status": "RECEIVED"}},
    {"id": "syn_cl_northline_pilot", "kind": "calls", "company": "syn_co_northline", "deal": "syn_dl_northline_fleet", "occurred": "2026-02-26T16:00:00Z", "props": {"hs_call_title": "Champion said Fieldnote offered a shorter pilot", "hs_call_direction": "OUTBOUND", "hs_call_status": "COMPLETED"}},
    {"id": "syn_cl_quill_pack", "kind": "calls", "company": "syn_co_quill", "deal": "syn_dl_quill_energy", "occurred": "2026-02-27T11:30:00Z", "props": {"hs_call_title": "Customer asked for a security pack by Friday", "hs_call_direction": "INBOUND", "hs_call_status": "COMPLETED"}},
    {"id": "syn_tk_quill_pack", "kind": "tasks", "company": "syn_co_quill", "deal": "syn_dl_quill_energy", "occurred": "2026-02-27T12:00:00Z", "due": "2026-03-06", "props": {"hs_task_subject": "Send security pack", "hs_task_status": "NOT_STARTED", "hs_task_type": "TODO"}},
    {"id": "syn_em_bramley_schedule", "kind": "emails", "company": "syn_co_bramley", "deal": "syn_dl_bramley_telemetry", "occurred": "2026-02-28T10:00:00Z", "props": {"hs_email_subject": "Revised sensor schedule sent", "hs_email_direction": "EMAIL", "hs_email_status": "SENT"}},
    {"id": "syn_tk_bramley_done", "kind": "tasks", "company": "syn_co_bramley", "deal": "syn_dl_bramley_telemetry", "occurred": "2026-02-28T10:30:00Z", "props": {"hs_task_subject": "Send the revised sensor schedule", "hs_task_status": "COMPLETED", "hs_task_type": "TODO"}},
    {"id": "syn_mt_ellison_scope", "kind": "meetings", "company": "syn_co_ellison", "deal": "syn_dl_ellison_quality", "occurred": "2026-02-27T13:00:00Z", "props": {"hs_meeting_title": "Toolroom scope workshop", "hs_meeting_outcome": "COMPLETED", "hs_meeting_direction": "CUSTOMER"}},
    {"id": "syn_em_pinfold_order", "kind": "emails", "company": "syn_co_pinfold", "deal": "syn_dl_pinfold_energy", "occurred": "2026-02-26T09:00:00Z", "props": {"hs_email_subject": "Pinfold confirmed the order", "hs_email_direction": "INCOMING_EMAIL", "hs_email_status": "RECEIVED"}},
    {"id": "syn_cl_sable_pilot", "kind": "calls", "company": "syn_co_sable", "deal": "syn_dl_sable_fleet", "occurred": "2026-02-25T11:00:00Z", "props": {"hs_call_title": "Sable asked for a shorter pilot window", "hs_call_direction": "INBOUND", "hs_call_status": "COMPLETED"}},
    {"id": "syn_em_torvik_coverage", "kind": "emails", "company": "syn_co_torvik", "deal": "syn_dl_torvik_camera", "occurred": "2026-02-28T14:00:00Z", "props": {"hs_email_subject": "Camera coverage questions from operations", "hs_email_direction": "INCOMING_EMAIL", "hs_email_status": "RECEIVED"}},
    {"id": "syn_mt_alder_unknown", "kind": "meetings", "company": "syn_co_alder", "deal": "syn_dl_alder_discovery", "occurred": "2026-02-25T16:00:00Z", "props": {"hs_meeting_title": "Second-site discovery meeting with no recorded direction", "hs_meeting_outcome": "COMPLETED"}},
    {"id": "syn_nt_redfern_departed", "kind": "notes", "company": "syn_co_redfern", "deal": "syn_dl_redfern_training", "occurred": "2026-02-27T09:00:00Z", "props": {"hs_note_body": "Champion has left. Training add-on needs a new owner on the customer side."}},
    {"id": "syn_em_northline_renewal", "kind": "emails", "company": "syn_co_northline", "deal": "syn_dl_northline_renewal", "occurred": "2026-03-01T09:00:00Z", "props": {"hs_email_subject": "Renewal paperwork is with legal", "hs_email_direction": "INCOMING_EMAIL", "hs_email_status": "RECEIVED"}},
    {"id": "syn_tk_harbour_missing", "kind": "tasks", "company": "syn_co_harbour", "deal": "syn_dl_harbour_spares", "occurred": "2026-02-17T12:00:00Z", "props": {"hs_task_subject": "Confirm the spares list", "hs_task_status": "NOT_STARTED", "hs_task_type": "TODO"}},
    {"id": "syn_cl_westmere_won", "kind": "calls", "company": "syn_co_westmere", "deal": "syn_dl_westmere_won", "occurred": "2026-01-28T10:00:00Z", "props": {"hs_call_title": "Renewal confirmed", "hs_call_direction": "OUTBOUND", "hs_call_status": "COMPLETED"}},
    {"id": "syn_em_quill_lost", "kind": "emails", "company": "syn_co_quill", "deal": "syn_dl_quill_lost", "occurred": "2026-01-27T10:00:00Z", "props": {"hs_email_subject": "Archive store evaluation stopped", "hs_email_direction": "INCOMING_EMAIL", "hs_email_status": "RECEIVED"}},
)
