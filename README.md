# Weather-aware truck routing

A React + Django app that compares truck routes by the weather the driver will meet at each point, at the
time they get there, and recommends one.

**Live app:** https://zainulabideen041-weather-truck-routing.hf.space

## Run it

Needs Python 3.12+ and Node 22+. No API keys and no database.

```bash
# Terminal 1: API on http://127.0.0.1:8000
cd backend
python -m venv .venv
.venv/bin/pip install -r requirements.txt          # Windows: .venv\Scripts\pip
DJANGO_DEBUG=1 .venv/bin/python manage.py runserver # PowerShell: $env:DJANGO_DEBUG=1; .venv\Scripts\python manage.py runserver

# Terminal 2: app on http://localhost:5173
cd frontend
npm install
npm run dev
```

Tests (no network needed): `python manage.py test` in `backend`, `npm test` in `frontend`.

**Deploy:** the `Dockerfile` builds the frontend and serves it from Django as one service. `render.yaml` sets
it up on Render. It also runs as a Hugging Face Docker Space with `app_port: 8000`. Elsewhere, set
`DJANGO_ALLOWED_HOSTS`.

## How it works

1. **Routes.** Valhalla's truck profile (height, weight, truck access, truck speeds) gives the route and its
   alternates. When that is fewer than three, the app routes through via-points: sideways offsets snapped to
   main roads on short trips, freight hub cities on long ones. Near-duplicates, out-and-back spurs and routes
   over 1.4 times the fastest are dropped.
2. **Checkpoints.** One at the start, one every 10, 25 or 50 miles, one at the destination. ETAs follow the
   router's time for each stretch of road, not an average speed.
3. **Weather.** The Open-Meteo hourly forecast is read at each checkpoint's ETA.
4. **Risk.** Each checkpoint takes the worst of wind (after the load rules), rain and snow. It stands for the
   road halfway to each neighbour, which gives the miles at each level.
5. **Recommendation.** Routes are ranked by fewest Severe miles, fewest High miles, lowest average risk, then
   shortest time.
6. **Heatmap.** The server sends severity on a grid around the routes for hours 0 to 48 after departure. The
   browser works out each pixel's blend weights once, so each slider step is one weighted sum per pixel.

| Where | What |
| --- | --- |
| `backend/planner/domain/` | Risk rules, checkpoints, ranking, geometry. Pure functions, no I/O. |
| `backend/planner/clients/` | Valhalla and OSRM, Open-Meteo, Photon |
| `backend/planner/services.py` | The two use cases: plan a trip, build the heatmap |
| `frontend/src/lib/` | API types, heatmap interpolation, truck position |
| `frontend/src/components/` | Form, results, map, forecast bar |

## Decisions where the brief was open

- **Band edges.** Bands are continuous (34.5 mph is Moderate), and a shared edge such as 0.25 in/hr takes the
  higher level. No Travel for rain and snow starts strictly above 1.00 and 3.0, as written.
- **No Travel routes** rank below every open route. If all routes are blocked, none is recommended.
- **Average risk** is weighted by miles, from 0 (Low) to 4 (No Travel), and compared to one decimal, so a
  trivial weather difference doesn't outweigh hours of driving.
- **Wind** means sustained wind. Gusts are shown at each checkpoint but don't change the risk level.
- **Rain and snow** values cover the hour that ends at their timestamp, so 14:20 uses the 15:00 value.
- **Departure** is local time at the origin. The slider counts hours from departure.

## Limits

- Place search covers the US, Canada and Mexico. The via-point cities for long trips are all in the US.
- ETAs are driving time only, without hours-of-service breaks.
- The public Valhalla server rejects requests over 1,500 km. Longer trips are traced on OSRM, then cut into
  legs that are each routed for a truck.
- The public Valhalla server allows an average of 10 requests a minute for the whole app. A new trip uses 1 to
  about 12; repeated trips come from a 24-hour cache.
- If Valhalla is down, the app shows OSRM car routes with a warning.
- Open-Meteo allows 600 locations a minute. Forecast points are snapped to a grid, shared between routes and
  cached for 30 minutes. Several new long trips in one minute can still reach the limit; the app then says so.
- The routing, weather and place-search servers are free public ones. Production use needs hosted plans, set
  through `VALHALLA_URL`, `OSRM_URL`, `OPEN_METEO_URL` and `PHOTON_URL`.
