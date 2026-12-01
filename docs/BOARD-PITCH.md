# Replacing Gatekey with OpenGate — Board Briefing

*Prepared for the Ternbridge board. Every claim in this document is verifiable
in the running system at https://app.ternbridge.app or in the public source
repository.*

## The bottom line

| | Gatekey | OpenGate |
|---|---|---|
| Annual cost | **$2,340** ($195/mo) | **~$110/yr** (see breakdown) |
| Who owns the resident data | Gatekey, Inc. | **Ternbridge** |
| Who controls the system | Vendor | **Ternbridge** |
| Price increases | Vendor's discretion | None — we own it |

**Projected savings: ~$2,200+ per year, every year** — roughly $11,000 over five
years, money that currently leaves the community permanently.

### What the ~$110/yr actually is

| Item | Cost | Notes |
|---|---|---|
| Cloud server (AWS Lightsail) | ~$60/yr | Runs the entire system; this is the only hard cost |
| ternbridge.app domain | ~$12/yr | Already owned |
| Email delivery (Resend) | $0 | Free tier covers our volume (3,000/mo); worst case $20/mo if we outgrow it — total cost would still be under $370/yr |
| Push notifications | $0 | Uses Apple/Google's own push infrastructure directly |
| Software license | $0 | OpenGate is free for communities to self-host, permanently (Business Source License with an explicit HOA use grant) |

There is no per-unit pricing, no per-scan fee, no charge for pass printing.

## Feature parity

Everything a resident or guard does in Gatekey today has a direct equivalent,
verified against the live Gatekey system screen by screen:

### Resident features

| Gatekey feature | OpenGate |
|---|---|
| Temporary / Permanent / Denied visitor lists | Yes — same names, same structure |
| Recurring visitors (days of week + time windows) | Yes — incl. overnight windows |
| One-time passes (deliveries, vendors) | Yes — automatically consumed on admission |
| Events with guest lists | Yes — paste a whole list at once |
| E-passes emailed to visitors | Yes — QR code + plaintext code |
| Visitor editing | Yes |
| Previous Visitors / Access History | Yes |
| Arrival notifications | Yes — push notifications direct to phone, plus email (see note below) |
| Multiple household contacts | Yes — incl. per-visitor notification routing |
| Additional residents with permissions | Yes — six per-feature permissions |
| My Vehicles, My Information (pets/health/guard notes) | Yes |
| Community Directory with opt-out | Yes |
| Call-in PIN | Yes |
| Resident photo for guard verification | Yes |
| Community feature lockdowns | Yes — admin-controlled, same as Gatekey |
| Phone app | Yes — installable web app, home-screen icon, full-screen, push notifications. No app store needed. |

### Guard features

| Gatekey feature | OpenGate |
|---|---|
| Instant visitor search | Yes — single typeahead across guests, residents, plates, units |
| One-tap admission for pre-authorized visitors | Yes |
| Add visitor to resident list at the gate | Yes — fully logged, household notified |
| Pass scanning | Yes — any $25 USB scanner or typed code; Gatekey charges +$20/mo for this |
| Denied-visitor warnings | Yes — red flag, notification either way |
| Verification details at check-in | Yes — secret word, PIN, pets, health, notes, photo |
| Printed passes | Yes — QR + code |
| Daily log / complete audit trail | Yes — every decision logged with guard identity |

### Office/admin features

Units and roster management, user accounts, pass types, community blasts,
30-day reports, full CSV export, CSV import (migration takes minutes),
community feature lockdowns, automated daily backups.

## The honest gaps — and why they don't block us

1. **Text-message (SMS) notifications.** Gatekey can send texts; OpenGate
   sends push notifications (instant, free) and email. For nearly all
   residents push is *better* than SMS. If the board considers SMS essential,
   it can be added via Twilio for roughly $5–15/mo — total cost would still
   be under 20% of Gatekey's fee.
2. **License-plate imaging / RFID hardware integration.** If Ternbridge uses
   camera-based plate readers or transponder gates tied into Gatekey
   hardware, that hardware integration does not carry over. **Action item:
   confirm how our gates physically operate before migration.** The
   guard-staffed workflow is unaffected either way.
3. **Native App Store listing.** OpenGate installs to the home screen
   directly — same result, no store. The practical difference to a resident
   is nil.

## Migration plan (already proven)

1. Export resident roster → import via CSV (minutes, tested)
2. Residents receive one-time passwords, choose their own at first sign-in
3. Optional: run both systems in parallel for 2 weeks while confidence builds
4. Cancel Gatekey. Annual savings begin immediately.

## The questions a board should ask — answered

**Who maintains it?** The system is simple by design (one small application,
one database file). Automated testing runs on every change (113 automated
tests). Updates deploy automatically. This document's author can additionally
contract support if the board wants a formal arrangement.

**What if it goes down?** The gate never depends on the software being up —
guards can always operate manually, exactly as they do today when Gatekey has
an outage. Automated daily backups go to a separate private location; the
entire system can be restored to a new server in under an hour. Compare:
Gatekey is itself a hosted service with its own outages, except we currently
*pay* for that dependency.

**What about our data?** Today, every resident's name, phone, visitor
patterns, health notes, and photos sit in a vendor's database under a vendor's
terms. With OpenGate the data lives on infrastructure the HOA controls, backed
up to storage the HOA owns. We stop being the product.

**Is this legal/legitimate?** Yes. OpenGate is independently written
openly-licensed software (Business Source License 1.1 with an explicit free
use grant for communities). It replicates no Gatekey code, branding, or
copyrighted material. Self-hosting our own community's data is unambiguously
our right.

**What if the community grows or needs changes?** The software is ours to
modify — no feature requests vanishing into a vendor backlog. Changes are
cheap because the codebase is small and fully tested.

## Suggested board motion

> The board approves migration of Ternbridge visitor management from Gatekey
> to OpenGate, self-hosted at app.ternbridge.app, with a parallel-run period
> of two weeks, projected to save approximately $2,200 per year in perpetuity.
