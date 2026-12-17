# Weather-Aware Truck Routing

A React + Django web app that helps a truck driver choose the safest route based on weather, load weight and travel time.

- `backend/`: Django 5 + Django REST Framework API
- `frontend/`: React + TypeScript (Vite), Tailwind CSS, MapLibre GL

## Run locally

Requires Python 3.10+ and Node 20.19+ or 22.12+. Commands are for Windows PowerShell.

### Backend (http://localhost:8000)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env   # then set SECRET_KEY, and MAPBOX_TOKEN for routing
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe manage.py runserver
```

Check it at http://localhost:8000/api/health/, which should return `{"status": "ok"}`.

### Frontend (http://localhost:5173)

```powershell
cd frontend
npm install
npm run dev
```

The frontend calls the API at `VITE_API_BASE_URL` (default `http://localhost:8000`). To change it, copy `.env.example` to `.env` and edit it.
