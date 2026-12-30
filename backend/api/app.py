"""FastAPI app factory, plus the request rules every route shares.

- JSON bodies are capped (413); multipart uploads to /uploads keep their own cap.
- A JSON body that holds any string that is not valid UTF-8 text (a lone
  surrogate, as a \\uXXXX escape or as raw bytes, in a value or a key, at any
  depth) is rejected with 422 before any route, service, store or LLM sees it.
- 422 responses list {loc, msg, type} only: never the offending input, so a
  deeply nested or unencodable body cannot turn the error into a 500.
"""
import json
import os
import tempfile

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from backend.api.drafting_routes import build_drafting_router
from backend.api.routes import build_router
from backend.llm.base import LlmClient
from backend.llm.offline import offline_client
from backend.services.drafting import DraftingService
from backend.services.retrieval import index_rfps
from backend.store import InMemoryStore, Store
from backend.vector import HashEmbedder, MemoryVectorStore

DEFAULT_MAX_UPLOAD_BYTES = 25 * 1024 * 1024
DEFAULT_MAX_JSON_BYTES = 6 * 1024 * 1024
UPLOAD_PATH = "/uploads"   # the only multipart route; it enforces max_upload_bytes itself
MAX_ERRORS = 50            # a 422 lists at most this many problems
LOC_MAX = 32               # ... each located by at most this many path parts
TEXT_MAX = 300             # ... with at most this many characters per string


def _mock_service(store: Store, llm: LlmClient | None = None) -> DraftingService:
    """Offline drafting service over the store, with the final RFPs indexed."""
    embedder, vstore = HashEmbedder(), MemoryVectorStore()
    index_rfps(store, embedder, vstore)
    return DraftingService(store, llm if llm is not None else offline_client(), embedder, vstore)


def _safe_text(s: str) -> str:
    """Short, always UTF-8-encodable text for an error response."""
    s = s if len(s) <= TEXT_MAX else s[:TEXT_MAX - 1] + "\u2026"
    return s.encode("utf-8", "replace").decode("utf-8")


def _safe_loc_part(part):
    if isinstance(part, bool) or not isinstance(part, (int, str)):
        return _safe_text(str(part))
    return part if isinstance(part, int) else _safe_text(part)


def _error_list(errors) -> list[dict]:
    out = []
    for e in list(errors)[:MAX_ERRORS]:
        loc = e.get("loc", ()) if isinstance(e, dict) else ()
        out.append({
            "loc": [_safe_loc_part(p) for p in list(loc)[:LOC_MAX]],
            "msg": _safe_text(str(e.get("msg", "Invalid value"))) if isinstance(e, dict) else "Invalid value",
            "type": _safe_text(str(e.get("type", "value_error"))) if isinstance(e, dict) else "value_error",
        })
    return out


async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    # FastAPI's default handler echoes `input`, which can be huge, nested past the
    # recursion limit, or unencodable (a lone surrogate): all of those were 500s.
    return JSONResponse(status_code=422, content={"detail": _error_list(exc.errors())})


def _unencodable_string_loc(value) -> list | None:
    """loc (["body", ...]) of the first str (value or key) that is not valid UTF-8, else None.

    Iterative, so a body nested as deep as the JSON parser allows cannot exhaust the stack.
    """
    stack = [(value, None)]  # (value, parent path node); a node is (parent node, key)
    while stack:
        v, node = stack.pop()
        if isinstance(v, str):
            try:
                v.encode("utf-8")
            except UnicodeEncodeError:
                parts = []
                while node is not None:
                    node, key = node
                    parts.append(key)
                return ["body", *reversed(parts)]
        elif isinstance(v, dict):
            for k, item in v.items():
                stack.append((k, node))
                stack.append((item, (node, k)))
        elif isinstance(v, list):
            stack.extend((item, (node, i)) for i, item in enumerate(v))
    return None


class _JsonBodyRules:
    """ASGI middleware: body size cap and UTF-8-only JSON text, before any route runs."""

    def __init__(self, app, max_json_bytes: int) -> None:
        self.app, self.max_bytes = app, max_json_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or self._is_upload(scope):
            await self.app(scope, receive, send)
            return
        too_big = JSONResponse(status_code=413, content={
            "detail": f"Request body exceeds the limit of {self.max_bytes} bytes"})
        declared = dict(scope.get("headers") or []).get(b"content-length", b"")
        if declared.strip().isdigit() and int(declared) > self.max_bytes:
            await too_big(scope, receive, send)
            return
        chunks, size = [], 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > self.max_bytes:
                await too_big(scope, receive, send)
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        body = b"".join(chunks)
        if body:
            try:
                parsed = json.loads(body)  # the same decoding the routes use (surrogatepass)
            except (ValueError, RecursionError):
                parsed = None  # not JSON: the route reports it (400/422) without our help
            loc = _unencodable_string_loc(parsed)
            if loc is not None:
                await JSONResponse(status_code=422, content={"detail": _error_list([{
                    "loc": loc, "type": "string_unicode",
                    "msg": "Text must be valid UTF-8 (it contains a lone surrogate)"}])})(scope, receive, send)
                return
        replayed = False

        async def replay():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)

    @staticmethod
    def _is_upload(scope) -> bool:
        ctype = dict(scope.get("headers") or []).get(b"content-type", b"").lower()
        return (scope.get("method") == "POST" and scope.get("path") == UPLOAD_PATH
                and ctype.startswith(b"multipart/form-data"))


def create_app(store: Store | None = None, upload_dir: str | None = None,
               max_upload_bytes: int = DEFAULT_MAX_UPLOAD_BYTES,
               service: DraftingService | None = None,
               max_json_bytes: int = DEFAULT_MAX_JSON_BYTES, *, llm: LlmClient | None = None) -> FastAPI:
    if service is not None and llm is not None:
        raise ValueError("Pass either service or llm")
    if service is not None:
        if store is None:
            store = service.store
        elif service.store is not store:
            raise ValueError("service must use the same store as the app")
    store = store if store is not None else InMemoryStore()
    service = service if service is not None else _mock_service(store, llm)
    # Uploads live outside any web root; default to a private temp subdir.
    upload_dir = upload_dir or os.path.join(tempfile.gettempdir(), "rfp_uploads")
    app = FastAPI(title="RFP Assistant")
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_middleware(_JsonBodyRules, max_json_bytes=max_json_bytes)
    app.include_router(build_router(store, upload_dir, max_upload_bytes))
    app.include_router(build_drafting_router(store, service))
    return app
