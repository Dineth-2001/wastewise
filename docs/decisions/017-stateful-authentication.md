# ADR-017 — Database-backed authentication sessions and scoped grants

## Status

Accepted for Milestone 3.

## Context

The modular monolith must honor revocation and membership changes on the next protected request. Multiple API clients may refresh concurrently.

## Alternatives considered

Self-contained role claims would remain valid after a role change. A reusable long-lived bearer credential would offer no single-use replay signal.

## Decision

Issue short-lived HS256 access tokens and rotate opaque refresh credentials under PostgreSQL locks. Verify user and session state and resolve scoped grants in the database. Use Argon2id password hashing and a fresh-install administrator CLI.

## Rationale

The approved design reuses PostgreSQL transactions, existing tenant constraints and FastAPI injection. Digest storage limits the value of a leaked refresh table. Explicit store grants support individual branch assignments.

## Consequences and trade-offs

Protected calls require PostgreSQL. User locks serialize credential mutations. Duplicate refreshes revoke the session even when caused by a client retry. Browser transport, rate limiting and operational key rotation require additional work. [Authentication architecture](../architecture/authentication.md)
