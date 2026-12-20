"""Signal finder: finds MCA people showing a buying signal for the Fundara CRM, then drafts a
message for Zac to approve and send himself. Nothing is ever sent automatically.

Sources (all through DataForSEO's Google SERP API, freshness judged from snippet dates, since Google's date filter hides result URLs):
  - LinkedIn posts: MCA shops hiring reps / ISO managers, people asking for an MCA CRM,
    people complaining about Centrex, new shops announcing themselves
  - LinkedIn jobs: MCA / business funding companies hiring sales reps (a growing shop)
  - Reddit and forums: "which CRM for MCA" threads

Cost: a full run of 14 queries is about $0.10-0.12 (DataForSEO live SERP pricing).
Hard cap per run: SIGNAL_RUN_BUDGET (default $0.25).
"""
import base64
import datetime
import json
import os
import re

import requests
from openai import OpenAI

from app.database import SessionLocal, Prospect, Run, StatusEnum

DFS_URL = "https://api.dataforseo.com/v3/serp/google/organic/live/advanced"
BUDGET = float(os.getenv("SIGNAL_RUN_BUDGET", "0.25"))
MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
MIN_SCORE = int(os.getenv("SIGNAL_MIN_SCORE", "5"))

# (signal_type, source, query). Kept tight to MCA so the AI check has little junk to throw out.
QUERIES = [
    ("hiring", "linkedin_job", 'site:linkedin.com/jobs "merchant cash advance" sales'),
    ("hiring", "linkedin_job", 'site:linkedin.com/jobs "MCA" ("ISO manager" OR "ISO relations" OR "business development")'),
    ("hiring", "linkedin_post", 'site:linkedin.com/posts "hiring" ("merchant cash advance" OR "MCA brokers" OR "MCA reps")'),
    ("hiring", "linkedin_post", 'site:linkedin.com/posts "we\'re hiring" ("business funding" OR "revenue based financing") closers'),
    ("crm_shopping", "linkedin_post", 'site:linkedin.com/posts ("MCA CRM" OR "CRM for MCA" OR "merchant cash advance CRM")'),
    ("crm_shopping", "reddit", 'site:reddit.com ("MCA" OR "merchant cash advance") CRM'),
    ("crm_shopping", "web", '("best CRM" OR "recommend a CRM" OR "which CRM") "merchant cash advance" broker'),
    ("centrex_pain", "linkedin_post", 'site:linkedin.com/posts "Centrex" ("CRM" OR "software") (MCA OR funding)'),
    ("centrex_pain", "reddit", 'site:reddit.com centrex CRM'),
    ("centrex_pain", "web", '"centrex software" (alternative OR switching OR "moving off")'),
    ("new_shop", "linkedin_post", 'site:linkedin.com/posts ("proud to announce" OR "excited to announce" OR "just launched") "business funding"'),
    ("new_shop", "linkedin_post", 'site:linkedin.com/posts ("opened" OR "launched" OR "started") "my own" ("ISO" OR "MCA shop" OR "funding company")'),
    ("competitor", "linkedin_post", 'site:linkedin.com/posts ("Convergehub" OR "LendSaaS" OR "Cloudsquare" OR "MCA Suite")'),
    ("growth", "linkedin_post", 'site:linkedin.com/posts ("funded" OR "record month") "MCA" team (reps OR brokers)'),
]

SIGNAL_LABEL = {
    "hiring": "Hiring reps (growing shop)",
    "crm_shopping": "Shopping for a CRM",
    "centrex_pain": "Centrex pain",
    "new_shop": "New shop",
    "competitor": "Talking about a competitor",
    "growth": "Growing team",
}

FUNDARA = """Fundara CRM (fundara.co/mca-crm) is a CRM built only for MCA broker shops, run by Zac Lamb.
It plugs revenue leakage: lead follow-up that runs itself, chasing bank statements and docs,
submissions to lenders, offers and stips tracking, renewals, and an owner view of every rep's pipeline.
Shops move over from Centrex, spreadsheets or generic CRMs. Book a call: fundara.co/book"""


def _auth():
    login, pw = os.getenv("DATAFORSEO_LOGIN"), os.getenv("DATAFORSEO_PASSWORD")
    if not login or not pw:
        raise RuntimeError("DATAFORSEO_LOGIN / DATAFORSEO_PASSWORD are not set on this service")
    return "Basic " + base64.b64encode(f"{login}:{pw}".encode()).decode()


def serp(query):
    # No Google time filter: with &tbs=qdr Google hides every result URL behind google.com/goto
    # redirects. Freshness is judged by the AI from the "N days ago" date in the snippet instead,
    # and anything already seen is skipped by URL.
    body = [{"keyword": query, "location_code": 2840, "language_code": "en", "depth": 20}]
    r = requests.post(DFS_URL, headers={"Authorization": _auth(), "Content-Type": "application/json"},
                      data=json.dumps(body), timeout=60)
    j = r.json()
    task = (j.get("tasks") or [{}])[0]
    cost = float(task.get("cost") or j.get("cost") or 0)
    items = []
    for res in task.get("result") or []:
        for it in res.get("items") or []:
            u = it.get("url") or ""
            if it.get("type") == "organic" and u.startswith("http"):
                items.append({"url": u, "title": it.get("title") or "", "snippet": it.get("description") or ""})
    return items, cost


_UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 Chrome/131 Safari/537.36"}


def resolve(url):
    """Google now wraps result URLs in google.com/goto?url=... redirects. Follow them to the real page;
    if Google answers with an interstitial instead of a redirect, take the first real link on it."""
    if "google.com/goto" not in url:
        return url
    try:
        r = requests.get(url, headers=_UA, timeout=15, allow_redirects=True)
        # First hop that leaves Google is the real result (later hops may be a site's login wall).
        for hop in [h.headers.get("Location", "") for h in r.history] + [r.url]:
            if hop.startswith("http") and "google." not in hop.split("/")[2]:
                return hop.split("?")[0]
        m = re.search(r'https://(?![^"\'<>]*google\.)[^"\'<>\s&]+', r.text)
        return m.group(0).split("?")[0] if m else None
    except Exception:
        return None


def person_link(url, title):
    """Best link for Zac to message from, plus a name guess from the result."""
    m = re.match(r"https?://(?:[a-z]{2,3}\.)?linkedin\.com/posts/([^_/]+)_", url)
    if m:
        name = re.split(r"\s+(?:on LinkedIn|posted|'s Post)|[:|–-]", title)[0].strip()
        # Open the post itself: the slug can be a person or a company page, and /in/<company> 404s.
        return url, name, "LinkedIn DM (open post, click the author)"
    if "linkedin.com/jobs" in url:
        return url, "", "LinkedIn DM to the owner / hiring manager"
    if "reddit.com" in url:
        return url, "", "Reddit reply (helpful, not salesy)"
    return url, "", "Comment or email"


# Never prospect ourselves or CRM / MCA-software vendors.
EXCLUDE = re.compile(r"\b(fundara|zac ?lamb|cloudsquare|smartmca|smart mca|centrex|convergehub|lendsaas|mca ?suite|lendingwise|okda|debtpaypro|salesforce|hubspot|gohighlevel|highlevel)\b", re.I)


def qualify(client, sig_type, item, channel):
    prompt = f"""You screen search results for Zac Lamb, who sells the Fundara CRM to MCA (merchant cash advance) broker shops.

{FUNDARA}

Search result (signal we searched for: {SIGNAL_LABEL.get(sig_type, sig_type)}):
URL: {item['url']}
Title: {item['title']}
Snippet: {item['snippet']}

Decide if this is a real person or company in the MCA / small-business funding broker world showing that signal now.
Freshness: if the snippet shows a date older than about 60 days (today is {datetime.date.today().isoformat()}), it is not relevant.
Not relevant: Fundara or Zac Lamb himself; any CRM or MCA software vendor or their staff (Cloudsquare, SmartMCA, Centrex, Convergehub, LendSaaS, MCA Suite, Okda and similar) unless it is a broker complaining about one; lenders' consumer ads, generic CRM vendors, news sites, job boards with no company, banks, mortgage, real estate, crypto, CRM vendors themselves (unless someone is complaining about one).

If relevant, write the first message Zac will send himself via: {channel}.
Rules for the message:
- Under 55 words, peer to peer, from Zac. Plain text, no emojis, no links unless it is a Reddit reply.
- Open with the specific thing they posted or are doing (the hiring, the question, the launch). No flattery.
- One line on how Fundara helps that exact situation (e.g. new reps ramp faster because follow-up and doc chasing run themselves; owner sees every rep's pipeline).
- End with a low-pressure question that leads to a quick call. Never offer a tour or a free build-out. No prices.
- Reddit: answer their question honestly first, mention Fundara as one option, disclose you run it.

Job boards and aggregators (MCAJobBoard, Indeed, ZipRecruiter, Glassdoor) are only relevant if the snippet names the hiring company; then use that company.

Return JSON only: {{"relevant": true|false, "reason": "why or why not, one short line", "score": 1-10, "name": "", "company": "", "title": "", "why_now": "one short line", "message": ""}}"""
    resp = client.chat.completions.create(
        model=MODEL, temperature=0.4, response_format={"type": "json_object"},
        messages=[{"role": "user", "content": prompt}])
    return json.loads(resp.choices[0].message.content)


def run_signals(max_queries=None):
    db = SessionLocal()
    run = Run(note="")
    db.add(run)
    db.commit()
    client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
    seen = {u for (u,) in db.query(Prospect.signal_url).filter(Prospect.signal_url.isnot(None)).all()}
    seen |= {u for (u,) in db.query(Prospect.linkedin_url).all()}
    # One open card per company: skip companies already waiting or opened.
    companies = {(c or "").strip().lower() for (c,) in db.query(Prospect.company).filter(
        Prospect.status.in_([StatusEnum.PENDING_REVIEW, StatusEnum.APPROVED])).all() if c}
    notes = []
    try:
        for sig_type, source, q in QUERIES[: max_queries or len(QUERIES)]:
            if run.cost >= BUDGET:
                notes.append(f"Stopped at budget ${BUDGET:.2f}")
                break
            try:
                items, cost = serp(q)
            except Exception as e:  # one bad query shouldn't kill the run
                notes.append(f"Query failed ({q[:40]}...): {e}")
                continue
            run.queries += 1
            run.cost += cost
            run.results += len(items)
            for it in items:
                real = resolve(it["url"])
                if not real:
                    continue
                it["url"] = real if "google.com/goto" not in it["url"] else real.split("?")[0]
                link, name_guess, channel = person_link(it["url"], it["title"])
                if EXCLUDE.search(it["title"] + " " + it["url"]):
                    continue
                if it["url"] in seen or link in seen:
                    continue
                seen.update({it["url"], link})
                try:
                    v = qualify(client, sig_type, it, channel)
                except Exception as e:
                    notes.append(f"AI check failed: {e}")
                    continue
                keep = v.get("relevant") and int(v.get("score") or 0) >= MIN_SCORE and v.get("message")
                co = (v.get("company") or "").strip().lower()
                if keep and co and co in companies:
                    keep = False
                    v["reason"] = f"already queued another signal for {v.get('company')}"
                if keep and EXCLUDE.search(" ".join(str(v.get(k) or "") for k in ("name", "company"))):
                    keep = False
                    v["reason"] = "vendor / ourselves"
                if not keep:
                    # Saved as skipped (not shown in "To send") so it's never re-checked and Zac can see why.
                    db.add(Prospect(linkedin_url=link, full_name=(v.get("name") or name_guess or "")[:255],
                                    company=(v.get("company") or "")[:255], source=source, signal_type=sig_type,
                                    signal_url=it["url"][:800], signal_text=f"{it['title']}\n{it['snippet']}",
                                    score=int(v.get("score") or 0), channel=channel,
                                    intent_data=("AI skipped: " + (v.get("reason") or "not relevant"))[:900],
                                    generated_pitch=v.get("message") or "", status=StatusEnum.REJECTED))
                    db.commit()
                    continue
                db.add(Prospect(
                    linkedin_url=link, full_name=(v.get("name") or name_guess or "")[:255],
                    company=(v.get("company") or "")[:255], job_title=(v.get("title") or "")[:255],
                    intent_data=v.get("why_now") or SIGNAL_LABEL.get(sig_type), source=source,
                    signal_type=sig_type, signal_url=it["url"][:800],
                    signal_text=f"{it['title']}\n{it['snippet']}", score=int(v.get("score") or 0),
                    channel=channel, generated_pitch=v["message"], status=StatusEnum.PENDING_REVIEW))
                run.added += 1
                if co:
                    companies.add(co)
                db.commit()
        run.note = "; ".join(notes)[:2000]
        db.commit()
        return {"queries": run.queries, "results": run.results, "added": run.added,
                "cost": round(run.cost, 4), "notes": notes}
    finally:
        db.close()


def last_run():
    db = SessionLocal()
    try:
        return db.query(Run).order_by(Run.started_at.desc()).first()
    finally:
        db.close()


def due_today(hour_utc=10):
    """True once per day after hour_utc (10:00 UTC = 5am Eastern, ready before the 6am block)."""
    # Due once today's 10:00 UTC slot has passed and no run started since that slot. (Comparing dates
    # alone skipped a morning when a manual run had happened after midnight UTC.)
    now = datetime.datetime.utcnow()
    slot = now.replace(hour=hour_utc, minute=0, second=0, microsecond=0)
    if now < slot:
        return False
    r = last_run()
    return not r or r.started_at < slot
