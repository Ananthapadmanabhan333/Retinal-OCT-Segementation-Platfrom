# interfaces/slicer_extension/

3D Slicer extension (software item SI-5). **Not implemented yet. Planned for Phase 4.**

Design constraints (ADR-0003):

- Thin client: a scripted loadable module that talks to the RLS API over HTTPS.
- **No PyTorch, MONAI, or model weights inside Slicer.** All inference goes through the governed server-side engine.
- Results are imported as Slicer segmentation nodes. Edits are submitted back as new annotation versions.

Not part of the Python package or the uv environment, because it runs in Slicer's bundled Python. 3D Slicer is not installed on the reference dev machine yet (see `reports/environment_audit.md`).
