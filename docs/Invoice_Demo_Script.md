# ContextIQ — Invoice Citation Demo Script (v2, matched to captured screens)

Rewritten against the 8 real screenshots captured on 2026-08-19
(`~/Desktop/in-screen1.png` … `in-screen8.png`). Screens 3 and 4 are the same
page as screen 6 (`/workspace/instances/10/33`), just scrolled differently —
screen 6 is used below since it captures both blocking Insights and the full
extracted-fields list in one clean shot; 3/4 are kept on disk but not used as
separate beats.

**Login:** `procurement@acme.com` / `password123`. Every Insight is visible to
any logged-in user; only *resolving* one is role-gated (the SLA-breach one is
Legal-only — the page says so directly: "Only Legal can resolve or dispute
this"). This script doesn't resolve anything.

Target length: ~2:30.

---

## Beat 1 — One object, config all the way down (0:00–0:25)

**Screen:** `in-screen1.png` — `localhost:3000/admin/context-objects/2`

**Do:** Point at the Definition (Invoice, identity key `vendor_id`) and
**Attributes for reasoning** — `po_number` carries a real description ("The
purchase order this invoice bills against, if referenced").

**Say:** "This is Invoice's Context Object — what it wraps, its identity key,
and which fields are actually exposed to the reasoning engine. Every one of
these is a config row, same as everything we've looked at before."

---

## Beat 2 — Four relationships, four different checks (0:25–0:55)

**Screen:** `in-screen2.png` — same page, scrolled to **Relationships (4)**

**Do:** Point at all four: → Support_Case, → Vendor_Contract, → Incident
(note the **AI-suggested match, 100%** badge still visible even though it's
confirmed), → Purchase_Order. Read the Purchase_Order prompt: "Flag if the
invoice unit_price or quantity differs from what was ordered on the PO."

**Say:** "Four confirmed relationships, each with its own plain-English check —
one against a Purchase Order, one against a support incident, one against the
contract's payment terms, one against a second, parallel support system. And
notice the Incident relationship still shows 'AI-suggested match, 100%' — that
badge doesn't disappear once a human confirms it. It's a permanent record of
how the connection was proposed, not just that it exists."

---

## Beat 3 — Blocked, two independent ways at once (0:55–1:20)

**Screen:** `in-screen6.png` — `localhost:3000/workspace/instances/10/33`

**Do:** Point at "Blocked — 2 open high-severity Insights" and both cards
stacked together: the PO overcharge and the SLA breach. Scroll to the
extracted fields: `invoice_number = INV-88213`, `vendor_name = Sterling
Components Inc.`, `unit_price = 14.0`, `quantity = 850`, `total = 11900.0`.

**Say:** "This is that real invoice — and it's blocked two separate ways at
once. One finding came from checking it against the Purchase Order. The other
came from checking it against a support incident and the contract's SLA terms.
Two completely different relationships, two independent findings, both
stopping the same payment."

---

## Beat 4 — The Purchase Order finding, verified (1:20–1:45)

**Screen:** `in-screen5.png` — `localhost:3000/workspace/insights/2`

**Do:** Point at the citation table (`unit_price`: invoice `14.0` vs.
`Purchase_Order.rate` `12.75`, with its real description) and **Verified
computation**: `numeric_difference(14.0, 12.75) = 1.25`.

**Say:** "$1,062.50 over 850 units — and both numbers are re-fetched from the
real records before this card is ever saved, not just repeated from the
model's claim."

---

## Beat 5 — The SLA finding, verified across two objects (1:45–2:15)

**Screen:** `in-screen7.png` — `localhost:3000/workspace/insights/8`

**Do:** Point at the five-row citation table — three from Incident
(`priority`, `opened_at`, `resolved_at`), two from Vendor_Contract
(`sla_p1_hours = 168`, `penalty_rate`) — and **Verified computation**:
`elapsed_hours(2026-04-08T11:20:00Z, 2026-04-17T09:00:00Z) = 213.67`.

**Say:** "This one pulls from two objects at once — a real incident's actual
resolve time, and the contract's SLA commitment — and confirms the gap itself:
213.67 hours against a 168-hour promise. This is the check nobody else runs,
because nobody else's invoice tool knows an incident happened."

---

## Beat 6 — Routed automatically, by what was cited (2:15–2:30)

**Screen:** `in-screen8.png` — same page, **Routed to**

**Do:** Point at both rows: **Vendor Escalation Contact** →
`contracts@sterlingcomponents.example.com` (labeled "no directory match — raw
value shown," an external vendor contact) and **Legal** → `legal@acme.com`.

**Say:** "And who gets told is derived from what this specific Insight cited —
this one names the contract, so it goes to Legal, plus the vendor's own
escalation contact, pulled straight out of their data. The PO-overcharge
finding earlier went to a completely different pair of people. Same
mechanism, different audience, every time — because it's reading the
citations, not a fixed rule."

---

## Notes

- Screens 3 and 4 (scrolled views of the same instance page as screen 6) are
  intentionally not used as separate beats — using all three would repeat the
  same content three times in the reel.
- Both Insights (#2 and #8) genuinely trace back to the same invoice instance
  (33) — confirmed live via the API, not assumed.
