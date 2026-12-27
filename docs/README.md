# JARVIS Engineering Documentation

Version 0.1 | Proposed review baseline, 27 December 2026

The documentation suite is authored for implementation review. Markdown is authoritative; editable DOCX exports in [docx](docx/README.md) mirror the revision of their corresponding source. All runtime features and live experiments remain unimplemented/unverified. Product requirements agreed in the conversation are distinguished from proposals, pending decisions and evidence.

| Document | Owner review path |
|---|---|
| [Comparative research and feasibility](research/README.md) | Evidence, comparator lessons, experiment E01–E10 |
| [Product requirements](requirements/PRD.md) | Scope, FR-01–20, NFR-01–10, D01–D08 |
| [High-level architecture](architecture/overview.md) | Boundaries, routing, deployment, components |
| [Runtime and development workflow](architecture/workflow.md) | State lifecycle, approval, safe failover |
| [Low-level software design](technical-design/README.md) | Typed contracts, package structure, config |
| [Engine and quota integration](technical-design/engines-quota.md) | OpenCode/AGY and independent auxiliary gateway |
| [Memory and persistence](technical-design/memory-data.md) | Schema, search, backup and recovery |
| [Voice and UX](technical-design/voice-ux.md) | Local audio, text fallback and benchmarks |
| [Security and threat model](security/README.md) | Deny-by-default, isolation and effects |
| [Test and evaluation plan](testing/README.md) | Traceable T01–T23, evidence gates |
| [Roadmap and backlog](roadmap/README.md) | G0–G6, first implementation PR |
| [ADRs and developer handover](decisions/README.md) | Accepted requirements and proposed decisions |

Start with research, PRD and HLD, then workflow and detailed design. Resolve G0 owner decisions and run G1 feasibility before enabling provider adapters. A completed documentation package is not an approved build or a product release. No secrets or personal records should be published in this public repo.
