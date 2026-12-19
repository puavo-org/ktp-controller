# API general info

Key technology: Python3, FastAPI, Uvicorn, SQLAlchemy, Sqlite3, Alembic, Redis

Main responsibilities:

- Permanent data storage for Agent-driven state machine.

- Async command dispatching to Agent via websockets.

## API coding Conventions

All SQLAlchemy ORM models: @ktp_controller/api/models.py

All endpoints: @ktp_controller/api/*/routes.py

All endpoints use POST method, the final part of the path is a
verb. e.g. `POST /api/v1/exam/get_curent_exam_package`.

Endpoint function name is the verb prefixed with a single underscore,
e.g. _get_current_exam_package.
