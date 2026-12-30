# Authentication API reference

The API uses one PostgreSQL-backed session system. API clients use JSON
refresh and bearer access. Browser clients use cookie refresh and the same
bearer access. Only browser authentication routes consume the browser
cookie as a credential. See the [session lifecycle and permission matrix](authentication.md).

## Legacy clients

Paths in this table are relative to `/api/v1/auth`. Login accepts the strict
`{email, password}` object. Refresh accepts the strict `{refresh_token}` object.
Both return a JSON pair with `access_token`, `refresh_token`, `token_type`
(`bearer`), `expires_in` (integer seconds), and `session_expires_at` (date-time).

| Method and path | Credential and success | Declared errors |
| --- | --- | --- |
| POST `/login` | Password. 200 token pair. | 401, 422, 500, 503 |
| POST `/refresh` | Refresh token in JSON. 200 replacement pair. | 400, 401, 422, 500, 503 |
| POST `/logout` | Live bearer. 204 after current session revocation. | 401, 500, 503 |
| POST `/logout-all` | Live bearer. 204 after revoking the caller's live sessions. | 401, 500, 503 |
| GET `/me` | Live bearer. 200 profile with active organization grants and explicit active store grants. | 401, 500, 503 |

Successes and handled errors carry `Cache-Control: no-store`. The last
three operations include `WWW-Authenticate: Bearer` on 401. Login and refresh
401s use the same sanitized error object without a challenge. When browser
mode is enabled, a valid JSON refresh body combined with the configured
browser refresh cookie receives 400 `ambiguous_credentials`. Body validation
continues to reject malformed legacy input as 422.

## Browser operations

All paths below are POST under `/api/v1/auth/browser`. Bodies must be JSON
objects with no extra fields. Each enabled operation applies the same
browser request guard.

| Path | Body and credential | Result |
| --- | --- | --- |
| `/login` | Legacy login body. Password, with no existing reserved cookie. | 200 browser access and fresh cookie. 401 invalid credentials or inactive account. 409 `browser_session_present` if that cookie already exists. Restore or sign out before switching accounts. |
| `/refresh` | `{}` for initial restoration or `{"expected_session_id":"<uuid>"}`. Refresh cookie. | 200 browser access and replacement cookie. Terminal 401 clears the cookie. A live unused credential for a different expected session returns 409 `browser_session_changed`. Reuse in a live family revokes the family even if the expected ID differs. |
| `/logout` | Required `expected_session_id` UUID. Explicit null supports deliberate current-cookie recovery when no ID is known. The cookie supplies authority. | 204 and cookie clearing after targeted revocation or an absent, unknown or terminal credential. A recognized cookie bound to a different expected session returns 409 without revoking or clearing it. An unexpired consumed cookie can close its own family. An expired access token does not prevent this operation. |
| `/logout-all` | Required `expected_session_id` UUID, live bearer and live unused cookie all bound to the same session. | 204 and clearing after revocation of the caller's live sessions. 401 with Bearer challenge for unusable required credentials. 409 for session mismatch. Every error retains the cookie. |

Browser access contains `access_token` (string), `token_type` (literal
`bearer`), `expires_in` (integer seconds), `session_expires_at` (date-time),
and `session_id` (UUID). The UUID is a correlation value. The refresh credential
is sent only in the cookie. All browser responses use `Cache-Control: no-store`.

### Browser validation and errors

The guard checks mode first and returns 404 when disabled. Next it checks the
trusted ASGI scheme, exact configured Origin, `X-WasteWise-Browser: 1`, and
`Sec-Fetch-Site` when present. It checks raw credential and media headers for
ambiguity, validates the JSON media type, and counts streamed bytes. JSON
validation and endpoint authentication follow. Invalid requests rejected by
this guard do not mutate session state or cookies.

- **403 `browser_request_rejected`** covers missing, null, duplicate or unexpected Origin, wrong or duplicate browser marker, wrong request scheme, and Fetch Metadata other than exactly `same-origin` when present.
- **400 `ambiguous_credentials`** covers repeated reserved cookies, repeated or combined Authorization, Authorization on a cookie-only or password route, and repeated or combined Content-Type.
- **415 `unsupported_media_type`** covers missing or unsupported Content-Type. Send `application/json`, optionally with a UTF-8 charset. Simple form media types are rejected.
- **413 `request_too_large`** covers more than 8 KiB streamed, independent of Content-Length.
- **422 `invalid_request`** covers malformed or invalid JSON, including unexpected refresh credentials in JSON.
- **500 `internal_error` and 503 `unavailable`** carry sanitized infrastructure failures. No cookie mutation or automatic credential retry follows an uncertain commit.

Handled errors use `{"detail":{"code":"invalid_request","message":"Invalid request"}}`
with the applicable code and message. Browser login and refresh 401s do not
challenge for a bearer. Origin checking uses an exact canonical configured
origin. There is no Referer fallback or credentialed cross-origin access.
SameSite is an additional control. Non-browser clients can forge browser
headers and still need valid credentials.

### Cookies and deployment

| Mode | Cookie name and attributes |
| --- | --- |
| HTTPS | `__Host-ww_refresh` with `Secure`, `HttpOnly`, `SameSite=Strict`, `Path=/`, and no Domain |
| Explicit development loopback | `ww_refresh_dev` with `HttpOnly`, `SameSite=Strict`, `Path=/`, and no Secure or Domain |

On issuance or rotation, Expires reflects the original absolute session
deadline at HTTP date precision and Max-Age rounds the remaining seconds
down at response construction. PostgreSQL enforces the exact deadline.
Cookie clearing uses the same name and attributes, Max-Age zero and an
expired Expires. Browser refresh clears on terminal credential rejection.
Successful browser logout clears after commit or the documented idempotent
terminal result. Conflicts, request rejections and infrastructure errors
retain the cookie.

The production host must be reserved for trusted services. The host prefix
requires a root path and cookies can accompany same-host navigations. Keep
`Cookie`, `Set-Cookie`, authorization, and auth bodies out of proxy and
application telemetry. Browser requests use same-origin relative URLs.
See the [development environment](development-environment.md#browser-authentication-development)
and the [frontend handover](authentication.md#browser-frontend-handover).
