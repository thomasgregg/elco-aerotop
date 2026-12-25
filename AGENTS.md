# ELCO Heat Pumps — agent working rules

Custom Home Assistant integration for ELCO/Ariston Remocon.net gateways
(Galevo and BSB controller families). The project is open source.

## Working rules

- **NEVER put user data into versioned files.** The repository is public:
  no credentials, passwords, tokens, cookies, gateway IDs, serial numbers,
  e-mail addresses, real names, addresses or real zone names in source
  code, docs, tests or comments. Anonymize to placeholders such as
  `<gateway-id>` when documenting observed behavior.
  `captures/` and `tools/` are gitignored — they may hold local evidence,
  but nothing versioned may quote identifying values from them.
- **Check `captures/` before making real API calls.** The folder contains
  previously recorded API responses (HAR exports, JSON payloads) that are
  often sufficient for analysis. Only hit the live gateway when the
  required data is not already captured, and never perform writes without
  explicit user authorization.
- **NEVER run `git commit` or other git write operations unless the user
  explicitly asks.** Leave changes in the working tree.
- **Do not modify files via shell commands** (heredocs, sed, awk, patch,
  redirects) — use the editor/file-edit tools so changes land in the IDE.

## Shared gateway polling

- Follow [Refresh timing](docs/discovery.md#refresh-timing) for both controller
  families. Every entity uses `ElcoAerotopEntity` and reads the entry coordinator's
  snapshot. Keep cloud calls out of entity properties, timers and setup callbacks.
- Reuse an existing response or extend its batch before adding a request. Assign
  new batches to the coordinator's elapsed-time plan. Preserve per-gateway locks,
  backoff, manual refresh and targeted command confirmation.
- For changes to polling, update the timing table and the request expectations in
  `integration_tests/test_polling_contract.py` together. Test missing capabilities,
  failure and recovery with synthetic data. See [Adding a reading](docs/discovery.md#adding-a-reading).

## Release notes

- Use a short, descriptive GitHub release title such as `Fix Remocon gateway ID handling`.
  Put the version in the tag. The Marketplace already puts that tag before the release title.
- Start the notes with the changes. Add a heading when it helps readers find a distinct section.
- Write concise, professional notes for both stable releases and prereleases. Explain the
  user-visible impact and any action needed. Keep testing instructions specific to the release.
- Close every release with a horizontal rule and a brief thank-you specific to the release.
  Thank beta testers for their feedback or acknowledge contributions to a stable release.
  Give the star request its own final paragraph and explain who it helps.

  ⭐ **[Star ELCO Heat Pumps on GitHub](https://github.com/thomasgregg/elco-aerotop)** to help other ELCO owners discover the integration.

## Verification

Run from the repo root:

```bash
uv run --locked pytest tests
uv run --locked ruff check .
uv run --locked ruff format --check .
# Python 3.14.2+ with the locked Home Assistant dependencies
uv run --locked pytest integration_tests
uv run --locked ty check
```

Before pushing, run the locked Home Assistant integration suite on the exact revision being
sent. Enable the repository pre-push hook as described in the README. For web or API
updates, run the same check separately and report if verification is only possible in CI.

The dev environment is uv-managed; `homeassistant` and
`pytest-homeassistant` install only on Python >= 3.14.2.
