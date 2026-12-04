from pathlib import Path
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from app.core.config import settings
from app.core.database import Base, engine
from app import models
from app.api import router

app=FastAPI(title=settings.app_name,version="1.0.0",description="Gridiron Armour admin and mobile API")
Path(settings.upload_dir).mkdir(parents=True,exist_ok=True)
app.mount("/uploads",StaticFiles(directory=settings.upload_dir),name="uploads")
app.include_router(router,prefix="/api/v1")
@app.on_event("startup")
def startup():
    Base.metadata.create_all(bind=engine)
@app.get("/health")
def health():return {"success":True,"message":"API is running"}
