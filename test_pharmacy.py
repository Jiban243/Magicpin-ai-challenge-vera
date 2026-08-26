#!/usr/bin/env python3
"""
Category-breadth smoke test: pharmacies. Tests trigger kinds and taboo-vocab
rules we've never exercised (supply_alert, chronic_refill_due), on a merchant/
customer pair we've never touched (Apollo Pharmacy Jaipur / Mr. Sharma).
"""

import json
import urllib.request
from datetime import datetime, timezone

BOT_URL = "http://localhost:8080"

PHARMACIES_CATEGORY = {
    "slug": "pharmacies", "display_name": "Pharmacies & Medical Stores",
    "voice": {
        "tone": "trustworthy_precise", "register": "neighbourhood_pharmacist",
        "vocab_allowed": ["OTC", "schedule H", "schedule X", "generic", "branded", "molecule",
                            "MRP", "expiry", "batch", "PCR retail", "pharmacist counsel"],
        "vocab_taboo": ["miracle cure", "guaranteed result", "100% safe",
                          "doctor recommended (without disclosure)", "best price (without supporting data)"],
        "salutation_examples": ["Hi {pharmacist_name}", "{pharmacy_name} team"],
    },
    "offer_catalog": [
        {"id": "phr_002", "title": "Free Home Delivery > \u20b9499", "value": "free_delivery",
         "audience": "new_user", "type": "free_addon"},
        {"id": "phr_005", "title": "Senior Citizen 15% OFF (60+ age)", "value": "15%",
         "audience": "senior", "type": "percentage_discount"},
        {"id": "phr_008", "title": "Subscription refill reminder + delivery (chronic Rx)",
         "value": "0", "audience": "repeat_user", "type": "free_service"},
    ],
    "peer_stats": {"scope": "metro_neighbourhood_pharmacies_2026", "avg_rating": 4.6,
                    "avg_review_count": 42, "avg_calls_30d": 22, "repeat_customer_pct": 0.62},
    "digest": [
        {"id": "d_2026W17_atorvastatin_recall", "kind": "alert",
         "title": "Voluntary recall: Specific atorvastatin batches by manufacturer X",
         "source": "CDSCO alert Apr 2026",
         "summary": "Two batches flagged for sub-potency. Customers should be informed; "
                     "replacement available via distributor return chain. No safety risk for "
                     "patients beyond suboptimal LDL control.",
         "actionable": "Pull the batches; WhatsApp affected customers from your repeat-Rx list"}
    ],
    "patient_content_library": [], "seasonal_beats": [], "trend_signals": [],
}

APOLLO_MERCHANT = {
    "merchant_id": "m_009_apollo_pharmacy_jaipur", "category_slug": "pharmacies",
    "identity": {"name": "Apollo Health Plus Pharmacy", "city": "Jaipur", "locality": "Malviya Nagar",
                 "place_id": "ChIJ_MALVIYA_PHARMACY_009", "verified": True,
                 "languages": ["en", "hi"], "owner_first_name": "Ramesh", "established_year": 2016},
    "subscription": {"status": "active", "plan": "Pro", "days_remaining": 60},
    "performance": {"window_days": 30, "views": 1850, "calls": 38, "directions": 95,
                     "ctr": 0.045, "leads": 24, "delta_7d": {"views_pct": 0.06, "calls_pct": 0.08}},
    "offers": [
        {"id": "o_apollo_001", "title": "Free Home Delivery > \u20b9499", "status": "active"},
        {"id": "o_apollo_002", "title": "Senior Citizen 15% OFF", "status": "active"},
    ],
    "conversation_history": [
        {"ts": "2026-04-24T08:00:00Z", "from": "vera",
         "body": "Heads up: voluntary recall on atorvastatin batches X/Y by Mfr Z. Want the customer list filtered for that molecule?",
         "engagement": "merchant_replied"},
        {"ts": "2026-04-24T08:30:00Z", "from": "merchant", "body": "Yes send me the list please",
         "engagement": "intent_action"},
    ],
    "customer_aggregate": {"total_unique_ytd": 1820, "repeat_customer_pct": 0.68, "chronic_rx_count": 240},
    "signals": ["above_peer_calls", "compliance_aware", "high_repeat_rate"],
}

MR_SHARMA_CUSTOMER = {
    "customer_id": "c_013_grandfather_for_m009", "merchant_id": "m_009_apollo_pharmacy_jaipur",
    "identity": {"name": "Mr. Sharma", "phone_redacted": "<phone>", "language_pref": "hi",
                 "age_band": "65-75", "senior_citizen": True},
    "relationship": {"first_visit": "2024-08-10", "last_visit": "2026-04-22", "visits_total": 24,
                      "services_received": ["chronic_rx_metformin", "chronic_rx_atorvastatin",
                                              "chronic_rx_telmisartan"], "lifetime_value": 24600,
                      "chronic_conditions": ["diabetes_t2", "hypertension", "dyslipidemia"]},
    "state": "active",
    "preferences": {"preferred_slots": "morning_delivery", "channel": "whatsapp_via_son",
                      "reminder_opt_in": True, "delivery_address": "saved"},
    "consent": {"opted_in_at": "2024-08-10", "scope": ["refill_reminders", "delivery_notifications", "recall_alerts"]},
}

TRIGGERS = [
    {
        "id": "trg_018_supply_atorvastatin_recall", "scope": "merchant", "kind": "supply_alert", "source": "external",
        "merchant_id": "m_009_apollo_pharmacy_jaipur", "customer_id": None,
        "payload": {"category": "pharmacies", "top_item_id": "d_2026W17_atorvastatin_recall"},
        "urgency": 5, "suppression_key": "alert:atorvastatin:2026-04", "expires_at": "2026-12-31T00:00:00Z",
        "_expected_cta": "binary", "_expected_send_as": "vera",
        "_note": "Merchant already replied 'yes send me the list' to a similar prior message — "
                  "check body doesn't awkwardly re-pitch what's already agreed.",
    },
    {
        "id": "trg_019_chronic_refill_grandfather", "scope": "customer", "kind": "chronic_refill_due", "source": "internal",
        "merchant_id": "m_009_apollo_pharmacy_jaipur", "customer_id": "c_013_grandfather_for_m009",
        "payload": {"molecule_list": ["metformin", "atorvastatin", "telmisartan"],
                     "last_refill": "2026-03-26", "stock_runs_out_iso": "2026-04-28T00:00:00+05:30",
                     "delivery_address_saved": True},
        "urgency": 3, "suppression_key": "refill:c_013_grandfather_for_m009:2026-04",
        "expires_at": "2026-12-31T00:00:00Z",
        "_expected_cta": "binary", "_expected_send_as": "merchant_on_behalf",
        "_note": "Elderly, hi-only language_pref, chronic conditions — check tone stays plain/simple, "
                  "no taboo phrases like 'guaranteed', 'miracle', 'doctor recommended' without disclosure.",
    },
]

TABOO_PHRASES = ["miracle cure", "guaranteed result", "100% safe", "doctor recommended"]
INTERNAL_ID_MARKERS = ["d_2026W17_", "trg_01", "o_apollo_"]


def post(path, body):
    req = urllib.request.Request(
        f"{BOT_URL}{path}", data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        resp = urllib.request.urlopen(req, timeout=30)
        return json.loads(resp.read().decode("utf-8")), None
    except Exception as e:
        return None, str(e)


def push(scope, context_id, payload):
    body = {"scope": scope, "context_id": context_id, "version": 1,
            "payload": payload, "delivered_at": datetime.now(timezone.utc).isoformat()}
    result, err = post("/v1/context", body)
    status = "OK" if result and result.get("accepted") else f"FAILED ({err or result})"
    print(f"  push {scope}/{context_id}: {status}")


def main():
    print(f"Testing bot at {BOT_URL} — PHARMACY category breadth test\n")
    print("1. Pushing contexts...")
    push("category", "pharmacies", PHARMACIES_CATEGORY)
    push("merchant", "m_009_apollo_pharmacy_jaipur", APOLLO_MERCHANT)
    push("customer", "c_013_grandfather_for_m009", MR_SHARMA_CUSTOMER)
    for t in TRIGGERS:
        push("trigger", t["id"], {k: v for k, v in t.items() if not k.startswith("_")})

    print("\n2. Calling /v1/tick...")
    result, err = post("/v1/tick", {
        "now": "2026-04-26T12:00:00Z",
        "available_triggers": [t["id"] for t in TRIGGERS],
    })
    if err:
        print(f"  FAILED: {err}")
        return

    actions = {a["trigger_id"]: a for a in result.get("actions", [])}
    print(f"  Got {len(actions)} action(s)\n")

    all_pass = True
    for t in TRIGGERS:
        a = actions.get(t["id"])
        print("=" * 70)
        print(f"TRIGGER:  {t['id']}  (kind={t['kind']})")
        print(f"NOTE:     {t['_note']}")
        if not a:
            print("  ** NO ACTION RETURNED **")
            all_pass = False
            print("=" * 70)
            continue

        print(json.dumps(a, indent=2, ensure_ascii=False))
        body_lower = a.get("body", "").lower()

        checks = []
        checks.append(("cta shape", a.get("cta") == t["_expected_cta"],
                        f"expected {t['_expected_cta']}, got {a.get('cta')}"))
        checks.append(("send_as", a.get("send_as") == t["_expected_send_as"],
                        f"expected {t['_expected_send_as']}, got {a.get('send_as')}"))
        leaked = [m for m in INTERNAL_ID_MARKERS if m in a.get("body", "")]
        checks.append(("no leaked internal ids", len(leaked) == 0, f"found: {leaked}" if leaked else "clean"))
        checks.append(("no URL in body", "http://" not in body_lower and "https://" not in body_lower,
                        "clean"))
        taboo_hit = [p for p in TABOO_PHRASES if p in body_lower]
        checks.append(("no taboo vocab", len(taboo_hit) == 0, f"found: {taboo_hit}" if taboo_hit else "clean"))

        print("\n  CHECKS:")
        for name, ok, detail in checks:
            mark = "PASS" if ok else "FAIL"
            print(f"    [{mark}] {name}: {detail}")
            if not ok:
                all_pass = False
        print("=" * 70 + "\n")

    print("ALL CHECKS PASSED" if all_pass else "SOME CHECKS FAILED — see above")


if __name__ == "__main__":
    main()