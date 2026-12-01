# Contributing

Contributions are welcome — please open a pull request.

**License note:** OpenGate is source-available, not open source, under the
Business Source License 1.1 (see LICENSE). Per GitHub's Terms of Service, by
contributing you license your contribution under the same terms. You retain
copyright in your contribution; you do not give up any rights beyond granting
use under the project license.

**Before opening a PR:**

- Run the tests: `python3 -m pytest tests/ -q` — CI runs the same suite.
- Read `AGENTS.md` for project conventions (timezones, CSRF, form coercion,
  no JS build step) — deviations will be asked about in review.
- Prefer small, single-purpose PRs.
