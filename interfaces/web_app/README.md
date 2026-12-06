# DICNN Web Application (`interfaces/web_app`)

Enterprise React 19 + TypeScript + Vite + Tailwind CSS v4 frontend for **DICNN — Dynamic Interactive CNN** (AI-Powered Retinal Layer Segmentation for OCT).

> **Research use only.** Not for clinical diagnosis or treatment decisions.

## Stack

- **Core**: React 19, TypeScript, Vite 8, Tailwind CSS v4, React Router 8
- **Data & State**: TanStack Query v5, Zod v4 schema validation, Zustand (`uiStore`), React Hook Form
- **Visualization & Motion**: HTML5 Canvas bit-exact OCT viewer, Recharts, Framer Motion, Lucide React

## Development

```bash
pnpm install
pnpm dev         # http://127.0.0.1:5173 (proxies /api to http://127.0.0.1:8765)
pnpm typecheck   # TypeScript project build check
pnpm test        # Vitest + Testing Library unit tests
pnpm build       # Production bundle in dist/
```

## Environment Variables

- `RLS_API_URL` (dev server proxy target, default `http://127.0.0.1:8765`)
- `VITE_API_URL` (optional absolute backend origin for standalone static deployments such as Vercel; defaults to same-origin `""`, calling `/api/v1/...`)

## Vercel Deployment & Demo Login

- **Live URL**: https://retinal-oct-segmentation-platform.vercel.app
- **Demo Preview Email / Username**: `demo@dicnn.ai` (or `demo`)
- **Demo Preview Password**: `DICNN-Demo-2026`

Configured via [`vercel.json`](vercel.json) with SPA fallback rewrites (excluding `/api/*`) and hardened security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`). Set Root Directory to `interfaces/web_app` when linking the repository on Vercel.
