# Automatic Timetable Conflict Detector

A Flask timetable app with separate teacher and student accounts. Teachers create and manage class schedules; students get a read-only view of the schedule for their assigned class or section.

## Run locally

```powershell
py -3 -m pip install -r requirements.txt
py -3 app.py
```

Open <http://127.0.0.1:5000> and create an account as a **Teacher** or **Student**. Teachers add a class or section (for example, `MCA A`); its enrollment code then appears on the teacher dashboard. Students register with the code provided by their teacher and are linked to that teacher's section.

Data is stored in `instance/timetable.sqlite3` and persists after the server stops. Set a stable random `SECRET_KEY` environment variable before deploying so login sessions remain valid across restarts. Teacher account registration is open for this local/demo app; a real institution should restrict teacher registration to approved accounts.

## Features

- Password-hashed login and role-specific pages.
- Teachers can add and delete their own schedule entries and load a sample schedule.
- Students need a teacher-issued enrollment code and can only view entries for that teacher's assigned class; they cannot add or delete entries.
- Search and day filters, CSV export, conflict detection, and suggested free slots.
- CSRF protection on form submissions and SQLite-backed persistent storage.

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

**Author:** Hariharan S, MCA, K.S.Rangasamy College of Technology
