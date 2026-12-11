# AI Career Pilot
Upload a resume and job description to get a tailored ATS resume, skill gaps and a roadmap.

## Run
1. `cp .env.example .env`, then fill it in. Use `openssl rand -hex 32` for each secret.
2. `docker compose up --build`
3. Open http://localhost:8000 (API docs at /docs).

Test: `pip install -r requirements.txt && python -m pytest`

Production: put an HTTPS reverse proxy in front, with rate limits on /api/login and /api/register
and a request body limit of 3 MB. The score is keyword coverage, not any real ATS vendor's score.
