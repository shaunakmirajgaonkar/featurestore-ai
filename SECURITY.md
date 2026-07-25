# Security policy

## Supported versions

This project is under active development on `main`. Security fixes are
applied to the latest commit only; there are no separately maintained release
branches at this time.

## Reporting a vulnerability

If you find a security issue (for example: a way to bypass schema
validation, inject unsanitized data through the ingestion endpoints, or an
issue in point-in-time retrieval that could leak future data into a training
set), please report it privately rather than opening a public issue:

- Open a private security advisory on GitHub
  (Repo → Security → "Report a vulnerability"), or
- Contact the maintainer directly via the email listed on the GitHub profile.

Please include:
- A description of the issue and its impact
- Steps to reproduce
- Any relevant schema, ingested records, or request/response examples

We'll acknowledge reports as soon as possible and aim to follow up with a fix
or mitigation plan.

## Scope notes

This platform is designed to run entirely on your own machine or local
network, storing feature data locally in SQLite. It is not designed to be
exposed directly to the public internet without additional hardening
(authentication on the ingestion/serving endpoints, TLS termination, a
reverse proxy, and stricter input validation). The ingestion and serving
endpoints currently accept unauthenticated requests by design, for local use
— add an auth layer before deploying beyond localhost or a trusted internal
network.
