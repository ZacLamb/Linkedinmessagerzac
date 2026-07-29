import os
from openai import OpenAI
from sqlalchemy.orm import Session
from app.database import Prospect, StatusEnum
import requests

client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
SLACK_WEBHOOK_URL = os.getenv("SLACK_WEBHOOK_URL")

def generate_personalized_pitch(prospect: Prospect) -> str:
    prompt = f"""
    You are writing a short, direct LinkedIn DM for an AI underwriter tool called Fundarauw (fundarauw.com).
    
    Prospect Info:
    - Name: {prospect.full_name or 'there'}
    - Title: {prospect.job_title or 'Underwriter/Lender'}
    - Company: {prospect.company or 'your company'}
    - Expressed Intent/Topics: {prospect.intent_data}
    
    Guidelines:
    1. Keep it under 60 words. Speak peer-to-peer.
    2. Focus on turnaround time, reducing manual doc review, and deal throughput.
    3. Include a clean mention of fundarauw.com.
    4. End with a low-friction question (e.g., "Open to taking a quick look?").
    """
    
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": prompt}],
        temperature=0.7,
    )
    return response.choices[0].message.content.strip()

def notify_slack_review_queue(prospect: Prospect, app_url: str):
    if not SLACK_WEBHOOK_URL:
        return

    payload = {
        "text": f"🚨 *New Pitch Ready for Approval*",
        "attachments": [
            {
                "color": "#36a64f",
                "fields": [
                    {"title": "Target", "value": f"<{prospect.linkedin_url}|{prospect.full_name or 'Prospect'}> ({prospect.job_title} @ {prospect.company})", "short": False},
                    {"title": "Intent Signal", "value": str(prospect.intent_data), "short": False},
                    {"title": "Generated Pitch", "value": prospect.generated_pitch, "short": False}
                ],
                "actions": [
                    {
                        "type": "button",
                        "text": "Approve & Mark Sent",
                        "url": f"{app_url}/api/prospects/{prospect.id}/approve"
                    }
                ]
            }
        ]
    }
    requests.post(SLACK_WEBHOOK_URL, json=payload)
