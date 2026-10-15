"""Web app: paste a YouTube link or upload a video, get study notes as a PDF.

Run:  uvicorn app:app --port 8000   then open http://localhost:8000
"""

from __future__ import annotations

import os
import shutil
import threading
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse

from videonotes import pipeline

JOBS_DIR = os.environ.get("VIDEO_NOTES_DIR", os.path.join(os.path.dirname(__file__), "jobs"))
HERE = os.path.dirname(os.path.abspath(__file__))

app = FastAPI(title="Video Notes")
jobs: dict[str, dict] = {}
lock = threading.Lock()
# Each job already runs Claude calls in parallel; two jobs at a time keeps the machine responsive.
executor = ThreadPoolExecutor(max_workers=2)


def _update(job_id: str, **fields):
    with lock:
        jobs[job_id].update(fields)


def _work(job_id: str, url: str | None, file: str | None, language: str, pptx: bool):
    try:
        result = pipeline.run(
            url=url, file=file, workdir=os.path.join(JOBS_DIR, job_id), language=language, pptx=pptx,
            on_progress=lambda pct, msg: _update(job_id, progress=pct, message=msg),
        )
        _update(job_id, status="done", progress=100, message="Your notes are ready",
                title=result["title"], files={k: v for k, v in result.items() if k in ("pdf", "pptx")})
    except Exception as e:  # report any failure to the page instead of a silent stall
        traceback.print_exc()
        _update(job_id, status="error", message=f"{type(e).__name__}: {e}")


@app.get("/", response_class=HTMLResponse)
def index():
    with open(os.path.join(HERE, "static", "index.html"), encoding="utf-8") as f:
        return f.read()


@app.post("/api/jobs")
async def create_job(url: str = Form(""), language: str = Form("English"),
                     pptx: bool = Form(False), file: UploadFile | None = File(None)):
    url = url.strip()
    if not url and not (file and file.filename):
        raise HTTPException(400, "Paste a video link or choose a video file")
    job_id = uuid.uuid4().hex[:12]
    workdir = os.path.join(JOBS_DIR, job_id)
    os.makedirs(workdir, exist_ok=True)
    saved = None
    if not url:
        # Keep the original name: it becomes the fallback title of the notes.
        saved = os.path.join(workdir, "upload_" + os.path.basename(file.filename))
        with open(saved, "wb") as out:
            shutil.copyfileobj(file.file, out)
    jobs[job_id] = {"id": job_id, "status": "running", "progress": 0, "message": "Queued", "files": {}}
    executor.submit(_work, job_id, url or None, saved, language.strip() or "English", pptx)
    return {"id": job_id}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Unknown job")
    return {**job, "files": list(job["files"])}


@app.get("/api/jobs/{job_id}/{kind}")
def download(job_id: str, kind: str):
    path = jobs.get(job_id, {}).get("files", {}).get(kind)
    if not path:
        raise HTTPException(404, "File not ready")
    media = {"pdf": "application/pdf",
             "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation"}[kind]
    return FileResponse(path, media_type=media, filename=os.path.basename(path))
