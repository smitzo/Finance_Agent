# FreightFlow AI Documentation

This directory explains the product from business behavior down to runtime implementation. The documents are intentionally separated so each one can stay focused and evolve with the code.

## Reading paths

### Setup and operation

1. [Development](development.md)
2. [Configuration](configuration.md)
3. [API](api.md)
4. [Deployment](deployment.md)
5. [Operations](operations.md)

### Product

1. [Project overview](project-overview.md)
2. [Functional and technical flows](flows.md)
3. [Scoring policy](scoring-policy.md)
4. [Landing-page interactive demo](frontend-only-demo.md)
5. [Demo scenario catalogue](demo-scenarios.md)
6. [Frequently asked questions](faq.md)

### Architecture and engineering

1. [High-level design](high-level-design.md)
2. [Low-level design](low-level-design.md)
3. [Important code paths](code-guide.md)
4. [Architecture decisions and alternatives](architecture-decisions.md)
5. [Edge cases and failure handling](edge-cases.md)
6. [Improvement and scaling roadmap](improvements.md)

## Documentation contract

- The code and migrations are the executable source of truth.
- The root [README](../readme.md) introduces the product and the quick start; details belong here.
- These documents describe the current implementation unless a section is explicitly labelled as a future improvement.
- Mermaid diagrams are stored inline so they render on GitHub and remain reviewable as text.
- Demo records are synthetic and use `DEMO-` or `CAR-DEMO` identifiers.
- Simulated browser exchanges are labelled and must not be described as live backend calls.

When behavior changes, update the closest focused document rather than growing one general-purpose file.
