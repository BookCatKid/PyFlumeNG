# Changelog

## 1.0.1 (unreleased)

Early public API correction. **This release intentionally changes interfaces from 1.0.0** and is not a backward-compatible patch under Semantic Versioning.

- Use the canonical `PersonalAuth`, `PortalAuth`, and `FlumeClient` APIs. Remove redundant Portal-prefixed aliases and legacy device, leak, notification, and usage-alert helper classes.
- Remove the redundant `FlumeData` usage snapshot; use `FlumeClient.query()` or `get_usage_history()` for water usage.
- Make collection return types consistent (`list_leaks()` returns a list), provide proper mutable mapping models, and expose `FlumeResponseError` at package root.
- Classify malformed OAuth responses consistently and support `on_token_change` for both authentication methods.
- Keep endpoint-oriented methods and typed API models; remove dashboard rollups, portal-form payload builders, derived UI fields, and redundant read/modify/write helpers. Applications control query windows and request payloads.

## 1.0.0

- Refresh Personal API tokens before expiration and notify callers when a new token pair must be persisted. Concurrent requests share token refreshes.
- Preserve request-local HTTP responses, classify authentication and rate-limit failures, and retry unauthorized requests when their bodies can be replayed safely.
- Support typed usage history, historical samples, custom query batching, and configurable usage units.
- Keep the legacy helpers available, without the former implicit polling delays in `FlumeData.update()`.
- Support Python 3.11 through 3.15. Python 3.8 through 3.10 are no longer supported.

The public Python API is the compatibility commitment for the 1.x series. Flume's undocumented customer-portal endpoints remain controlled by Flume and may change independently of this library.
