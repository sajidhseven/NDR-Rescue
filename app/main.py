from contextlib import asynccontextmanager, nullcontext
import secrets, threading, statistics, logging
from pathlib import Path
from fastapi import FastAPI, HTTPException, Depends, Request
from fastapi.exceptions import RequestValidationError
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from . import config
from .store import Store
from .service import Service
from .tms import TMSError
from .process_lock import process_lock

ROOT=Path(__file__).resolve().parent.parent
class Start(BaseModel):
    awb:str=Field(min_length=1,max_length=80,pattern=r"^[A-Za-z0-9_-]+$")
    tms_api_key:str=Field(min_length=1,max_length=1024)
class Text(BaseModel):
    text:str=Field(min_length=1,max_length=2400)
class Manual(Text): pass

def create_app(service=None,enable_eval=config.ENABLE_EVAL,ops_password=config.OPS_PASSWORD,default_key=config.DEFAULT_KEY,background=True,demo=False):
    if demo and service is None: raise ValueError("Demo requires an isolated service")
    if demo: enable_eval=False
    state=service or Service(Store(config.DATA_DIR/"rescue.sqlite3"))
    stop=threading.Event()
    sync_guard=threading.Lock()
    def poll():
        if not default_key or not sync_guard.acquire(False): return
        try: state.sync(default_key)
        except TMSError: pass # sync status already persisted
        except Exception: logging.error("TMS poll failed unexpectedly (details redacted)")
        finally: sync_guard.release()
    def upkeep():
        while not stop.is_set():
            try: state.tick()
            except Exception: logging.error("Scheduler iteration failed (details redacted)")
            stop.wait(3)
    def polling():
        while not stop.is_set():
            poll()
            stop.wait(config.POLL)
    @asynccontextmanager
    async def lifespan(app):
        threads = []
        lock = process_lock(state.s.path.parent / "worker.lock") if background else nullcontext()
        with lock:
            try:
                if background:
                    stop.clear()
                    for target in (upkeep, polling):
                        thread = threading.Thread(target=target, daemon=True)
                        thread.start()
                        threads.append(thread)
                yield
            finally:
                stop.set()
                for thread in threads:
                    thread.join(timeout=2)
    app=FastAPI(title="Dellivery NDR Rescue",version="0.2.0",lifespan=lifespan,docs_url=None,redoc_url=None)
    app.state.service=state
    auth=HTTPBasic(auto_error=False)
    def operator(request:Request,credentials:HTTPBasicCredentials|None=Depends(auth)):
        if not ops_password:
            if enable_eval: raise HTTPException(503,"Configure OPS_PASSWORD before using the ops console")
            if request.client and request.client.host in {"127.0.0.1","::1","testclient"}: return
            raise HTTPException(503,"Configure OPS_PASSWORD before using the ops console")
        if not credentials or not secrets.compare_digest(credentials.password.encode(),ops_password.encode()) or not secrets.compare_digest(credentials.username.encode(),b"ops"):
            raise HTTPException(401,"Operations sign-in required",headers={"WWW-Authenticate":"Basic"})
    def check_eval():
        if not enable_eval: raise HTTPException(404,"Not found")
    @app.exception_handler(RequestValidationError)
    def validation_error(_request,exc): return JSONResponse({"detail":"Invalid request"},status_code=422)
    @app.exception_handler(TMSError)
    def unavailable(_request,exc): return JSONResponse({"detail":"TMS unavailable or returned an unrecognized response"},status_code=503)
    @app.exception_handler(LookupError)
    def missing(_request,exc): return JSONResponse({"detail":"Not found"},status_code=404)
    @app.exception_handler(ValueError)
    def invalid(_request,exc): return JSONResponse({"detail":"Invalid operation"},status_code=400)
    @app.get("/health")
    def health():
        state.s.one("SELECT 1 AS ok")
        return {"status":"ok","eval_enabled":enable_eval,"tms_configured":bool(default_key),"ai_configured":bool(config.MODEL_KEY) and not demo,"mode":"demo" if demo else "sandbox"}
    @app.get("/",dependencies=[Depends(operator)])
    def home(): return FileResponse(ROOT/"static/index.html")
    @app.get("/chat/{cid}")
    def chat_page(cid:str):
        if not state.s.snapshot(cid): raise HTTPException(404)
        return FileResponse(ROOT/"static/chat.html")
    app.mount("/static",StaticFiles(directory=ROOT/"static"),name="static")
    @app.post("/api/eval/conversations",dependencies=[Depends(check_eval)])
    def eval_start(body:Start):
        cid,messages=state.from_awb(body.awb,body.tms_api_key)
        return {"conversation_id":cid,"messages":[{"text":m} for m in messages]}
    @app.post("/api/eval/conversations/{cid}/messages",dependencies=[Depends(check_eval)])
    def eval_message(cid:str,body:Text):
        return {"messages":[{"text":m} for m in state.inbound(cid,body.text)]}
    @app.get("/api/customer/{cid}")
    def customer(cid:str):
        row=state.s.snapshot(cid)
        if not row: raise LookupError()
        return {"state":row["state"],"messages":state.s.messages(cid),"mode":"demo" if demo else "sandbox"}
    @app.post("/api/customer/{cid}/messages")
    def customer_message(cid:str,body:Text):
        return {"messages":[{"text":m} for m in state.inbound(cid,body.text)]}
    @app.get("/api/ops/conversations",dependencies=[Depends(operator)])
    def queue(awb:str="",status:str="",reason:str="",language:str="",brand:str=""):
        # Exclude evaluator tenants from the operational default tenant if configured.
        where=[]; args=[]
        where.append("tenant=?"); args.append(state.s.tenant(default_key) if default_key else "")
        if awb: where.append("awb LIKE ?"); args.append("%"+awb[:80]+"%")
        for k,v in (("state",status),("reason",reason),("lang",language),("brand",brand)):
            if v: where.append(k+"=?"); args.append(v)
        return state.s.all("SELECT id,awb,reason,brand,lang,state,created,updated,outcome,replied FROM conversations"+(" WHERE "+" AND ".join(where) if where else "")+" ORDER BY updated DESC LIMIT 2000",args)
    def authorized_conversation(cid):
        row=state.s.snapshot(cid)
        if not row or not default_key or row["tenant"]!=state.s.tenant(default_key): raise LookupError()
        return row
    @app.get("/api/ops/conversations/{cid}",dependencies=[Depends(operator)])
    def details(cid:str):
        row=authorized_conversation(cid)
        safe={k:row[k] for k in ("id","awb","ndr_id","reason","brand","lang","state","created","updated","outcome","resolved","replied")}
        return {"conversation":safe,"messages":state.s.messages(cid),"timeline":state.s.all("SELECT kind,detail,ts FROM timeline WHERE cid=? ORDER BY id",(cid,)),"actions":state.s.all("SELECT id,kind,status,attempts,created,updated,last_error FROM actions WHERE cid=? ORDER BY created",(cid,))}
    @app.post("/api/ops/conversations/{cid}/takeover",dependencies=[Depends(operator)])
    def takeover(cid:str):
        authorized_conversation(cid); state.takeover(cid); return {"ok":True}
    @app.post("/api/ops/conversations/{cid}/messages",dependencies=[Depends(operator)])
    def manual(cid:str,body:Manual):
        authorized_conversation(cid); return {"messages":[{"text":m} for m in state.manual(cid,body.text)]}
    @app.post("/api/ops/sync",dependencies=[Depends(operator)])
    def sync():
        if not default_key: raise HTTPException(409,"Set TMS_API_KEY first")
        if sync_guard.locked(): return {"status":"already syncing"}
        threading.Thread(target=poll,daemon=True).start(); return {"status":"sync started"}
    @app.get("/api/ops/metrics",dependencies=[Depends(operator)])
    def metrics():
        scope=" WHERE tenant=?"
        args=(state.s.tenant(default_key) if default_key else "",)
        rows=state.s.all("SELECT id,state,replied,outcome,created,resolved FROM conversations"+scope,args)
        ids={r["id"] for r in rows}; actions=[a for a in state.s.all("SELECT cid,status,kind FROM actions") if a["cid"] in ids]
        total=len(rows)
        # Contacted means an actual initial stored agent message (incl. later opted-out).
        contacted=state.s.one("SELECT COUNT(DISTINCT c.id) AS n FROM conversations c JOIN timeline t ON c.id=t.cid WHERE c.tenant=? AND t.kind='contacted'",args)["n"]
        rescued=sum(r["outcome"] in {"reattempt","address","payment-mode"} for r in rows)
        times=[(r["resolved"]-r["created"])/60 for r in rows if r["resolved"] is not None]
        return {"ingested":total,"contacted":contacted,"replied":sum(r["replied"] for r in rows),"resolved":sum(r["outcome"] in {"reattempt","address","payment-mode","rto"} for r in rows),"rescued":rescued,"rescued_pct":round(100*rescued/contacted,1) if contacted else 0,"median_minutes":round(statistics.median(times),1) if times else None,"escalated":sum(r["state"]=="HUMAN_TAKEOVER" for r in rows),"opt_outs":sum(r["state"]=="OPTED_OUT" for r in rows),"rto":sum(r["outcome"]=="rto" for r in rows),"pending_writes":sum(a["status"] in {"pending","uncertain","uncertain_suppressed","needs_review"} for a in actions),"failed_writes":sum(a["status"]=="failed" for a in actions),"sync":state.s.one("SELECT last_success,last_error FROM sync WHERE tenant=?",(state.s.tenant(default_key),)) if default_key else None}
    return app
app=create_app()
