# Authentication and tenant authorization

## API contract

These routes use the prefix `/api/v1/auth`. The JSON token pair is intended for local development, Swagger and API clients. Send credentials only in the specified body or Authorization header. Clients should serialize refresh requests within a session.

| Route | Input | Success |
| --- | --- | --- |
| POST /login | JSON email and password | 200 token pair |
| POST /refresh | JSON refresh_token | 200 replacement pair |
| POST /logout | Bearer access token | 204, current session revoked |
| POST /logout-all | Bearer access token | 204, all live sessions for the authenticated user revoked |
| GET /me | Bearer access token | 200 profile |

A pair contains `access_token`, `refresh_token`, `token_type=bearer`, `expires_in` (seconds) and the absolute `session_expires_at`. Issuance responses use `Cache-Control: no-store`. The profile contains user id, normalized email, full name, organizations (organization_id, name, role) and explicit stores (organization_id, store_id, name, role). Only active scopes appear. Administrators inherit branch access through their organization role. A frontend can display these grants. Each protected request independently verifies access.

Malformed request bodies receive 422. Invalid credentials and expired or revoked sessions receive a generic 401. An inaccessible or inactive scope receives 404. A known scope with insufficient permission receives 403. Database errors return a generic 503. Error bodies use `detail.code` and `detail.message`.

## Credentials and session lifecycle

Login trims and lowercases email. Password verification preserves spaces and Unicode. Bootstrap accepts 15–128 characters, up to 512 UTF-8 bytes, and screens repeated characters and a small local list of common choices. Login permits shorter existing passwords. pwdlib uses Argon2id with a library-generated salt, 64 MiB memory, three iterations and one lane. Login does a dummy verification for unknown users. It rechecks the active account and stored hash under lock before committing an optional rehash and a new independent session.

Access tokens use PyJWT HS256 and a separate, random signing key of at least 32 bytes. The only accepted headers are alg=HS256 and typ=at+jwt. Required claims are canonical UUID strings sub and sid, configured issuer and single audience, and integer iat and exp. The validator checks signature, time, maximum lifetime and claim types. Each protected request joins the identified user and session and verifies ownership, active user, revocation and absolute expiry. Role assignments are read from PostgreSQL.

Refresh secrets contain 32 random bytes encoded as unpadded base64url. Only the SHA-256 digest of that canonical text is stored. All refresh generations share the original absolute deadline, which defaults to seven days (`SESSION_TTL_SECONDS=604800`). `ACCESS_TTL_SECONDS` defaults to 900 seconds (15 minutes), accepts 1–900 seconds, and must be no greater than the configured session lifetime. The session deadline can shorten an issued access token's lifetime. An interval too short for an integer-second expiration is rejected.

Existing deployments with `ACCESS_TTL_SECONDS` above 900 must lower it before restarting the API. The JWT validator rejects previously issued access tokens whose encoded lifetime exceeds the new configured limit. A client with a valid refresh token can obtain a new pair within its existing session deadline.

```mermaid
sequenceDiagram
    participant C as API client
    participant S as Auth service
    participant DB as PostgreSQL
    C->>S: Refresh with opaque token
    S->>DB: Locate digest and lock user, session, token
    S->>S: Re-read state and check current wall time
    alt Outstanding token in live session
        S->>DB: Consume token, link successor, insert digest, commit
        S-->>C: 200 token pair
    else Previously consumed token in live session
        S->>DB: Revoke session and outstanding token, commit
        S-->>C: 401
    else Invalid or expired
        S-->>C: 401
    end
```

The user row serializes login, refresh and logout operations for one account. Services acquire session locks before token locks. Locked reads refresh the SQLAlchemy identity map. A failed write rolls back on session closure. Credentials leave the service only after commit. Logout-all includes logins committed before it obtained the user lock. A login serialized after it starts a new session. Concurrent duplicate refreshes allow one rotation, then revoke the session, including the winning credentials. A lost refresh response can therefore require a fresh login.

Keep consumed digests for the entire session lifetime so a replay can be associated with its session. Expired and revoked rows remain available for investigation. No purge job runs in this milestone. Future retention maintenance must remove a whole expired session family in a transaction, deleting token rows before the parent. Future password reset and deactivation must lock the user and revoke live sessions in the same transaction. Reactivation must leave revocations intact. [Authentication schema](database-schema.md#authentication-tables)

## Exact permission grants

The following names carry the indicated prefix. Unlisted permissions are denied for every role. Organization roles apply inside one active organization. Store checks require an active store belonging to that organization and an active organization membership. Only an organization administrator inherits grants across stores.

| Organization role | Permissions under `org.` |
| --- | --- |
| organization_admin | read, manage, members.manage, catalog.read, catalog.write, suppliers.read, suppliers.write, analytics.read |
| member | read, catalog.read |
| analyst | read, catalog.read, analytics.read |

| Store role | Permissions under `store.` |
| --- | --- |
| store_manager or owning organization_admin | read, manage, catalog.read, catalog.write, inventory.read, inventory.receive, inventory.adjust, sales.read, sales.record, waste.read, waste.record, procurement.read, procurement.write, analytics.read, forecasts.read, recommendations.read, recommendations.approve |
| inventory_staff | read, catalog.read, inventory.read, inventory.receive, sales.read, sales.record, waste.read, waste.record, procurement.read |
| analyst | read, catalog.read, inventory.read, sales.read, waste.read, analytics.read, forecasts.read, recommendations.read |

The member role deliberately grants organization catalog lookup for store workflows. This read permission applies to shared organization catalog data. Store catalog access and catalog writes require their own grants. Organization analytics covers aggregates. An organization analyst needs a store membership to inspect a branch. Future routes must attach the corresponding dependency and scope their resource queries to the authorized organization and store. The permission vocabulary anticipates business modules.

## Bootstrap and deployment boundary

Run the operator CLI on a fresh installation. It locks both organizations and users, refuses if either contains data, and creates the organization, user and administrator membership in a single transaction. Password entry and confirmation require an interactive terminal. Public organization creation and additional organization onboarding are deferred beyond Milestone 4.1. [Operator instructions](../../README.md#authentication-setup)

Stolen bearer credentials can be used until expiration or revocation. A leaked signing key requires replacement on all API processes and an incident review of active sessions. Database-backed checks add a query cost and a database availability dependency. The local bootstrap blocklist and dummy verification do not prevent credential stuffing or resource exhaustion.

Before public deployment implement rate limits and request-size limits, test Argon2 memory and throughput under load, screen compromised passwords comprehensively, implement audited account recovery/reset, define retention and purge operations, and exercise secret rotation and incident revocation. Require HTTPS, least-privilege database roles, sanitized audit events and protected backups. Disable request/header/body and SQL bind capture across proxies, tracing and database diagnostics. Keep debug mode off.

For a browser client, keep access tokens in memory. Design refresh transport using an HttpOnly, Secure, narrowly scoped cookie with an appropriate SameSite policy, explicit trusted origins, CSRF tokens and origin checks on state-changing cookie-authenticated requests. Keep refresh credentials out of browser localStorage. Browser transport and public onboarding require separate implementation and review.
