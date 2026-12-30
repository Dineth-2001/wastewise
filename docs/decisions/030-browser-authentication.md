# ADR-030 — Browser refresh cookies with bearer access

## Status

Accepted for the BQ-03.1 backend. React coordination and browser end-to-end
verification are pending.

## Decision

Add same-origin browser session endpoints alongside the existing JSON token
interface. Use a Secure host-only HttpOnly refresh cookie in HTTPS mode and
hold access JWTs in browser memory. Existing business routes and the profile
endpoint authenticate with bearer access. Reuse the sessions, lifetime,
session ownership, locks, digests, rotation and replay revocation from
[ADR-017](017-stateful-authentication.md).

Require an exact browser Origin, a custom request header, JSON and bounded
requests on browser mutations. Use `SameSite=Strict` and reject non-same-origin
Fetch Metadata when supplied. Disable browser mode by default. The explicit
loopback development mode uses its own cookie name.

## Alternatives and consequences

The existing JSON interface serves non-browser clients. Persisting a JSON
refresh credential in browser storage would expose it to JavaScript. Using
cookies for access as well would extend CSRF-sensitive authentication to
business routes. Separate browser routes keep transport and response shapes
explicit while sharing one authentication system.

Tabs must coordinate cookie changes because the server revokes a live family
when it detects refresh reuse. A lost response can require explicit recovery.
Backend tests validate cookies, transactions and route behavior. Real browsers
must verify coordination and cookie behavior before the React handoff is
complete. Public proxy and abuse controls remain BQ-03.2.
[Transport contract](../architecture/authentication-api.md)
