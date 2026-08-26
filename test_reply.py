#!/usr/bin/env python3
"""
/v1/reply smoke test — this endpoint has never been called once since the
rework. Tests: (1) a normal merchant reply that should get a grounded LLM
response, (2) hostile keyword -> should end immediately, (3) same message
repeated 3x -> should end (auto-reply detection), all using the compliance
conversation from test_tick.py so real merchant/trigger context exists.

Run test_tick.py FIRST (or this test's own setup) so the conversation_id
exists in conversation_meta before calling /v1/reply on it.
"""

import json
import urllib.request
from datetime import datetime, timezone

BOT_URL = "http://localhost:8080"
CONVERSATION_ID = "conv_m_001_drmeera_dentist_delhi_trg_002_compliance_dci_radiograph"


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


def send_reply(message, turn_number, label):
    body = {
        "conversation_id": CONVERSATION_ID,
        "merchant_id": "m_001_drmeera_dentist_delhi",
        "customer_id": None,
        "from_role": "merchant",
        "message": message,
        "received_at": datetime.now(timezone.utc).isoformat(),
        "turn_number": turn_number,
    }
    result, err = post("/v1/reply", body)
    print(f"--- {label} ---")
    print(f"  merchant says: \"{message}\"")
    if err:
        print(f"  FAILED: {err}")
    else:
        print(f"  bot response: {json.dumps(result, indent=2, ensure_ascii=False)}")
    print()
    return result


def main():
    print(f"Testing /v1/reply at {BOT_URL}")
    print(f"conversation_id: {CONVERSATION_ID}")
    print("NOTE: run test_tick.py first in this same server session so this")
    print("conversation's meta (merchant/trigger context) actually exists.\n")

    # 1. Genuine commitment signal — should switch to action mode, LLM-backed
    send_reply("Yes please, go ahead and help me audit the X-ray setup", 2, "TEST 1: Commitment signal")

    # 2. Off-topic question — should answer briefly then return to thread
    send_reply("By the way do you also help with GST filing?", 3, "TEST 2: Off-topic question")

    # 3. Hostile keyword — should end immediately, no LLM call needed
    send_reply("This is spam, unsubscribe me", 4, "TEST 3: Hostile keyword (deterministic)")

    # 4. Auto-reply pattern — same message 3x in a row on a FRESH conversation
    auto_conv_id = "conv_test_autoreply"
    for i in range(3):
        body = {
            "conversation_id": auto_conv_id, "merchant_id": "m_001_drmeera_dentist_delhi",
            "customer_id": None, "from_role": "merchant",
            "message": "Thank you for your message. I am currently unavailable.",
            "received_at": datetime.now(timezone.utc).isoformat(), "turn_number": i + 1,
        }
        result, err = post("/v1/reply", body)
        print(f"--- TEST 4: Auto-reply detection, attempt {i+1}/3 ---")
        print(f"  bot response: {json.dumps(result, indent=2, ensure_ascii=False) if result else err}")
        print()

    print("Expected: TEST 1 = action:send with a concrete next step (not another question).")
    print("Expected: TEST 2 = action:send, addresses GST briefly, returns to compliance thread.")
    print("Expected: TEST 3 = action:end, no pitch, no LLM call needed (should be instant).")
    print("Expected: TEST 4 = attempt 1: wait/send normally, attempt 2: wait 24h (same msg twice),")
    print("                    attempt 3: end (same msg 3x = auto-reply pattern).")


if __name__ == "__main__":
    main()