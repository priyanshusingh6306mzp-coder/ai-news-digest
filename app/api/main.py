from collections.abc import Sequence
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from app.config import DB_PATH
from app.connectors.base import Connector
from app.llm.base import LLMClient
from app.pipeline.run import run_digest
from app.storage.db import DigestStore

SECTIONS = [
    ("fundraising", "Fundraising"),
    ("talent_move", "Talent Moves"),
    ("hiring", "Startups Hiring"),
    ("spotlight", "Company Spotlight"),
]

_TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


class RunRequest(BaseModel):
    live: bool = False
    limit: int | None = None


def _get_store(request: Request) -> DigestStore:
    store = getattr(request.app.state, "store", None)
    if store is None:
        # Lazily create the default DB store so importing this module never creates data/digest.db.
        store = DigestStore(DB_PATH)
        request.app.state.store = store
    return store


def create_app(
    store: DigestStore | None = None,
    connectors: Sequence[Connector] | None = None,
    llm_client: LLMClient | None = None,
) -> FastAPI:
    app = FastAPI(title="AI News Digest")
    app.state.store = store
    app.state.connectors = connectors
    app.state.llm_client = llm_client

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request) -> HTMLResponse:
        edition = _get_store(request).get_latest_run()
        return _TEMPLATES.TemplateResponse(
            request=request,
            name="digest.html",
            context={"edition": edition, "sections": SECTIONS},
        )

    @app.get("/api/digest/latest")
    def get_latest_digest(request: Request) -> dict:
        edition = _get_store(request).get_latest_run()
        if edition is None:
            raise HTTPException(status_code=404, detail="No digest edition found")
        return jsonable_encoder(edition)

    @app.get("/api/runs")
    def list_runs(request: Request, limit: int = 10) -> list[dict]:
        return jsonable_encoder(_get_store(request).list_runs(limit=limit))

    @app.post("/api/runs")
    def trigger_run(
        request: Request,
        live: bool = False,
        limit: int | None = None,
        body: RunRequest | None = Body(default=None),
    ) -> dict:
        use_live = body.live if body is not None else live
        run_limit = body.limit if (body is not None and body.limit is not None) else limit
        saved = run_digest(
            _get_store(request),
            connectors=getattr(request.app.state, "connectors", None),
            llm_client=getattr(request.app.state, "llm_client", None),
            use_live_llm=use_live,
            limit=run_limit,
        )
        summary = {
            "run_id": saved["run_id"],
            "created_at": saved["created_at"],
            "status": saved["status"],
            "stats": saved["stats"],
        }
        return jsonable_encoder(summary)

    return app


app = create_app()
