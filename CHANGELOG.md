# Changelog

## 1.0.7 (2026-12-25)

- Sync and async list methods now treat `limit` as a total result cap. Omit it to fetch all matches. Use `iter_pages()` to control page size while traversing the full collection.

## 1.0.6 (2026-12-25)

- Honor Retry-After across concurrent requests sharing an async authentication client. Queued requests now report the remaining delay without repeating the rate-limited grant.

## 1.0.5 (2026-12-25)

- Add `AsyncFlumeClient`, `AsyncPersonalAuth` and `AsyncPortalAuth` with native aiohttp requests and async pagination.
- Add opt-in JSON token storage to `PersonalAuth` with `flume_token_file`, including support for existing PyFlume 0.6.5 caches.

## 1.0.4 (2026-12-22)

- Send a versioned `PyFlumeNG` User-Agent on authentication and API requests while preserving caller-provided identification.

## 1.0.3 (2026-12-21)

- Reject replacement Personal API tokens for a different account before saving or retrying a request.
- Expose Retry-After delays in seconds for rate-limited requests.
- Allow Personal API callers to opt into one password login after an explicit invalid refresh grant. Treat an empty refresh token as missing.
- Raise FlumeResponseError for missing or invalid device timezones in usage summaries.
- Sign in again when a saved Personal API token has malformed access or refresh fields.

## 1.0.2 (2026-12-20)

- Let Portal API callers opt in to one fresh login after an explicitly rejected refresh grant.
- Report a second HTTP 401 as both an authentication error and an HTTP error.
- Tighten typing for request options, paginated responses, token claims, and resource fields.
- Support string and structured subscription targets, device IDs in alert queries, and both response status naming conventions.
- Expose notification averages in the requested units. Only report gallons per minute for minute buckets with known units.
- Report authentication throttling through `FlumeRateLimitError` and track quota headers during login and refresh.

## 1.0.1 (2026-12-17)

**1.0.1 is the first supported PyFlumeNG 1.x release.** It replaces 1.0.0 as the starting point for public API compatibility. Most upgrades involve renaming calls, but some imports, defaults, and return types changed.

See [Migrating from PyFlume](docs/migrating-from-pyflume.md).

- Use the canonical `PersonalAuth`, `PortalAuth`, and `FlumeClient` APIs. Remove redundant Portal-prefixed aliases and legacy device, leak, notification, and usage-alert helper classes.
- Replace `FlumeData` with `get_usage_summary()` for common totals, `get_usage_history()` for samples, or `query()` for custom requests.
- Make collection return types consistent (`list_leaks()` returns a list), provide proper mutable mapping models, and expose `FlumeResponseError` at package root.
- Add typed `get_usage_summary()` for the seven common water-usage totals and preserve PyFlume's unread, ascending notification default.
- Classify malformed OAuth responses consistently and support `on_token_change` for both authentication methods.
- Consolidate duplicate payload-builder and resource method names, while retaining the implemented endpoint coverage.

## 1.0.0

**Unsupported: do not use 1.0.0.** Version 1.0.1 replaces its public API, including `FlumeData` and the legacy resource helpers.

- Refresh Personal API tokens before expiration and notify callers when a new token pair must be persisted. Concurrent requests share token refreshes.
- Preserve request-local HTTP responses, classify authentication and rate-limit failures, and retry unauthorized requests when their bodies can be replayed safely.
- Support typed usage history, historical samples, custom query batching, and configurable usage units.
- Keep the legacy helpers available, without the former implicit polling delays in `FlumeData.update()`.
- Support Python 3.11 through 3.15. Python 3.8 through 3.10 are no longer supported.

Flume controls the undocumented customer-portal endpoints and may change them independently of this library.
