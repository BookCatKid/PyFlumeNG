# Changelog

## 1.0.0 (unreleased)

- Refresh Personal API tokens before expiration and notify callers when a new token pair must be persisted. Concurrent requests share token refreshes.
- Preserve request-local HTTP responses, classify authentication and rate-limit failures, and retry unauthorized requests when their bodies can be replayed safely.
- Reject cross-origin pagination links so API-provided next-page URLs cannot redirect bearer credentials to another server.
- Support typed usage history, historical samples, custom query batching, and configurable usage units.
- Keep the legacy helpers available, without the former implicit polling delays in `FlumeData.update()`.
- Support Python 3.11 through 3.15. Python 3.8 through 3.10 are no longer supported.

The public Python API is the compatibility commitment for the 1.x series. Flume's undocumented customer-portal endpoints remain controlled by Flume and may change independently of this library.
