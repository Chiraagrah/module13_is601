# JWT Authentication and Calculations API

FastAPI application with JWT login and registration, Jinja front-end pages, PostgreSQL persistence, Playwright end-to-end tests, Docker, and GitHub Actions CI/CD.

## Run locally

Requires Python 3.11 or newer.

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# Start PostgreSQL (or use docker-compose)
docker compose up -d db

export DATABASE_URL=postgresql://postgres:postgres@localhost:5432/fastapi_db
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Open:

- Front-end: http://127.0.0.1:8000
- Registration: http://127.0.0.1:8000/register
- Login: http://127.0.0.1:8000/login
- API docs: http://127.0.0.1:8000/docs

Authentication API routes are also available at `/auth/register` and `/auth/login`. Assignment-compatible aliases are `/register` and `/login`.

## Run with Docker Compose

```bash
docker compose up --build
```

## Run tests

```bash
pytest tests/unit/
pytest tests/integration/
pytest tests/e2e/
```

Install the Playwright browser before UI tests:

```bash
playwright install --with-deps chromium
pytest tests/e2e/test_auth_ui.py -v
```

The E2E suite checks successful registration and login, short-password registration feedback, and wrong-password login feedback.

## Screenshots

### Test results

![Playwright E2E test run showing all 16 tests passed](docs/screenshots/playwright-e2e-passed.png)

![GitHub Actions workflow history showing a successful run](docs/screenshots/github-actions-runs.png)

### Application

![Calculations dashboard with a successful calculation and history](docs/screenshots/calculation-dashboard.png)

![Login page showing successful login feedback](docs/screenshots/login-success.png)

![Registration page showing duplicate username or email feedback](docs/screenshots/registration-validation-error.png)

## Docker Hub

GitHub Actions publishes the image to [Docker Hub](https://hub.docker.com/r/choreazam/601_module13) after the checks pass on `main`.

Pull the latest deployment:

```bash
docker pull choreazam/601_module13:latest
```

Each deployment also publishes a commit-specific tag: `choreazam/601_module13:<commit-sha>`.

Configure these GitHub repository secrets for deployment:

- `DOCKERHUB_USERNAME`
- `DOCKERHUB_TOKEN`

## Reflection

The main implementation challenge was keeping the existing `/auth/*` API compatible with the assignment's `/register` and `/login` routes while supporting both username and email login. The Pydantic schemas provide server-side validation and duplicate handling is enforced by both application checks and database uniqueness. Front-end validation gives immediate feedback for malformed email, password length, confirmation mismatch, and authentication failures.

Testing required coordination between pytest fixtures, the FastAPI subprocess, PostgreSQL, and Playwright's browser context. Using unique test identities prevents duplicate-user failures across reruns. The CI workflow now installs Chromium, runs the existing test suites and Playwright UI tests, and only deploys to Docker Hub after all required checks pass.
