# interfaces/web_app/

Enterprise web application (software item SI-4). **Not implemented yet. Planned for Phase 3.**

Stack (ADR-0013): React + TypeScript (strict) + Vite + Tailwind CSS, with an API client generated from the FastAPI OpenAPI schema and an in-house canvas B-scan viewer.

The web app never runs models. It calls the governed API (ADR-0003).
