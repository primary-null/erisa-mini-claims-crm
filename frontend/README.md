# ERISA Recovery Mini Claims CRM — Frontend

React + TypeScript + Vite frontend built against `../API_CONTRACT.md`.

## Stack
- Vite, React, TypeScript, Tailwind CSS
- React Router, TanStack Query
- Recharts, Lucide React

## Development

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api` and `/health` to `http://127.0.0.1:8000` (override with `VITE_API_BASE_URL` if needed). Authentication uses HttpOnly cookies (`credentials: "include"`), never `localStorage`.

```bash
npm test
```

## Build & Type Check

```bash
npm run typecheck
npm run build
```

## Demo Accounts
Documented in `../API_CONTRACT.md` and shown on the Login screen:
- `k.nguyen@erisarecovery.com` / `AnalystDemo!1` (analyst)
- `m.chen@erisarecovery.com` / `AnalystDemo!1` (analyst)
- `admin@erisarecovery.com` / `AdminDemo!1` (admin)
