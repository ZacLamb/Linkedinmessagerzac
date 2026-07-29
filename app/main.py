import csv
import io
import os
from fastapi import FastAPI, Depends, UploadFile, File, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.database import init_db, SessionLocal, Prospect, StatusEnum
from app.intent_processor import generate_personalized_pitch, notify_slack_review_queue

app = FastAPI(title="Fundarauw Intent Engine")
templates = Jinja2Templates(directory="app/templates")

@app.on_event("startup")
def startup_event():
    init_db()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

@app.get("/", response_class=HTMLResponse)
def home(request: Request, db: Session = Depends(get_db)):
    prospects = db.query(Prospect).order_by(Prospect.created_at.desc()).all()
    return templates.TemplateResponse("index.html", {"request": request, "prospects": prospects})

@app.post("/upload")
async def upload_csv(
    file: UploadFile = File(...), 
    request: Request = None, 
    db: Session = Depends(get_db)
):
    contents = await file.read()
    decoded = contents.decode("utf-8")
    csv_reader = csv.DictReader(io.StringIO(decoded))
    
    app_base_url = str(request.base_url).rstrip("/")

    for row in csv_reader:
        url = row.get("linkedin_url")
        if not url:
            continue
            
        prospect = db.query(Prospect).filter(Prospect.linkedin_url == url).first()
        if not prospect:
            prospect = Prospect(
                linkedin_url=url,
                full_name=row.get("full_name"),
                company=row.get("company"),
                job_title=row.get("job_title"),
                intent_data=row.get("intent_data")
            )
            db.add(prospect)
            db.commit()
            db.refresh(prospect)

        if not prospect.generated_pitch:
            prospect.generated_pitch = generate_personalized_pitch(prospect)
            db.commit()
            
            notify_slack_review_queue(prospect, app_base_url)

    return RedirectResponse(url="/", status_code=303)

@app.get("/api/prospects/{prospect_id}/approve")
def approve_prospect(prospect_id: int, db: Session = Depends(get_db)):
    prospect = db.query(Prospect).filter(Prospect.id == prospect_id).first()
    if prospect:
        prospect.status = StatusEnum.APPROVED
        db.commit()
    return {"status": "success", "message": f"Prospect {prospect_id} approved"}

@app.post("/api/prospects/{prospect_id}/reply")
def record_reply(prospect_id: int, response_text: str = Form(...), db: Session = Depends(get_db)):
    prospect = db.query(Prospect).filter(Prospect.id == prospect_id).first()
    if prospect:
        prospect.status = StatusEnum.REPLIED
        prospect.response_text = response_text
        db.commit()
    return RedirectResponse(url="/", status_code=303)
