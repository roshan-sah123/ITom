---
name: platform-architecture
description: Use when designing or changing ITOM modular-monolith boundaries, integration contracts, or cross-module architecture.
---

# Platform Architecture

- Follow `docs/ARCHITECTURE.md` and `docs/PLATFORM_EXECUTION_LEDGER.md`; keep React, FastAPI routes, services, repositories, and persistence responsibilities separate.
- Preserve existing API contracts, approved UI, source evidence, and unavailable states. Prefer existing abstractions to new infrastructure.
- Source adapters own extraction and normalization; sync orchestration owns snapshot validation, locking, atomic persistence, retirement, and per-source audits.
- Use isolated tests and the 8081 environment before proposing release. Never treat a green process health probe as evidence of fresh source data.
- For cross-module changes, identify ownership, compatibility, failure modes, and a rollback path before adding infrastructure. Keep SSO isolated and disabled unless explicitly authorized.
- When defining reliability objectives, choose a small set of measurable indicators, such as successful requests and source freshness, with an agreed window and target. Do not invent an SLA from current status. See [Google SRE guidance](https://sre.google/sre-book/service-level-objectives/).
- Treat AI-generated code and recommendations as untrusted until reviewed and tested. Never send credentials or live customer inventory to an external AI service without explicit authorization and approved data handling.