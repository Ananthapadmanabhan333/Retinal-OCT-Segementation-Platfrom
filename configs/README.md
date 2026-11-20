# configs/

Versioned **experiment** configurations (YAML), validated by `retinaseg.config` (Pydantic, unknown keys rejected). Each resolved config has a SHA-256 hash recorded with every run.

| File | Purpose |
|---|---|
| `example_attention_unet.yaml` | Development starting point. **Not tuned or validated.** Its `dataset_version` is a placeholder |

Machine-local settings (paths, MLflow URI, GPU selection) belong in `.env` (template: `.env.example`), not here.

```bash
uv run retinaseg config validate configs/example_attention_unet.yaml
```
