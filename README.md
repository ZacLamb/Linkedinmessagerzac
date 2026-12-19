# Fundara Signal Finder (LinkedIn outreach, human-in-the-loop)

Finds MCA broker shops showing a buying signal for the Fundara CRM, drafts a first message, and gives
Zac a daily list to approve. **Nothing is ever sent automatically**: Zac clicks "Copy message & open
profile", pastes, sends, then marks it sent. (Automated LinkedIn sending gets accounts restricted.)

## Signals (past 7 days, via DataForSEO Google SERP)
- MCA / business funding shops hiring reps or ISO managers (LinkedIn jobs and posts)
- People asking which CRM to use for MCA (LinkedIn, Reddit, forums)
- Centrex complaints / people switching
- New shops announcing themselves
- People posting about competitors (Convergehub, LendSaaS, Cloudsquare, MCA Suite)

Each result is screened by OpenAI (relevance + 1-10 fit); only fit 6+ is queued.
Runs daily at 10:00 UTC (5am ET) plus a "Find signals now" button. About $0.03 per run, capped by `SIGNAL_RUN_BUDGET`.

## Railway variables
`DATABASE_URL`, `OPENAI_API_KEY`, `DATAFORSEO_LOGIN`, `DATAFORSEO_PASSWORD`, `APP_PASSWORD`,
optional `SIGNAL_RUN_BUDGET` (default 0.25), `OPENAI_MODEL` (default gpt-4o-mini).

`GET /api/today` returns the waiting list as JSON (for the morning brief). CSV upload still works.
