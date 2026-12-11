from collections.abc import Sequence
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

import app.config as config
from app.connectors.base import Connector
from app.digest import render_json, render_markdown, write_edition_files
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
        store = DigestStore(config.DB_PATH)
        request.app.state.store = store
    return store


def create_app(
    store: DigestStore | None = None,
    connectors: Sequence[Connector] | None = None,
    llm_client: LLMClient | None = None,
    edition_dir: Path | str = Path("data"),
) -> FastAPI:
    app = FastAPI(title="AI News Digest")
    app.state.store = store
    app.state.connectors = connectors
    app.state.llm_client = llm_client
    app.state.edition_dir = Path(edition_dir)

    def _run_and_summarize(
        request: Request, live: bool, limit: int | None, body: RunRequest | None, write_files: bool,
    ) -> dict:
        use_live = body.live if body is not None else live
        raw_limit = body.limit if (body is not None and body.limit is not None) else limit
        # Treat 0, negative, or None as "no limit"; cap uncapped live API requests to avoid long runs.
        run_limit = raw_limit if (raw_limit is not None and raw_limit > 0) else None
        if use_live and run_limit is None:
            run_limit = config.LIVE_API_DEFAULT_LIMIT
        if use_live and not config.LLM_API_KEY:
            raise HTTPException(status_code=400, detail="LLM_API_KEY is required when live=true.")
        saved = run_digest(
            _get_store(request),
            connectors=getattr(request.app.state, "connectors", None),
            llm_client=getattr(request.app.state, "llm_client", None),
            use_live_llm=use_live,
            limit=run_limit,
        )
        if write_files:
            write_edition_files(saved, request.app.state.edition_dir)
        return jsonable_encoder({
            "run_id": saved["run_id"],
            "created_at": saved["created_at"],
            "status": saved["status"],
            "mode": saved["mode"],
            "model": saved["model"],
            "stop_reason": saved["stop_reason"],
            "extraction_failures": saved["extraction_failures"],
            "clusters_skipped": saved["clusters_skipped"],
            "stats": saved["stats"],
        })

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request) -> HTMLResponse:
        edition = _get_store(request).get_latest_run()
        return _TEMPLATES.TemplateResponse(
            request=request,
            name="digest.html",
            context={"edition": edition, "sections": SECTIONS},
        )

    @app.get("/editions/latest")
    def get_latest_edition(request: Request) -> dict:
        edition = _get_store(request).get_latest_run()
        if edition is None:
            raise HTTPException(status_code=404, detail="No digest edition found")
        return jsonable_encoder(render_json(edition))

    @app.get("/editions/latest.md")
    def get_latest_edition_markdown(request: Request) -> Response:
        edition = _get_store(request).get_latest_run()
        if edition is None:
            raise HTTPException(status_code=404, detail="No digest edition found")
        return Response(content=render_markdown(edition), media_type="text/markdown")

    @app.post("/editions/generate")
    def generate_edition(
        request: Request,
        live: bool = False,
        limit: int | None = None,
        body: RunRequest | None = Body(default=None),
    ) -> dict:
        return _run_and_summarize(request, live, limit, body, write_files=True)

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
        return _run_and_summarize(request, live, limit, body, write_files=False)

    return app


app = create_app()
