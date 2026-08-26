#!/usr/bin/env python3
"""
Full structural smoke test — pushes category(dentists) + merchant(m_001) +
customer(c_001_priya) + all 3 seed triggers for m_001, then calls /v1/tick
and prints the COMPLETE action JSON for each (not just the body preview),
so we can verify cta/send_as/suppression_key/no-leaked-ids structurally,
not just infer it from the judge's score.
"""

import json
import urllib.request
from datetime import datetime, timezone

BOT_URL = "http://localhost:8080"

DENTISTS_CATEGORY = {
    "slug": "dentists", "display_name": "Dentists",
    "voice": {
        "tone": "peer_clinical", "register": "respectful_collegial",
        "vocab_allowed": ["fluoride varnish", "scaling", "caries", "OPG", "IOPA", "RCT"],
        "vocab_taboo": ["guaranteed", "100% safe", "completely cure", "miracle"],
        "salutation_examples": ["Dr. {first_name}", "Doc"],
    },
    "offer_catalog": [
        {"id": "den_001", "title": "Dental Cleaning @ \u20b9299", "value": "299",
         "audience": "new_user", "type": "service_at_price"}
    ],
    "peer_stats": {"scope": "metro_solo_practices_2026", "avg_rating": 4.4, "avg_review_count": 62, "avg_ctr": 0.030},
    "digest": [
        {"id": "d_2026W17_jida_fluoride", "kind": "research",
         "title": "3-month fluoride varnish recall outperforms 6-month for high-risk adult caries",
         "source": "JIDA Oct 2026, p.14", "trial_n": 2100, "patient_segment": "high_risk_adults",
         "summary": "Multi-center Indian trial shows 38% lower caries recurrence with 3-month vs "
                     "6-month recall in adults with active decay history.",
         "actionable": "Reassess recall interval for adults flagged high-risk in your charting"},
        {"id": "d_2026W17_dci_radiograph", "kind": "compliance",
         "title": "DCI revised radiograph dose limits effective 2026-12-15",
         "source": "Dental Council of India circular 2026-11-04",
         "summary": "Maximum dose per IOPA exposure drops from 1.5 mSv to 1.0 mSv. E-speed film "
                     "passes at the new limit; D-speed does not.",
         "actionable": "Audit your X-ray setup before Dec 15; document E-speed or RVG in your SOPs"},
    ],
    "patient_content_library": [], "seasonal_beats": [], "trend_signals": [],
}

DRMEERA_MERCHANT = {
    "merchant_id": "m_001_drmeera_dentist_delhi", "category_slug": "dentists",
    "identity": {"name": "Dr. Meera's Dental Clinic", "city": "Delhi", "locality": "Lajpat Nagar",
                 "place_id": "ChIJ_LAJPATNAGAR_DENTIST_001", "verified": True,
                 "languages": ["en", "hi"], "owner_first_name": "Meera", "established_year": 2018},
    "subscription": {"status": "active", "plan": "Pro", "days_remaining": 82},
    "performance": {"window_days": 30, "views": 2410, "calls": 18, "directions": 45,
                     "ctr": 0.021, "leads": 9, "delta_7d": {"views_pct": 0.18, "calls_pct": -0.05}},
    "offers": [{"id": "o_meera_001", "title": "Dental Cleaning @ \u20b9299", "status": "active"}],
    "conversation_history": [],
    "customer_aggregate": {"total_unique_ytd": 540, "lapsed_180d_plus": 78,
                            "retention_6mo_pct": 0.38, "high_risk_adult_count": 124},
    "signals": ["stale_posts:22d", "ctr_below_peer_median", "high_risk_adult_cohort"],
}

PRIYA_CUSTOMER = {
    "customer_id": "c_001_priya_for_m001", "merchant_id": "m_001_drmeera_dentist_delhi",
    "identity": {"name": "Priya", "phone_redacted": "<phone>", "language_pref": "hi-en mix", "age_band": "25-35"},
    "relationship": {"first_visit": "2025-11-04", "last_visit": "2026-05-12", "visits_total": 4,
                      "services_received": ["cleaning", "cleaning", "whitening", "cleaning"], "lifetime_value": 1696},
    "state": "lapsed_soft",
    "preferences": {"preferred_slots": "weekday_evening", "channel": "whatsapp", "reminder_opt_in": True},
    "consent": {"opted_in_at": "2025-11-04", "scope": ["recall_reminders", "appointment_reminders"]},
}

TRIGGERS = [
    {
        "id": "trg_001_research_digest_dentists", "scope": "merchant", "kind": "research_digest", "source": "external",
        "merchant_id": "m_001_drmeera_dentist_delhi", "customer_id": None,
        "payload": {"category": "dentists", "top_item_id": "d_2026W17_jida_fluoride"},
        "urgency": 2, "suppression_key": "research:dentists:2026-W17", "expires_at": "2026-05-03T00:00:00Z",
        "_expected_cta": "open_ended", "_expected_send_as": "vera",
    },
    {
        "id": "trg_002_compliance_dci_radiograph", "scope": "merchant", "kind": "regulation_change", "source": "external",
        "merchant_id": "m_001_drmeera_dentist_delhi", "customer_id": None,
        "payload": {"category": "dentists", "top_item_id": "d_2026W17_dci_radiograph", "deadline_iso": "2026-12-15"},
        "urgency": 4, "suppression_key": "compliance:dci_radiograph:2026", "expires_at": "2026-12-15T00:00:00Z",
        "_expected_cta": "open_ended", "_expected_send_as": "vera",
    },
    {
        "id": "trg_003_recall_due_priya", "scope": "customer", "kind": "recall_due", "source": "internal",
        "merchant_id": "m_001_drmeera_dentist_delhi", "customer_id": "c_001_priya_for_m001",
        "payload": {"service_due": "6_month_cleaning", "last_service_date": "2026-05-12", "due_date": "2026-11-12",
                     "available_slots": [{"iso": "2026-11-05T18:00:00+05:30", "label": "Wed 5 Nov, 6pm"},
                                          {"iso": "2026-11-06T17:00:00+05:30", "label": "Thu 6 Nov, 5pm"}]},
        "urgency": 3, "suppression_key": "recall:c_001_priya_for_m001:6mo", "expires_at": "2026-11-30T00:00:00Z",
        "_expected_cta": "multi_choice_slot", "_expected_send_as": "merchant_on_behalf",
    },
]

INTERNAL_ID_MARKERS = ["d_2026W17_", "trg_00", "o_meera_"]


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
    print(f"Testing bot at {BOT_URL}\n")
    print("1. Pushing contexts...")
    push("category", "dentists", DENTISTS_CATEGORY)
    push("merchant", "m_001_drmeera_dentist_delhi", DRMEERA_MERCHANT)
    push("customer", "c_001_priya_for_m001", PRIYA_CUSTOMER)
    for t in TRIGGERS:
        push("trigger", t["id"], {k: v for k, v in t.items() if not k.startswith("_")})

    print("\n2. Calling /v1/tick with all 3 triggers...")
    # Use a 'now' inside the seed dataset's own test window (triggers_seed.json is dated
    # 2026-04-26) rather than real wall-clock time — real time has since drifted past
    # several seed triggers' expires_at, which would make them correctly (but unhelpfully
    # for this smoke test) get filtered out by the expiry check.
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
        if not a:
            print("  ** NO ACTION RETURNED **")
            all_pass = False
            print("=" * 70)
            continue

        print(json.dumps(a, indent=2, ensure_ascii=False))

        checks = []
        cta_ok = a.get("cta") == t["_expected_cta"]
        checks.append(("cta shape", cta_ok, f"expected {t['_expected_cta']}, got {a.get('cta')}"))

        send_as_ok = a.get("send_as") == t["_expected_send_as"]
        checks.append(("send_as", send_as_ok, f"expected {t['_expected_send_as']}, got {a.get('send_as')}"))

        leaked = [m for m in INTERNAL_ID_MARKERS if m in a.get("body", "")]
        id_ok = len(leaked) == 0
        checks.append(("no leaked internal ids", id_ok, f"found: {leaked}" if leaked else "clean"))

        url_ok = "http://" not in a.get("body", "") and "https://" not in a.get("body", "")
        checks.append(("no URL in body", url_ok, "clean" if url_ok else "URL FOUND — hard fail per rubric"))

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