#!/usr/bin/env python3
"""
Breadth validation against the FULL generated dataset (expanded/), covering
all 5 categories and all 30 canonical test_pairs — not just the 3 seed
triggers we've been testing repeatedly. Pure structural validation (no LLM
judge scoring, so no Groq quota burned beyond what the bot itself uses to
compose messages). Does NOT modify bot.py or judge_simulator.py.

Prereq: run generate_dataset.py first to produce ./expanded/.

Usage:
    python run_breadth_eval.py
"""

import json
import re
import time
import urllib.request
from pathlib import Path
from datetime import datetime, timezone

BOT_URL = "http://localhost:8080"
DATASET_DIR = Path("./expanded")
NOW = "2026-04-26T12:00:00Z"  # matches the seed dataset's own era, avoids false expiry drops

# Mirrors bot.py's TRIGGER_KIND_META mapping (read-only reference here — we are NOT
# importing or modifying bot.py, just independently checking its documented behavior).
EXPECTED_CTA = {
    "research_digest": "open_ended", "regulation_change": "open_ended",
    "category_trend_movement": "open_ended", "competitor_opened": "open_ended",
    "festival_upcoming": "open_ended", "milestone_reached": "open_ended",
    "perf_spike": "open_ended", "seasonal_perf_dip": "open_ended",
    "review_theme_emerged": "open_ended", "cde_opportunity": "open_ended",
    "curious_ask_due": "open_ended", "active_planning_intent": "open_ended",
    "dormant_with_vera": "open_ended", "winback_eligible": "open_ended",
    "renewal_due": "binary", "supply_alert": "binary", "gbp_unverified": "binary",
    "ipl_match_today": "binary",
    "recall_due": "multi_choice_slot", "appointment_tomorrow": "multi_choice_slot",
    "trial_followup": "multi_choice_slot", "unplanned_slot_open": "multi_choice_slot",
    "wedding_package_followup": "binary", "chronic_refill_due": "binary",
    "customer_lapsed_soft": "binary", "customer_lapsed_hard": "binary",
}
INTERNAL_ID_PATTERN = re.compile(r"\b(d_\d{4}W\d+_[a-zA-Z0-9_]+|trg_\d+_[a-zA-Z0-9_]+|o_[a-zA-Z0-9_]+|c_\d+_[a-zA-Z0-9_]+)\b")


def post(path, body, timeout=45):
    req = urllib.request.Request(
        f"{BOT_URL}{path}", data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
        return json.loads(resp.read().decode("utf-8")), None
    except Exception as e:
        return None, str(e)


def load_all(subdir, key_field):
    items = {}
    d = DATASET_DIR / subdir
    if not d.exists():
        print(f"  MISSING: {d} — did you run generate_dataset.py?")
        return items
    for f in d.glob("*.json"):
        with open(f) as fp:
            data = json.load(fp)
            key = data.get(key_field)
            if key is None:
                print(f"  WARNING: {f} has no '{key_field}' field, skipping")
                continue
            items[key] = data
    return items


def push(scope, context_id, payload):
    body = {"scope": scope, "context_id": context_id, "version": 1,
            "payload": payload, "delivered_at": datetime.now(timezone.utc).isoformat()}
    result, err = post("/v1/context", body)
    return bool(result and result.get("accepted"))


def main():
    print(f"Loading full dataset from {DATASET_DIR}/ ...")
    categories = load_all("categories", "slug")
    merchants = load_all("merchants", "merchant_id")
    customers = load_all("customers", "customer_id")
    triggers = load_all("triggers", "id")
    test_pairs_path = DATASET_DIR / "test_pairs.json"
    if not test_pairs_path.exists():
        print(f"MISSING: {test_pairs_path} — did you run generate_dataset.py?")
        return
    with open(test_pairs_path) as f:
        test_pairs = json.load(f)["pairs"]

    print(f"  {len(categories)} categories, {len(merchants)} merchants, "
          f"{len(customers)} customers, {len(triggers)} triggers, {len(test_pairs)} test pairs\n")

    print("Pushing all contexts to bot...")
    fail_count = 0
    for slug, payload in categories.items():
        if not push("category", slug, payload):
            fail_count += 1
    for mid, payload in merchants.items():
        if not push("merchant", mid, payload):
            fail_count += 1
    for cid, payload in customers.items():
        if not push("customer", cid, payload):
            fail_count += 1
    for tid, payload in triggers.items():
        if not push("trigger", tid, payload):
            fail_count += 1
    print(f"  Push complete. {fail_count} rejections (expected 0 on a fresh server).\n")

    # Tick through all 30 canonical pairs, batched to respect rate limits / the bot's
    # own semaphore(3) concurrency limit — 6 batches of 5.
    trigger_ids = [p["trigger_id"] for p in test_pairs]
    batch_size = 5
    all_actions = {}
    print(f"Ticking through {len(trigger_ids)} canonical triggers in batches of {batch_size}...")
    for i in range(0, len(trigger_ids), batch_size):
        batch = trigger_ids[i:i + batch_size]
        print(f"  Batch {i // batch_size + 1}: {batch}")
        result, err = post("/v1/tick", {"now": NOW, "available_triggers": batch}, timeout=60)
        if err:
            print(f"    FAILED: {err}")
            continue
        for a in result.get("actions", []):
            all_actions[a["trigger_id"]] = a
        time.sleep(3)  # brief pacing between batches

    print(f"\nGot {len(all_actions)}/{len(trigger_ids)} actions back.\n")

    # ---- Structural validation ----
    results_by_category = {}
    no_action_triggers = []

    for pair in test_pairs:
        tid = pair["trigger_id"]
        trigger = triggers.get(tid)
        if not trigger:
            print(f"  WARNING: trigger {tid} not found in loaded dataset, skipping")
            continue
        kind = trigger.get("kind", "unknown")
        merchant = merchants.get(pair["merchant_id"], {})
        category_slug = merchant.get("category_slug", "unknown")
        category = categories.get(category_slug, {})
        taboo_words = category.get("voice", {}).get("vocab_taboo", [])

        results_by_category.setdefault(category_slug, {"total": 0, "passed": 0, "failures": []})
        results_by_category[category_slug]["total"] += 1

        action = all_actions.get(tid)
        if not action:
            no_action_triggers.append((tid, kind, category_slug))
            continue  # not necessarily a failure — could be correct restraint (expiry/dedup)

        checks_passed = True
        reasons = []

        expected_cta = EXPECTED_CTA.get(kind)
        if expected_cta and action.get("cta") != expected_cta:
            checks_passed = False
            reasons.append(f"cta: expected {expected_cta}, got {action.get('cta')}")

        expected_send_as = "merchant_on_behalf" if pair.get("customer_id") else "vera"
        if action.get("send_as") != expected_send_as:
            checks_passed = False
            reasons.append(f"send_as: expected {expected_send_as}, got {action.get('send_as')}")

        body_text = action.get("body", "")
        if INTERNAL_ID_PATTERN.search(body_text):
            checks_passed = False
            reasons.append("leaked internal id in body")

        if "http://" in body_text or "https://" in body_text:
            checks_passed = False
            reasons.append("URL in body")

        body_lower = body_text.lower()
        hit_taboo = [w for w in taboo_words if w.lower() in body_lower]
        if hit_taboo:
            checks_passed = False
            reasons.append(f"taboo vocab used: {hit_taboo}")

        if not body_text.strip():
            checks_passed = False
            reasons.append("empty body")

        if checks_passed:
            results_by_category[category_slug]["passed"] += 1
        else:
            results_by_category[category_slug]["failures"].append((tid, kind, reasons))

    # ---- Report ----
    print("=" * 70)
    print("STRUCTURAL VALIDATION BY CATEGORY")
    print("=" * 70)
    for cat, stats in sorted(results_by_category.items()):
        print(f"\n{cat}: {stats['passed']}/{stats['total']} passed")
        for tid, kind, reasons in stats["failures"]:
            print(f"  FAIL [{tid}] (kind={kind}): {'; '.join(reasons)}")

    if no_action_triggers:
        print(f"\n{'=' * 70}")
        print(f"NO ACTION RETURNED for {len(no_action_triggers)} trigger(s)")
        print("(may be correct restraint — expired/deduped — or a real gap; inspect):")
        print("=" * 70)
        for tid, kind, cat in no_action_triggers:
            print(f"  {tid} (kind={kind}, category={cat})")

    total = sum(s["total"] for s in results_by_category.values())
    passed = sum(s["passed"] for s in results_by_category.values())
    print(f"\n{'=' * 70}")
    print(f"OVERALL: {passed}/{total} structural pass rate "
          f"({len(no_action_triggers)} returned no action)")
    print("=" * 70)


if __name__ == "__main__":
    main()

