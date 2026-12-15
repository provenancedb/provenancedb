# ProvenanceDB

**Trust Every Fact. Trace Every Source.**

ProvenanceDB is a provenance-first knowledge database designed for humans and AI systems.

Unlike traditional databases that focus primarily on storing data, ProvenanceDB treats provenance, evidence, attribution, trust, confidence, and lineage as first-class concepts.

## Vision

Modern systems can answer:

- What data do we have?

ProvenanceDB aims to answer:

- Where did this data come from?
- Why should it be trusted?
- What evidence supports it?
- How has it changed over time?
- Can an AI system explain its reasoning?

## Core Principles

- Provenance First
- Trust as Data
- Explainability by Default
- Human and Agent Collaboration
- Open Standards

## Status

Phase 2 — Core Engine (`v0.1.0` local storage, PSL parser/validator, trust evaluator, and CLI).

See:

- ROADMAP.md
- ARCHITECTURE.md

## Quickstart (Phase 2 Core Engine)

Install in editable mode (Python 3.11+, zero third-party runtime dependencies):

```bash
pip install -e .
```

Validate the example schema, initialize a local `.provenancedb/` store, import sample records, and inspect trust scoring:

```bash
provenancedb schema validate specs/v0.1/examples/resources.psl
provenancedb init
provenancedb schema apply specs/v0.1/examples/resources.psl
provenancedb import specs/v0.1/examples/records.json
provenancedb record get Resource res_001
provenancedb record explain Resource res_001
provenancedb record verify Resource res_001 --reviewer brandon
provenancedb snapshot create
```

Run tests:

```bash
python -m unittest discover -s tests -v
```
