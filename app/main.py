import csv
import datetime
import hashlib
import hmac
import io
import os
import threading
import time

from fastapi import FastAPI, Depends, UploadFile, File, Request, Form, BackgroundTasks
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.database import init_db, SessionLocal, Prospect, StatusEnum
from app.intent_processor import generate_personalized_pitch
from app.signals import run_signals, last_run, due_today, SIGNAL_LABEL

app = FastAPI(title="Fundara Signal Finder")
templates = Jinja2Templates(directory="app/templates")
PASSWORD = os.getenv("APP_PASSWORD", "")
COOKIE = "sf_auth"
running = {"now": False}


def token():
    return hmac.new(PASSWORD.encode(), b"fundara-signal-finder", hashlib.sha256).hexdigest()


@app.middleware("http")
async def gate(request: Request, call_next):
    open_paths = ("/login", "/health")
    if PASSWORD and not request.url.path.startswith(open_paths) and request.cookies.get(COOKIE) != token():
        if request.url.path.startswith("/api/"):
            return JSONResponse({"error": "login required"}, status_code=401)
        return RedirectResponse("/login", status_code=303)
    return await call_next(request)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def run_job():
    if running["now"]:
        return
    running["now"] = True
    try:
        print("signal run:", run_signals(), flush=True)
    except Exception as e:
        print("signal run failed:", e, flush=True)
    finally:
        running["now"] = False


def scheduler():
    # Daily run at 10:00 UTC (5am Eastern) so the list is ready for the 6am block.
    while True:
        try:
            if os.getenv("DATAFORSEO_LOGIN") and due_today():
                run_job()
        except Exception as e:
            print("scheduler:", e, flush=True)
        time.sleep(600)


@app.on_event("startup")
def startup_event():
    init_db()
    threading.Thread(target=scheduler, daemon=True).start()


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, bad: int = 0):
    return templates.TemplateResponse("login.html", {"request": request, "bad": bad})


@app.post("/login")
def login(password: str = Form(...)):
    if PASSWORD and hmac.compare_digest(password, PASSWORD):
        r = RedirectResponse("/", status_code=303)
        r.set_cookie(COOKIE, token(), httponly=True, samesite="lax", max_age=60 * 60 * 24 * 60)
        return r
    return RedirectResponse("/login?bad=1", status_code=303)


@app.get("/", response_class=HTMLResponse)
def home(request: Request, view: str = "today", db: Session = Depends(get_db)):
    q = db.query(Prospect)
    if view == "today":
        q = q.filter(Prospect.status == StatusEnum.PENDING_REVIEW).order_by(Prospect.score.desc().nullslast(), Prospect.created_at.desc())
    elif view == "opened":
        q = q.filter(Prospect.status == StatusEnum.APPROVED).order_by(Prospect.created_at.desc())
    elif view == "sent":
        q = q.filter(Prospect.status.in_([StatusEnum.SENT, StatusEnum.REPLIED])).order_by(Prospect.sent_at.desc().nullslast())
    elif view == "skipped":
        q = q.filter(Prospect.status == StatusEnum.REJECTED).order_by(Prospect.created_at.desc())
    rows = q.limit(200).all()
    counts = {s.value: db.query(Prospect).filter(Prospect.status == s).count() for s in StatusEnum}
    week_ago = datetime.datetime.utcnow() - datetime.timedelta(days=7)
    sent_week = db.query(Prospect).filter(Prospect.sent_at >= week_ago).count()
    replied = db.query(Prospect).filter(Prospect.status == StatusEnum.REPLIED).count()
    return templates.TemplateResponse("index.html", {
        "request": request, "prospects": rows, "view": view, "counts": counts, "labels": SIGNAL_LABEL,
        "last": last_run(), "running": running["now"], "sent_week": sent_week, "replied": replied,
        "dfs": bool(os.getenv("DATAFORSEO_LOGIN")), "locked": bool(PASSWORD)})


@app.post("/run")
def run_now(bg: BackgroundTasks):
    bg.add_task(run_job)
    return RedirectResponse("/?view=today&started=1", status_code=303)


@app.get("/api/debug-serp")
def debug_serp(q: str = 'site:linkedin.com/jobs "merchant cash advance" sales', window: str = "m"):
    """Raw DataForSEO items for one query (behind the login), for tuning the signal finder."""
    import base64, json as _j, requests as _rq
    from app.signals import _auth, DFS_URL
    body = [{"keyword": q, "location_code": 2840, "language_code": "en", "depth": 10, **({"search_param": "&tbs=qdr:" + window} if window else {})}]
    j = _rq.post(DFS_URL, headers={"Authorization": _auth(), "Content-Type": "application/json"}, data=_j.dumps(body), timeout=60).json()
    task = (j.get("tasks") or [{}])[0]
    items = [it for res in (task.get("result") or []) for it in (res.get("items") or [])]
    return {"status": task.get("status_message"), "cost": task.get("cost"),
            "items": [{k: it.get(k) for k in ("type", "url", "title", "domain", "breadcrumb", "description")} for it in items[:12]]}


@app.get("/api/today")
def api_today(db: Session = Depends(get_db)):
    """For the morning brief: today's approved-to-send list as JSON."""
    rows = db.query(Prospect).filter(Prospect.status == StatusEnum.PENDING_REVIEW).order_by(Prospect.score.desc().nullslast()).limit(25).all()
    return [{"id": p.id, "name": p.full_name, "company": p.company, "why": p.intent_data, "signal": p.signal_type,
             "open": p.linkedin_url, "source_url": p.signal_url, "channel": p.channel, "message": p.generated_pitch} for p in rows]


@app.post("/api/prospects/{pid}/status")
def set_status(pid: int, status: str = Form(...), message: str = Form(None), db: Session = Depends(get_db)):
    p = db.query(Prospect).filter(Prospect.id == pid).first()
    if not p:
        return JSONResponse({"error": "not found"}, status_code=404)
    if message is not None and message.strip():
        p.generated_pitch = message.strip()
    p.status = StatusEnum(status)
    if p.status == StatusEnum.SENT and not p.sent_at:
        p.sent_at = datetime.datetime.utcnow()
    db.commit()
    return {"ok": True}


@app.get("/api/prospects/{pid}/approve")  # kept for old Slack links
def approve_prospect(pid: int, db: Session = Depends(get_db)):
    p = db.query(Prospect).filter(Prospect.id == pid).first()
    if p:
        p.status = StatusEnum.APPROVED
        db.commit()
    return RedirectResponse("/?view=opened", status_code=303)


@app.post("/api/prospects/{pid}/reply")
def record_reply(pid: int, response_text: str = Form(...), db: Session = Depends(get_db)):
    p = db.query(Prospect).filter(Prospect.id == pid).first()
    if p:
        p.status = StatusEnum.REPLIED
        p.response_text = response_text
        p.replied_at = datetime.datetime.utcnow()
        db.commit()
    return RedirectResponse("/?view=sent", status_code=303)


@app.post("/upload")
async def upload_csv(file: UploadFile = File(...), db: Session = Depends(get_db)):
    reader = csv.DictReader(io.StringIO((await file.read()).decode("utf-8-sig")))
    for row in reader:
        url = (row.get("linkedin_url") or "").strip()
        if not url or db.query(Prospect).filter(Prospect.linkedin_url == url).first():
            continue
        p = Prospect(linkedin_url=url, full_name=row.get("full_name"), company=row.get("company"),
                     job_title=row.get("job_title"), intent_data=row.get("intent_data"), source="csv",
                     channel="LinkedIn DM")
        p.generated_pitch = generate_personalized_pitch(p)
        db.add(p)
        db.commit()
    return RedirectResponse("/?view=today", status_code=303)
