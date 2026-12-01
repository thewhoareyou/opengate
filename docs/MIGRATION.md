# Migrating your HOA off Gatekey

A realistic cutover plan. Total elapsed time: about two weeks, mostly waiting
for residents to log in.

## Week 1 — stand up and seed

1. **Deploy OpenGate** (see DEPLOYMENT.md) and create admin + guard accounts.
2. **Export your data from Gatekey.** Gatekey lets admins export reports to
   Excel/CSV (their admin manual documents export). You want the resident/unit
   roster. If export is incomplete, their support is required to give you your
   data — it's yours. In the worst case, the unit roster is small enough to
   re-type once.
3. **Shape it into the import format** — a CSV with columns
   `unit, name, email, phone` (username optional):

   ```
   unit,name,email,phone
   101 Oak Ln,Pat Smith,pat@example.com,555-0100
   ```

   One row per resident; multiple rows per unit are fine — the unit is created once.
4. **Admin → Import → upload.** You get a one-time table of usernames and
   temporary passwords. Save it (copy into a spreadsheet) — it's never shown again.
5. **Create pass types** matching what your guards use today.

## Week 1–2 — onboard residents in parallel with Gatekey

6. Send a community email blast (from your existing channels) with login
   instructions. Residents set their own passwords, enter their guests and
   vehicles themselves — **this is the labor-saving trick**: you never type
   their data, and it's more accurate than any export.
7. Keep Gatekey running in parallel. Guards get trained on OpenGate in one
   session — the workflow is search → click → Admit.
8. Print a cheat sheet for the guardhouse: login, the scan page, and the
   override rule ("not on the list → override requires a reason").

## Cutover day

9. Guards open OpenGate instead of Gatekey. Keep the Gatekey tab available
   read-only for a week in case someone was missed.
10. Verify notification delivery with a few test admissions.
11. Export anything else you want from Gatekey for the archive (they delete
    data after cancellation — don't assume otherwise), then **cancel**.

## What transfers and what doesn't

- Resident roster, units, vehicles: yes, via CSV import + resident self-entry.
- Guest lists: have residents re-create them (10 minutes each) — cleaner than
  importing stale data, and it teaches them the system on day one.
- Historical entry logs: export from Gatekey to CSV/Excel for your records.
  OpenGate does not import history — it starts a fresh, complete log from
  cutover day.

## When the board asks "what did this cost?"

One afternoon of setup, one guard training session, ~$80 of Raspberry Pi (or
~$5/mo hosting) — against $2,340+/year, every year.
