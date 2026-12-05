# Current portal source

This directory is the editable Figma-based React/TypeScript application.
`main.tsx` bootstraps `App.tsx`; feature components and API/data adapters live
beside it. Do not use the retired frontend implementation.

## Responsibilities

- Render navigation and operational UI from source-backed API responses.
- Preserve fresh, stale, failed, empty, and unavailable evidence states.
- Keep network loading in `api.ts` and domain-specific data modules.
- Let React escape untrusted values; never inject raw API HTML.

Build output is generated into `frontend/`, which FastAPI/NGINX serves.
Do not edit generated deployment assets by hand.

## Checks

```powershell
npm --prefix frontend-revamp test
npm --prefix frontend-revamp run build
python -m pytest tests/browser/test_figma_revamp.py --run-browser -q
```

See `docs/FRONTEND_REVAMP.md` for integration details.
