# Fundarauw LinkedIn Intent Agent

An agentic Human-in-the-Loop (HITL) system for processing LinkedIn intent data, generating personalized pitches for `fundarauw.com`, and managing outreach approval and responses.

## Setup & Deployment on Railway

1. **Push to GitHub**: Initialize a Git repository and push this codebase to GitHub.
2. **Deploy on Railway**:
   - Create a new project on Railway.
   - Attach a PostgreSQL database service (Railway automatically sets `DATABASE_URL`).
   - Connect your GitHub repository to the web service.
3. **Environment Variables**:
   Set the following variables in Railway:
   - `OPENAI_API_KEY`: Your OpenAI API key.
   - `SLACK_WEBHOOK_URL`: (Optional) Slack webhook for 1-click review notifications.
4. **CSV Format**:
   Upload CSVs with headers: `linkedin_url`, `full_name`, `company`, `job_title`, `intent_data`.
