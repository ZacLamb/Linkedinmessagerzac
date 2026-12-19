import os
from openai import OpenAI
from app.database import Prospect
from app.signals import FUNDARA, MODEL

client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))


def generate_personalized_pitch(prospect: Prospect) -> str:
    """Pitch for rows uploaded by CSV (the signal finder writes its own)."""
    prompt = f"""Write a short LinkedIn DM from Zac Lamb pitching the Fundara CRM.

{FUNDARA}

Prospect:
- Name: {prospect.full_name or 'there'}
- Title: {prospect.job_title or ''}
- Company: {prospect.company or ''}
- What they've been doing / posting: {prospect.intent_data or ''}

Rules: under 55 words, peer to peer, plain text, no emojis, no prices, no links.
Open with the specific thing about them. One line on how Fundara fixes that situation.
End with a low-pressure question that leads to a quick call (never a tour or free build-out)."""
    r = client.chat.completions.create(model=MODEL, temperature=0.6,
                                       messages=[{"role": "user", "content": prompt}])
    return r.choices[0].message.content.strip()
