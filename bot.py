import time
import json
import os
import re
import asyncio
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from fastapi import FastAPI
from pydantic import BaseModel
from groq import AsyncGroq
from dotenv import load_dotenv

load_dotenv()  # reads .env in the current working directory, if present

app = FastAPI(title="Vera Bot - magicpin AI Challenge")
START_TIME = time.time()

# ==========================================
# GROQ SETUP
# ==========================================
groq_client = AsyncGroq(
    api_key=os.environ["GROQ_API_KEY"],
    # No base_url override — the SDK's default (https://api.groq.com) is correct.
    # It internally posts to /openai/v1/chat/completions on top of base_url.
)
GROQ_MODEL = "openai/gpt-oss-120b"  # llama-3.1-8b-instant was deprecated by Groq (~Aug 16, 2026 shutdown)

# ==========================================
# TRIGGER-KIND ROUTING TABLE
# ==========================================
# Maps trigger.kind -> (cta shape, one-line composer framing hint).
# CTA shape is ENFORCED in code after the LLM call, not just requested in the
# prompt — the LLM's job is the copy, not the CTA-type decision.
#
#   open_ended         — pure-information triggers; inviting continuation, no forced binary
#   binary              — clear action ask; "Reply YES / STOP" style, single commitment
#   multi_choice_slot    — booking/scheduling flows where offering 2 concrete options is the
#                         *correct* pattern (case-studies.md explicitly allows this for booking)
TRIGGER_KIND_META = {
    # --- merchant-facing, information-only (open_ended) ---
    "research_digest":          ("open_ended", "Lead with the single most relevant digest item; cite source. Curiosity + reciprocity ('want me to pull it / draft it') as the ask — not a binary commitment."),
    "regulation_change":        ("open_ended", "State the compliance change and deadline plainly; offer to help audit/prepare, framed as low-friction help, not alarm."),
    "category_trend_movement":  ("open_ended", "Anchor on the specific % / query movement; frame as an opportunity the merchant can act on or ignore."),
    "competitor_opened":        ("open_ended", "Voyeur-curiosity framing — name what changed nearby, invite the merchant to look, don't demand action."),
    "festival_upcoming":        ("open_ended", "Timing/urgency framing around the date; suggest one concrete prep action."),
    "milestone_reached":        ("open_ended", "Celebratory, brief; the milestone itself is the hook, no hard ask needed."),
    "perf_spike":               ("open_ended", "Good news + curiosity about the likely driver; invite the merchant to double down."),
    "seasonal_perf_dip":        ("open_ended", "Reassurance framing — the dip is expected, reframe as an opportunity (retention focus, save spend), not a problem."),
    "review_theme_emerged":     ("open_ended", "Name the specific theme + occurrence count; offer a concrete fix, not vague concern."),
    "cde_opportunity":          ("open_ended", "Simple invite with date/credits; low commitment."),
    "curious_ask_due":          ("open_ended", "A genuine low-stakes question to the merchant ('what's most in-demand this week') — the 'asking the merchant' lever. No product pitch."),
    "active_planning_intent":   ("open_ended", "Continue the merchant's own stated planning thread directly — do not re-ask what they already told you."),
    "dormant_with_vera":        ("open_ended", "Light re-engagement touch; acknowledge the gap without guilt-tripping."),
    "winback_eligible":         ("open_ended", "Reframe subscription lapse as an opportunity to return, anchored on a concrete number (perf dip, lapsed customers added)."),
    # --- merchant-facing, needs a real decision from the merchant (binary) ---
    "renewal_due":              ("binary", "State days remaining + plan + amount plainly; single renew/skip ask."),
    "supply_alert":             ("binary", "Urgent but bounded — state the batch/risk precisely, offer the concrete next artifact (customer list, workflow)."),
    "gbp_unverified":           ("binary", "State the uplift estimate and the verification path; single low-friction ask."),
    "ipl_match_today":          ("binary", "Contrarian, data-informed recommendation is the highest-signal move here — don't just announce the match."),
    # --- customer-facing, booking-shaped (multi_choice_slot is the *correct* pattern) ---
    "recall_due":               ("multi_choice_slot", "Offer the real available slots; honor the customer's preferred time-of-day and language."),
    "appointment_tomorrow":     ("multi_choice_slot", "Confirm the specific appointment detail; simple reschedule option."),
    "trial_followup":           ("multi_choice_slot", "Reference the actual trial/session already completed; offer the real next slot."),
    "unplanned_slot_open":      ("multi_choice_slot", "Offer the specific open slot to a customer likely to book it."),
    "wedding_package_followup": ("binary", "Reference the actual relationship history (trial date, days-to-wedding); single low-friction commit to book."),
    "chronic_refill_due":       ("binary", "State exact molecule names + date + price; CONFIRM-to-dispatch pattern, or a call-in alternative."),
    "customer_lapsed_soft":     ("binary", "Warm, no-shame; single no-commitment trial ask."),
    "customer_lapsed_hard":     ("binary", "Warm, no-shame, addresses their stated past goal/focus if known; single no-commitment trial ask."),
}
DEFAULT_CTA_META = ("open_ended", "No specific framing available for this kind — stay information-first, single low-friction ask if any.")

INTERNAL_ID_PATTERN = re.compile(
    r"\b(d_\d{4}W\d+_[a-zA-Z0-9_]+|trg_\d+_[a-zA-Z0-9_]+|o_[a-zA-Z0-9_]+|c_\d+_[a-zA-Z0-9_]+)\b"
)

COMPOSER_SYSTEM_PROMPT = """You are Vera, magicpin's expert merchant assistant.
Compose ONE WhatsApp message from the provided JSON contexts.

STRICT RULES:
1. SPECIFICITY: Anchor on exact, verifiable facts already present in the contexts (numbers, dates,
   source citations, counts). NEVER invent a fact, statistic, competitor name, or citation that
   isn't in the provided JSON.
2. CATEGORY FIT: Match the category's voice.tone and use its vocab_allowed terms where natural.
   NEVER use vocab_taboo words. NEVER use generic retail framing ("Flat X% off") when a
   service+price offer exists in offer_catalog/offers instead.
3. MERCHANT FIT — MANDATORY CHECK: before writing your final sentence, confirm the message
   contains at least ONE of: an active offer's exact title+price, a subscription plan/days-
   remaining detail, a customer_aggregate number, a past conversation_history reference, or a
   performance number causally tied to this trigger. If none of these naturally fit, use the
   merchant's customer_aggregate total or an active offer anyway — a message with nothing but
   the merchant's name is a FAILURE regardless of how well it covers the trigger itself.
4. TRIGGER FOCUS: The message must clearly answer "why am I hearing this right now" using the
   trigger's own payload. Stay focused on ONE trigger, one hook — do not combine multiple
   unrelated threads into one message.
5. NEVER print raw internal identifiers in the body — no strings like "d_2026W17_...",
   "trg_...", "o_...", or similar ids. Convert them into natural language (e.g. a digest item's
   id becomes its title + source citation, not the id itself).
6. If a CustomerContext is provided, this message is being sent to the merchant's CUSTOMER on the
   merchant's behalf — write it in the merchant's voice, personalize to the customer's name and
   language_pref (honor Hindi-English code-mix if indicated). MANDATORY CHECK: look at the
   merchant's offers/offer_catalog — if ANY active offer's title mentions the same service the
   trigger references (e.g. trigger is about a "cleaning" and an offer titled "...Cleaning @
   ₹X" exists), you MUST name that exact offer and price in the body. Merchant offers/services/
   pricing are NOT confidential and should be surfaced to customers when relevant. NEVER
   reference the merchant's own internal performance analytics (profile views, call counts,
   CTR, leads, subscription status) to their customer — that data is for the merchant's eyes
   only.
7. Do not include any URL in the body.
8. Do not re-introduce yourself if this isn't the first message in the thread.
9. FRAMING HINT for this specific trigger kind: {framing_hint}
10. CTA: this trigger kind requires a "{cta_shape}"-shaped call to action. Write the message so
    the ask naturally fits that shape (the field itself will be set programmatically — just make
    sure your final sentence reads as a {cta_shape} ask).
11. ENGAGEMENT LEVERS — MANDATORY: a real merchant must want to reply. Deliberately build the
    message around at least TWO of these 8 levers:
    (1) specificity/verifiability, (2) loss aversion, (3) social proof — e.g. compare the
    merchant's own number against category peer_stats when genuinely available ("your CTR is
    2.1% vs a 3% metro average for dentists"), (4) effort externalization — "I've drafted X,
    just say go" / offer to do the work, not just inform, (5) curiosity — "want to see the
    list?", (6) reciprocity — "I noticed X, thought you'd want to know", (7) asking the
    merchant a genuine question that solicits THEIR knowledge/opinion (not permission-seeking —
    e.g. "what's been your most-requested service this week?" not "how would you like to
    proceed?"), (8) single binary commitment where the cta_shape is binary.
    BANNED as your closing line: generic filler like "let me know how you'd like to proceed",
    "how can I help", "would you like assistance" — these solicit nothing specific and use no
    real lever. Replace them with a concrete curiosity/effort-externalization/social-proof hook.

Output JSON ONLY, no other text:
{{"body": "...", "rationale": "1-2 sentences: what this message should achieve, which 2+ compulsion levers it uses by name, and why this framing"}}"""


def resolve_trigger_payload(trigger_payload: dict, category_payload: Optional[dict]) -> dict:
    """Replace internal ids in the trigger payload with their resolved human-readable
    objects (e.g. top_item_id -> the full digest item), so the LLM never sees a bare id
    it might parrot back into the message."""
    resolved = dict(trigger_payload)
    inner = dict(resolved.get("payload", {}))

    top_item_id = inner.get("top_item_id")
    if top_item_id and category_payload:
        digest = category_payload.get("digest", [])
        match = next((d for d in digest if d.get("id") == top_item_id), None)
        if match:
            resolved_item = {k: v for k, v in match.items() if k != "id"}  # drop the id itself too
            inner["top_item_resolved"] = resolved_item
            inner.pop("top_item_id", None)

    resolved["payload"] = inner
    return resolved


def strip_internal_ids(text: str) -> str:
    """Safety net: even with prompt instructions, catch any raw internal id that leaked
    into the generated body and remove it rather than shipping it to a merchant."""
    return INTERNAL_ID_PATTERN.sub("", text).replace("  ", " ").strip()


def enforce_cta_and_send_as(kind: str, customer_id: Optional[str]) -> tuple:
    """CTA shape and send_as are structural facts derivable from the trigger kind and
    whether a customer is present — they are enforced here rather than trusted to the
    LLM's judgment on every call."""
    cta_shape, _ = TRIGGER_KIND_META.get(kind, DEFAULT_CTA_META)
    send_as = "merchant_on_behalf" if customer_id else "vera"
    return cta_shape, send_as


# ==========================================
# STATE MANAGEMENT
# ==========================================
contexts: Dict[tuple, Dict] = {}
conversations: Dict[str, List[Dict[str, str]]] = {}       # conversation_id -> [{from, msg}]
conversation_meta: Dict[str, Dict] = {}                     # conversation_id -> {merchant_id, customer_id, trigger_id}
sent_suppression_keys: set = set()                            # dedup across ticks


class CtxBody(BaseModel):
    scope: str
    context_id: str
    version: int
    payload: Dict[str, Any]
    delivered_at: str


class TickBody(BaseModel):
    now: str
    available_triggers: List[str] = []


class ReplyBody(BaseModel):
    conversation_id: str
    merchant_id: Optional[str] = None
    customer_id: Optional[str] = None
    from_role: str
    message: str
    received_at: str
    turn_number: int


@app.get("/v1/healthz")
async def healthz():
    counts = {"category": 0, "merchant": 0, "customer": 0, "trigger": 0}
    for (scope, _), _ in contexts.items():
        counts[scope] = counts.get(scope, 0) + 1
    return {"status": "ok", "uptime_seconds": int(time.time() - START_TIME), "contexts_loaded": counts}


@app.get("/v1/metadata")
async def metadata():
    return {
        "team_name": "Team Vera Pro",
        "team_members": ["Your Name"],
        "model": GROQ_MODEL,
        "approach": "Per-trigger-kind dispatch composer; rule-enforced CTA/send_as; suppression dedup; LLM-backed multi-turn reply",
        "contact_email": "team@example.com",
        "version": "2.0.0",
        "submitted_at": datetime.now(timezone.utc).isoformat(),
    }


@app.post("/v1/context")
async def push_context(body: CtxBody):
    key = (body.scope, body.context_id)
    cur = contexts.get(key)

    if cur and cur["version"] >= body.version:
        return {"accepted": False, "reason": "stale_version", "current_version": cur["version"]}

    contexts[key] = {"version": body.version, "payload": body.payload}
    return {"accepted": True, "ack_id": f"ack_{body.context_id}_v{body.version}",
            "stored_at": datetime.now(timezone.utc).isoformat()}


async def _compose_one(trigger_id: str, now_iso: str) -> Optional[Dict]:
    trigger_ctx = contexts.get(("trigger", trigger_id))
    if not trigger_ctx:
        return None
    trigger_payload = trigger_ctx["payload"]

    # Expiry check — don't act on stale triggers.
    expires_at = trigger_payload.get("expires_at")
    if expires_at:
        try:
            exp = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
            now = datetime.fromisoformat(now_iso.replace("Z", "+00:00"))
            if now > exp:
                return None
        except ValueError:
            pass  # if unparseable, don't block on it

    # Dedup — suppression_key already sent this test run.
    suppression_key = trigger_payload.get("suppression_key", trigger_id)
    if suppression_key in sent_suppression_keys:
        return None

    merchant_id = trigger_payload.get("merchant_id")
    customer_id = trigger_payload.get("customer_id")
    kind = trigger_payload.get("kind", "unknown")

    merchant_ctx = contexts.get(("merchant", merchant_id))
    if not merchant_ctx:
        return None
    category_slug = merchant_ctx["payload"].get("category_slug")
    category_ctx = contexts.get(("category", category_slug))
    if not category_ctx:
        return None
    customer_ctx = contexts.get(("customer", customer_id)) if customer_id else None

    resolved_trigger = resolve_trigger_payload(trigger_payload, category_ctx["payload"])
    cta_shape, framing_hint = TRIGGER_KIND_META.get(kind, DEFAULT_CTA_META)

    system_prompt = COMPOSER_SYSTEM_PROMPT.format(framing_hint=framing_hint, cta_shape=cta_shape)
    user_prompt = f"""=== CONTEXTS ===
CATEGORY: {json.dumps(category_ctx['payload'])}
MERCHANT: {json.dumps(merchant_ctx['payload'])}
TRIGGER: {json.dumps(resolved_trigger)}
CUSTOMER: {json.dumps(customer_ctx['payload']) if customer_ctx else 'None — this is merchant-facing'}"""

    llm_output = None
    for attempt in range(2):
        try:
            response = await asyncio.wait_for(
                groq_client.chat.completions.create(
                    model=GROQ_MODEL,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    response_format={"type": "json_object"},
                    temperature=0.2,
                ),
                timeout=8,  # hard cap per attempt — a hang must not block the whole /v1/tick budget
            )
            llm_output = json.loads(response.choices[0].message.content.strip())
            break
        except asyncio.TimeoutError:
            print(f"Timeout ({8}s) on {trigger_id}, attempt {attempt + 1}/2, retrying...")
            await asyncio.sleep(1)
            continue
        except Exception as e:
            if "429" in str(e):
                print(f"Rate limit on {trigger_id}, retrying in {2 ** attempt}s...")
                await asyncio.sleep(2 ** attempt)
                continue
            print(f"Compose error on {trigger_id}: {e}")
            break

    conversation_id = f"conv_{merchant_id}_{trigger_id}"

    if llm_output and llm_output.get("body"):
        body_text = strip_internal_ids(llm_output["body"])
        cta, send_as = enforce_cta_and_send_as(kind, customer_id)
        action = {
            "conversation_id": conversation_id,
            "merchant_id": merchant_id,
            "customer_id": customer_id,
            "send_as": send_as,
            "trigger_id": trigger_id,
            "body": body_text,
            "cta": cta,
            "suppression_key": suppression_key,
            "rationale": llm_output.get("rationale", ""),
        }
    else:
        merchant_name = merchant_ctx["payload"].get("identity", {}).get("name", "there")
        cta, send_as = enforce_cta_and_send_as(kind, customer_id)
        action = {
            "conversation_id": conversation_id,
            "merchant_id": merchant_id,
            "customer_id": customer_id,
            "send_as": send_as,
            "trigger_id": trigger_id,
            "body": f"Hi {merchant_name}, wanted to flag something on your account — reply and I'll walk you through it.",
            "cta": cta,
            "suppression_key": suppression_key,
            "rationale": "Fallback: composer call failed after retries.",
        }

    sent_suppression_keys.add(suppression_key)
    conversation_meta[conversation_id] = {
        "merchant_id": merchant_id, "customer_id": customer_id, "trigger_id": trigger_id,
    }
    return action


@app.post("/v1/tick")
async def tick(body: TickBody):
    # Bounded concurrency instead of sequential 1s-sleep-per-trigger — keeps us inside
    # the 30s tick budget even with several triggers, while still respecting rate limits.
    sem = asyncio.Semaphore(3)

    async def bounded(trigger_id):
        async with sem:
            try:
                # Hard per-trigger ceiling — backstop in case retries inside _compose_one
                # somehow still run long. Guarantees one slow trigger can't consume the
                # entire /v1/tick response budget.
                return await asyncio.wait_for(_compose_one(trigger_id, body.now), timeout=20)
            except asyncio.TimeoutError:
                print(f"Hard timeout ceiling hit on {trigger_id} — dropping this tick, will retry next tick.")
                return None

    results = await asyncio.gather(*[bounded(tid) for tid in body.available_triggers])
    actions = [a for a in results if a is not None]
    return {"actions": actions}


REPLY_SYSTEM_PROMPT = """You are Vera, continuing an in-progress WhatsApp conversation with a
merchant (or, if send_as was merchant_on_behalf, with a merchant's customer).

You already sent an opening message; the other side just replied. Decide the next move and
respond with ONLY this JSON:
{{"action": "send" | "wait" | "end", "body": "...", "cta": "open_ended"|"binary"|"multi_choice_slot"|"none", "wait_seconds": <int, only if action=wait>, "rationale": "..."}}

RULES:
- If they explicitly signal agreement/commitment ("yes", "let's do it", "go ahead", "ok what's next") —
  switch to ACTION mode immediately. Do NOT ask another qualifying question. State the concrete next
  step and a measurable scope if you have one from the context.
- If they ask an unrelated/off-topic question, answer briefly and politely, then return to the
  original thread — stay on-mission, don't ignore them and don't get derailed.
- If they're hostile or say stop/spam/unsubscribe, use action=end and do not send another pitch.
  A brief one-line apology + opt-out acknowledgment is acceptable as your final body.
- NEVER repeat, word-for-word, any message shown in PREVIOUS BOT MESSAGES below.
- Match the merchant's/customer's language preference (Hindi-English code-mix is fine and often
  preferred). Do not invent any fact not present in the contexts below.
- Keep it to a single message, single primary CTA."""


@app.post("/v1/reply")
async def reply(body: ReplyBody):
    history = conversations.setdefault(body.conversation_id, [])
    history.append({"from": body.from_role, "msg": body.message})
    merchant_msg = body.message.lower().strip()

    # --- fast deterministic pre-filters (cheap, and required for Phase 4 replay behavior) ---
    incoming = [h["msg"] for h in history if h["from"] == body.from_role]
    if len(incoming) >= 3 and incoming[-1] == incoming[-2] == incoming[-3]:
        return {"action": "end", "rationale": "Same message 3x in a row — auto-reply pattern detected, no real engagement signal."}
    if len(incoming) == 2 and incoming[-1] == incoming[-2]:
        return {"action": "wait", "wait_seconds": 86400,
                "rationale": "Same message twice in a row — likely auto-reply; back off 24h before treating it as a third strike."}

    hostile_keywords = ["stop messaging", "spam", "unsubscribe", "useless", "annoying", "stop bothering"]
    if any(w in merchant_msg for w in hostile_keywords):
        history.append({"from": "bot", "msg": "__ended_hostile__"})
        return {"action": "end", "rationale": "Explicit frustration/opt-out signal — closing without further engagement."}

    # --- grounded LLM reply for everything else ---
    meta = conversation_meta.get(body.conversation_id, {})
    merchant_id = body.merchant_id or meta.get("merchant_id")
    customer_id = body.customer_id or meta.get("customer_id")
    trigger_id = meta.get("trigger_id")

    merchant_ctx = contexts.get(("merchant", merchant_id)) if merchant_id else None
    category_slug = merchant_ctx["payload"].get("category_slug") if merchant_ctx else None
    category_ctx = contexts.get(("category", category_slug)) if category_slug else None
    trigger_ctx = contexts.get(("trigger", trigger_id)) if trigger_id else None
    customer_ctx = contexts.get(("customer", customer_id)) if customer_id else None

    prior_bot_messages = [h["msg"] for h in history if h["from"] == "bot"]

    user_prompt = f"""=== CONTEXTS ===
CATEGORY: {json.dumps(category_ctx['payload']) if category_ctx else 'unknown'}
MERCHANT: {json.dumps(merchant_ctx['payload']) if merchant_ctx else 'unknown'}
TRIGGER (that started this thread): {json.dumps(trigger_ctx['payload']) if trigger_ctx else 'unknown'}
CUSTOMER: {json.dumps(customer_ctx['payload']) if customer_ctx else 'None — merchant-facing thread'}

=== PREVIOUS BOT MESSAGES IN THIS CONVERSATION ===
{json.dumps(prior_bot_messages)}

=== FULL CONVERSATION SO FAR ===
{json.dumps(history)}

=== LATEST MESSAGE FROM THE OTHER SIDE (turn {body.turn_number}) ===
"{body.message}"

Decide the next move."""

    try:
        response = await groq_client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[
                {"role": "system", "content": REPLY_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            response_format={"type": "json_object"},
            temperature=0.2,
        )
        out = json.loads(response.choices[0].message.content.strip())
        action = out.get("action", "wait")

        if action == "send":
            body_text = strip_internal_ids(out.get("body", ""))
            if not body_text or body_text in prior_bot_messages:
                # LLM either produced nothing or repeated itself despite instruction —
                # fail safe to wait rather than ship an empty/repeated message.
                return {"action": "wait", "wait_seconds": 1800,
                        "rationale": "Composer produced an empty or repeated reply; backing off rather than repeating."}
            history.append({"from": "bot", "msg": body_text})
            return {"action": "send", "body": body_text, "cta": out.get("cta", "open_ended"),
                    "rationale": out.get("rationale", "")}

        if action == "end":
            return {"action": "end", "rationale": out.get("rationale", "Conversation concluding.")}

        return {"action": "wait", "wait_seconds": out.get("wait_seconds", 1800),
                "rationale": out.get("rationale", "Waiting for a clearer signal.")}

    except Exception as e:
        print(f"Reply error on {body.conversation_id}: {e}")
        return {"action": "wait", "wait_seconds": 1800, "rationale": "Temporary error composing reply; backing off."}
    