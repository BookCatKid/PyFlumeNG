# Changelog

## 1.0.1 (unreleased)

For users moving from PyFlume, see [Migrating from PyFlume](docs/migrating-from-pyflume.md).

- Use the canonical `PersonalAuth`, `PortalAuth`, and `FlumeClient` APIs. Remove redundant Portal-prefixed aliases and legacy device, leak, notification, and usage-alert helper classes.
- Remove the redundant `FlumeData` usage snapshot; use `FlumeClient.query()` or `get_usage_history()` for water usage.
- Make collection return types consistent (`list_leaks()` returns a list), provide proper mutable mapping models, and expose `FlumeResponseError` at package root.
- Add typed `get_usage_summary()` for the seven common water-usage totals and preserve PyFlume's unread, ascending notification and usage-alert defaults.
- Classify malformed OAuth responses consistently and support `on_token_change` for both authentication methods.
- Consolidate duplicate payload-builder and resource method names, while retaining the implemented endpoint coverage.

## 1.0.0

**Unsupported: do not use 1.0.0.** Version 1.0.1 replaces its public API, including `FlumeData` and the legacy resource helpers.

- Refresh Personal API tokens before expiration and notify callers when a new token pair must be persisted. Concurrent requests share token refreshes.
- Preserve request-local HTTP responses, classify authentication and rate-limit failures, and retry unauthorized requests when their bodies can be replayed safely.
- Support typed usage history, historical samples, custom query batching, and configurable usage units.
- Keep the legacy helpers available, without the former implicit polling delays in `FlumeData.update()`.
- Support Python 3.11 through 3.15. Python 3.8 through 3.10 are no longer supported.

The public Python API is the compatibility commitment beginning with 1.0.1. Flume's undocumented customer-portal endpoints remain controlled by Flume and may change independently of this library.
