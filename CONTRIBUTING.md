# Contributing to AnchorLive

We welcome PRs for new **Scenarios**, **Visual Styles**, **Personas**, **Stage Skins**, **Preset Bundles**, and **Provider Adapters**!

## Adding Templates (No Python Required)

All 6 template dimensions live as declarative YAML under `templates/dimensions/`:

1. `templates/dimensions/scenarios.yaml`
2. `templates/dimensions/styles.yaml`
3. `templates/dimensions/framings.yaml`
4. `templates/dimensions/topologies.yaml`
5. `templates/dimensions/personas.yaml`
6. `templates/dimensions/skins.yaml`
7. `templates/presets.yaml` (one-click combinations)

After editing any YAML file, verify schema & graph invariants with:

```bash
pytest tests/test_templates.py -v
```

## Adding a New Provider Adapter

Implement `ImageProvider`, `VideoProvider`, `LLMProvider`, or `TTSProvider` in `anchorlive/providers/` and wire it into `anchorlive/providers/base.py`. Include mocked `httpx` unit tests in `tests/test_providers.py` — never commit real API keys or personal media assets.
