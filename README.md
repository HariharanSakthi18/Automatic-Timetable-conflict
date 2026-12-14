# Automatic Timetable Conflict Detector

A Flask timetable app with separate teacher and student accounts. Teachers create and manage class schedules; students get a read-only view of the schedule for their assigned class or section.

## Run locally

```powershell
py -3 -m pip install -r requirements.txt
py -3 app.py
```

Open <http://127.0.0.1:5000> and create an account as a **Teacher** or **Student**. Teachers add a class or section (for example, `MCA A`); its enrollment code then appears on the teacher dashboard. Students register with the code provided by their teacher and are linked to that teacher's section.

Local development uses `instance/timetable.sqlite3`. Set `DATABASE_URL` to use PostgreSQL instead. On Vercel, configure both `DATABASE_URL` (a pooled PostgreSQL connection string) and a stable, randomly generated `SECRET_KEY` in the project environment variables. Vercel deployments require both, so timetable changes persist across function instances and login sessions survive restarts.

## Features

- Password-hashed login and role-specific pages.
- Teachers can add and delete their own schedule entries and load a sample schedule.
- Students need a teacher-issued enrollment code and can only view entries for that teacher's assigned class; they cannot add or delete entries.
- Search and day filters, CSV export, conflict detection, and suggested free slots.
- CSRF protection on form submissions and persistent database storage.
- PostgreSQL support for hosted deployments; static assets are served from `public/` on Vercel.

## DSA concepts

The scheduling algorithms are in `scheduler.py`:

- A hash map groups timetable entries by day.
- Merge sort orders classes by start time in `O(n log n)`.
- An interval scan detects overlaps in `O(n log n + k)` after sorting, where `k` is the number of candidate overlapping pairs (worst case `O(n²)`).
- Free-slot suggestions scan 15-minute increments from 09:00 to 17:00 and check the existing intervals.

Run the access-control and feature tests with:

```powershell
py -3 -m unittest discover -s tests -v
```

## Deploy to Vercel

1. Import this GitHub repository into Vercel and select the repository root as the project root.
2. Create a PostgreSQL database and configure its pooled connection string as `DATABASE_URL`.
3. Generate a long random value for `SECRET_KEY` and add it as a Vercel environment variable for Production and Preview.
4. Deploy. The `/health` endpoint checks that the app can reach its configured database.

Vercel detects the Flask application in `app.py`. Keep static assets under `public/`; the app uses `public/static/` for the same `/static/...` URLs locally and on Vercel.

**Author:** Hariharan S, MCA, K.S.Rangasamy College of Technology
