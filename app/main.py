import asyncio
import gc
import hashlib
import hmac
import json
import logging
import secrets
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from fastapi import Depends, FastAPI, Form, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import config
from app.db import Database
from app.keywords import SOURCES
from app.parser import NewsParser
from app.summarizer import SummaryUnavailable, select_digest_articles, summarize_articles
from app.telegram import TelegramError, TelegramSender
from app.translator import ArticleTranslator

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("wardmd")
BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

db = Database(config.DATABASE_PATH)
parser = NewsParser(db)
translator = ArticleTranslator(db)
telegram = TelegramSender(db)
scheduler = AsyncIOScheduler(timezone="UTC")
parse_lock = asyncio.Lock()
comments_lock = asyncio.Lock()
digest_lock = asyncio.Lock()
background_tasks: set[asyncio.Task] = set()
parser_state = {"running": False, "mode": None, "started_at": None}
comments_state = {"running": False, "started_at": None}
login_attempts: dict[str, list[float]] = {}
action_attempts: dict[str, list[float]] = {}
ATTEMPTS_TTL_SECONDS = 600
ATTEMPTS_MAX_KEYS = 1024
DIGEST_FORMAT_VERSION = "3"


def prune_attempts(store: dict[str, list[float]], now: float) -> None:
    for key, stamps in list(store.items()):
        recent = [stamp for stamp in stamps if now - stamp < ATTEMPTS_TTL_SECONDS]
        if recent:
            store[key] = recent
        else:
            store.pop(key, None)
    if len(store) > ATTEMPTS_MAX_KEYS:
        oldest = sorted(store, key=lambda key: max(store[key]))[:len(store) - ATTEMPTS_MAX_KEYS]
        for key in oldest:
            store.pop(key, None)


def process_memory_status() -> dict:
    try:
        fields = {}
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith(("VmRSS:", "VmHWM:")):
                name, value = line.split(":", 1)
                fields[name] = round(int(value.strip().split()[0]) / 1024, 1)
        return {
            "rss_mb": fields.get("VmRSS"),
            "peak_rss_mb": fields.get("VmHWM"),
            "background_tasks": len(background_tasks),
        }
    except (FileNotFoundError, PermissionError, ValueError, IndexError):
        return {"background_tasks": len(background_tasks)}


class SummaryRequest(BaseModel):
    ids: list[int] = Field(default_factory=list, max_length=30)
    send_telegram: bool = False


class TelegramRequest(BaseModel):
    markdown: str = Field(min_length=1, max_length=60000)


def _signature(expires: str) -> str:
    return hmac.new(config.SESSION_SECRET.encode(), expires.encode(), "sha256").hexdigest()


def _make_session() -> str:
    expires = str(int(time.time()) + 30 * 86400)
    return f"{expires}.{_signature(expires)}"


def _valid_session(request: Request) -> bool:
    token = request.cookies.get("wardmd_session", "")
    try:
        expires, signature = token.split(".", 1)
        return int(expires) >= time.time() and hmac.compare_digest(signature, _signature(expires))
    except (ValueError, TypeError):
        return False


def require_user(request: Request) -> None:
    if not config.PUBLIC_ACCESS and not _valid_session(request):
        raise HTTPException(status_code=401, detail="Требуется вход")


def _client_key(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[0].strip() if forwarded else (request.client.host if request.client else "unknown")


def rate_limit(request: Request, action: str, limit: int, window_seconds: int) -> None:
    now = time.time()
    prune_attempts(action_attempts, now)
    key = f"{action}:{_client_key(request)}"
    attempts = [stamp for stamp in action_attempts.get(key, []) if now - stamp < window_seconds]
    if len(attempts) >= limit:
        raise HTTPException(status_code=429, detail="Слишком много запросов. Попробуйте немного позже.")
    attempts.append(now)
    action_attempts[key] = attempts


def source_catalog_fingerprint() -> str:
    catalog = [
        {key: item[key] for key in ("name", "url", "country", "language", "kind")}
        for item in SOURCES
    ]
    payload = {
        "collector_version": 3,
        "telegram_rss_bridge": config.TELEGRAM_RSS_BRIDGE_URL,
        "catalog": catalog,
    }
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


async def store_telegram_diagnostics() -> None:
    await asyncio.to_thread(
        db.set_setting,
        "telegram_source_diagnostics",
        json.dumps(parser.telegram_diagnostics, ensure_ascii=False),
    )
    await asyncio.to_thread(
        db.set_setting,
        "telegram_source_diagnostics_at",
        datetime.now(timezone.utc).isoformat(),
    )


async def generate_digest(
    *, send_telegram: bool, ids: list[int] | None = None,
    preferences: dict | None = None, store: bool = True,
) -> dict:
    async with digest_lock:
        if ids:
            articles = await asyncio.to_thread(db.get_articles, list(dict.fromkeys(ids)))
        elif preferences is not None:
            articles = await asyncio.to_thread(db.filtered_for_digest, preferences, config.DIGEST_ARTICLE_COUNT)
        else:
            articles = await asyncio.to_thread(db.recent_for_digest, config.DIGEST_ARTICLE_COUNT)
        articles = select_digest_articles(articles)
        if not articles:
            raise ValueError("Нет материалов по выбранным фильтрам")
        markdown = await summarize_articles(articles)
        generated_at = datetime.now(timezone.utc).isoformat()
        if store:
            await asyncio.to_thread(db.set_setting, "last_digest_markdown", markdown)
            await asyncio.to_thread(db.set_setting, "last_digest_at", generated_at)
            await asyncio.to_thread(db.set_setting, "last_digest_articles", str(len(articles)))
            await asyncio.to_thread(db.set_setting, "last_digest_format", DIGEST_FORMAT_VERSION)
            await asyncio.to_thread(db.set_setting, "last_digest_error", "")
        telegram_result = {"sent": False, "messages": 0, "error": ""}
        if send_telegram:
            try:
                telegram_result["messages"] = await telegram.send_digest(markdown)
                telegram_result["sent"] = True
            except TelegramError as exc:
                telegram_result["error"] = str(exc)
                logger.warning("Automatic Telegram digest was not sent: %s", exc)
        return {
            "markdown": markdown,
            "generated_at": generated_at,
            "telegram": telegram_result,
            "articles": len(articles),
            "article_ids": [article["id"] for article in articles],
        }


telegram.digest_handler = generate_digest


async def run_parser(mode: str) -> None:
    if parse_lock.locked():
        return
    async with parse_lock:
        parser_state.update(running=True, mode=mode, started_at=datetime.now(timezone.utc).isoformat())
        run_id = await asyncio.to_thread(db.start_run, mode)
        try:
            articles = await parser.collect(backfill=mode == "backfill")
            await store_telegram_diagnostics()
            found, inserted = await asyncio.to_thread(db.save_articles, articles)
            del articles
            gc.collect()
            translator.db = db
            translated = 0
            try:
                translated = await translator.translate_pending()
            except Exception:
                logger.exception("Translation stage failed; collected articles are preserved")
            message = f"Собрано {found}, новых {inserted}"
            if translated:
                message += f", переведено {translated}"
            digest_stale = await asyncio.to_thread(
                db.get_setting, "last_digest_format"
            ) != DIGEST_FORMAT_VERSION
            if inserted > 0 or digest_stale:
                try:
                    digest = await generate_digest(send_telegram=False)
                    message += f", дайджест из {digest['articles']} материалов готов"
                    if inserted > 0:
                        delivery = await telegram.send_automatic_digests()
                        if delivery["chats"]:
                            message += f", отправлен в {delivery['chats']} чатов Telegram"
                except Exception as exc:
                    safe_error = config.safe_ai_error(exc)
                    await asyncio.to_thread(db.set_setting, "last_digest_error", safe_error[:1000])
                    logger.exception("Automatic digest failed; collected articles are preserved")
                    message += ", дайджест временно недоступен"
            await asyncio.to_thread(db.finish_run, run_id, "success", found, inserted, message)
            await asyncio.to_thread(db.set_setting, "source_catalog_fingerprint", source_catalog_fingerprint())
            logger.info("Parser finished mode=%s found=%s inserted=%s translated=%s", mode, found, inserted, translated)
        except Exception as exc:
            logger.exception("Parser failed")
            await asyncio.to_thread(db.finish_run, run_id, "error", 0, 0, str(exc))
        finally:
            parser_state.update(running=False, mode=None, started_at=None)


async def run_comments() -> None:
    if comments_lock.locked():
        return
    async with comments_lock:
        comments_state.update(running=True, started_at=datetime.now(timezone.utc).isoformat())
        checked = 0
        saved = 0
        supported = 0
        errors = 0
        try:
            candidates = await asyncio.to_thread(db.comment_candidates, config.COMMENT_BATCH_SIZE)
            for article in candidates:
                checked += 1
                try:
                    result = await parser.collect_comments(article)
                    if result["status"] == "ok":
                        saved += await asyncio.to_thread(
                            db.save_comments, article["id"], result["comments"],
                            result["total"], config.COMMENT_LIMIT,
                        )
                        supported += 1
                    else:
                        await asyncio.to_thread(db.mark_comments, article["id"], "unsupported")
                except Exception as exc:
                    errors += 1
                    await asyncio.to_thread(db.mark_comments, article["id"], "error")
                    logger.warning("Comments failed for article %s: %s", article["id"], type(exc).__name__)
            finished_at = datetime.now(timezone.utc).isoformat()
            status = "success" if errors == 0 else "partial"
            message = f"Проверено {checked}, поддерживают комментарии {supported}, сохранено {saved}, ошибок {errors}"
            await asyncio.to_thread(db.set_setting, "last_comments_run_at", finished_at)
            await asyncio.to_thread(db.set_setting, "last_comments_run_status", status)
            await asyncio.to_thread(db.set_setting, "last_comments_run_message", message)
            logger.info("Comments finished: %s", message)
        except Exception as exc:
            logger.exception("Comments job failed")
            await asyncio.to_thread(db.set_setting, "last_comments_run_at", datetime.now(timezone.utc).isoformat())
            await asyncio.to_thread(db.set_setting, "last_comments_run_status", "error")
            await asyncio.to_thread(db.set_setting, "last_comments_run_message", type(exc).__name__)
        finally:
            comments_state.update(running=False, started_at=None)


async def resume_ai_work() -> None:
    try:
        translated = await translator.translate_pending()
        has_digest = bool(await asyncio.to_thread(db.get_setting, "last_digest_markdown"))
        digest_stale = await asyncio.to_thread(
            db.get_setting, "last_digest_format"
        ) != DIGEST_FORMAT_VERSION
        if translated > 0 or not has_digest or digest_stale:
            await generate_digest(send_telegram=False)
    except Exception as exc:
        safe_error = config.safe_ai_error(exc)
        await asyncio.to_thread(db.set_setting, "last_digest_error", safe_error[:1000])
        logger.exception("Background AI recovery failed")


def start_background_parser(mode: str) -> None:
    task = asyncio.create_task(run_parser(mode))
    background_tasks.add(task)
    task.add_done_callback(background_tasks.discard)


def start_background_comments() -> None:
    task = asyncio.create_task(run_comments())
    background_tasks.add(task)
    task.add_done_callback(background_tasks.discard)


@asynccontextmanager
async def lifespan(_: FastAPI):
    scheduler.add_job(run_parser, IntervalTrigger(hours=config.FETCH_INTERVAL_HOURS), args=["update"], id="wardmd-news-update", max_instances=1, coalesce=True, replace_existing=True)
    scheduler.add_job(run_comments, IntervalTrigger(hours=config.COMMENT_FETCH_INTERVAL_HOURS), id="wardmd-comments-update", max_instances=1, coalesce=True, replace_existing=True)
    scheduler.start()
    start_background_comments()
    if config.TELEGRAM_BOT_TOKEN:
        task = asyncio.create_task(telegram.poll_updates())
        background_tasks.add(task)
        task.add_done_callback(background_tasks.discard)
    if await asyncio.to_thread(db.is_empty):
        start_background_parser("backfill")
    else:
        catalog_changed = await asyncio.to_thread(
            db.get_setting, "source_catalog_fingerprint"
        ) != source_catalog_fingerprint()
        if catalog_changed:
            logger.info("Source catalog changed; starting catch-up update")
            start_background_parser("update")
        else:
            task = asyncio.create_task(resume_ai_work())
            background_tasks.add(task)
            task.add_done_callback(background_tasks.discard)
    yield
    scheduler.shutdown(wait=False)
    for task in list(background_tasks):
        task.cancel()
    await parser.close()
    await translator.close()


app = FastAPI(title="WardMD — PropTech радар", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: https:; connect-src 'self'; font-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    if config.COOKIE_SECURE:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.get("/healthz")
async def healthz():
    return {"status": "ok"}


def login_response(message: str = "", status_code: int = 200) -> HTMLResponse:
    content = (STATIC_DIR / "login.html").read_text(encoding="utf-8").replace("{{ERROR}}", message)
    return HTMLResponse(content, status_code=status_code)


@app.get("/login")
async def login_page(request: Request):
    if config.PUBLIC_ACCESS or _valid_session(request):
        return RedirectResponse("/", status_code=303)
    return login_response()


@app.post("/login")
async def login(request: Request, password: str = Form(...)):
    if config.PUBLIC_ACCESS:
        return RedirectResponse("/", status_code=303)
    client = _client_key(request)
    now = time.time()
    prune_attempts(login_attempts, now)
    attempts = [stamp for stamp in login_attempts.get(client, []) if now - stamp < 300]
    if len(attempts) >= 8:
        return login_response("Слишком много попыток. Подождите 5 минут.", 429)
    if not secrets.compare_digest(password, config.APP_PASSWORD):
        attempts.append(now)
        login_attempts[client] = attempts
        return login_response("Неверный пароль. Проверьте и попробуйте снова.", 401)
    login_attempts.pop(client, None)
    response = RedirectResponse("/", status_code=303)
    response.set_cookie("wardmd_session", _make_session(), max_age=30 * 86400, httponly=True, secure=config.COOKIE_SECURE, samesite="lax", path="/")
    return response


@app.post("/logout")
async def logout():
    response = RedirectResponse("/" if config.PUBLIC_ACCESS else "/login", status_code=303)
    response.delete_cookie("wardmd_session", path="/")
    return response


@app.get("/")
async def index(request: Request):
    if not config.PUBLIC_ACCESS and not _valid_session(request):
        return RedirectResponse("/login", status_code=303)
    return FileResponse(BASE_DIR / "index.html")


@app.get("/api/status", dependencies=[Depends(require_user)])
async def api_status():
    stats = await asyncio.to_thread(db.stats)
    raw_telegram_diagnostics = await asyncio.to_thread(db.get_setting, "telegram_source_diagnostics", "[]")
    try:
        telegram_diagnostics = json.loads(raw_telegram_diagnostics or "[]")
    except (TypeError, ValueError):
        telegram_diagnostics = []
    return {
        **stats,
        "running": parser_state["running"],
        "running_mode": parser_state["mode"],
        "comments": {
            "running": comments_state["running"],
            "interval_hours": config.COMMENT_FETCH_INTERVAL_HOURS,
            "last_run_at": await asyncio.to_thread(db.get_setting, "last_comments_run_at"),
            "last_run_status": await asyncio.to_thread(db.get_setting, "last_comments_run_status"),
            "last_run_message": await asyncio.to_thread(db.get_setting, "last_comments_run_message"),
        },
        "process": process_memory_status(),
        "public_access": config.PUBLIC_ACCESS,
        "archive_start": config.ARCHIVE_START.isoformat(),
        "ai_configured": bool(config.MOONSHOT_API_KEY),
        "translation_provider": "free_google_local",
        "translation_local_ready": translator.local_ready,
        "proxy_configured": bool(config.telegram_proxy_urls()),
        "proxy_channels": len(config.telegram_proxy_urls()),
        "configured_sources": {
            "all": len(SOURCES),
            "russia": sum(item["scope"] == "russia" for item in SOURCES),
            "international": sum(item["scope"] == "international" for item in SOURCES),
        },
        "telegram": await telegram.status(),
        "telegram_source_diagnostics": telegram_diagnostics,
        "telegram_source_diagnostics_at": await asyncio.to_thread(
            db.get_setting, "telegram_source_diagnostics_at"
        ),
        "digest_at": await asyncio.to_thread(db.get_setting, "last_digest_at"),
        "digest_error": await asyncio.to_thread(db.get_setting, "last_digest_error"),
        "site_url": config.WARDMD_URL,
    }


@app.get("/api/sources", dependencies=[Depends(require_user)])
async def api_sources():
    stats = await asyncio.to_thread(db.stats)
    counts = {item["source"]: item["count"] for item in stats["sources"]}
    kind_labels = {"rss": "RSS", "auto": "Сайт / RSS", "tilda_feed": "Tilda Feed", "telegram": "Telegram"}
    return {
        "items": [
            {
                **item,
                "count": counts.get(item["name"], 0),
                "kind_label": kind_labels.get(item["kind"], item["kind"]),
            }
            for item in SOURCES
        ],
        "total": len(SOURCES),
    }


@app.get("/api/articles", dependencies=[Depends(require_user)])
async def api_articles(
    period: str = "year",
    scope: str = "all",
    month: str | None = None,
    content_type: list[str] = Query(default=[]),
    source: list[str] = Query(default=[]),
    exclude_source: list[str] = Query(default=[]),
    tag: list[str] = Query(default=[]),
    q: str = "",
    favorite_ids: str = "",
    page: int = Query(1, ge=1),
):
    if scope not in {"all", "russia", "international"}:
        raise HTTPException(400, "Неверная география ленты")
    now = datetime.now(timezone.utc)
    from_date = config.ARCHIVE_START.isoformat()
    to_date = None
    if period == "today":
        from_date = datetime(now.year, now.month, now.day, tzinfo=timezone.utc).isoformat()
    elif period == "week":
        from_date = (now - timedelta(days=7)).isoformat()
    elif period == "month" and month:
        try:
            start = datetime.strptime(month, "%Y-%m").replace(tzinfo=timezone.utc)
        except ValueError as exc:
            raise HTTPException(400, "Неверный месяц") from exc
        from_date = start.isoformat()
        to_date = datetime(start.year + (start.month == 12), 1 if start.month == 12 else start.month + 1, 1, tzinfo=timezone.utc).isoformat()
    ids = None
    if favorite_ids:
        try:
            ids = list(dict.fromkeys(int(value) for value in favorite_ids.split(",") if value.strip()))[:500]
        except ValueError as exc:
            raise HTTPException(400, "Неверный список избранного") from exc
    content_types = list(dict.fromkeys(value for value in content_type if value in {"industry", "ux", "hobby"}))
    sources = list(dict.fromkeys(value.strip()[:200] for value in source if value.strip()))[:100]
    excluded_sources = list(dict.fromkeys(value.strip()[:200] for value in exclude_source if value.strip()))[:100]
    tags = list(dict.fromkeys(value.strip()[:100] for value in tag if value.strip()))[:30]
    result = await asyncio.to_thread(db.list_articles, {"from_date": from_date, "to_date": to_date, "scope": scope, "content_type": content_types, "source": sources, "exclude_source": excluded_sources, "tag": tags, "q": q[:200], "page": page, "ids": ids})
    return result


@app.get("/api/articles/{article_id}/comments", dependencies=[Depends(require_user)])
async def api_article_comments(article_id: int):
    result = await asyncio.to_thread(db.list_comments, article_id, config.COMMENT_LIMIT)
    if result is None:
        raise HTTPException(404, "Материал не найден")
    return result


@app.post("/api/refresh", dependencies=[Depends(require_user)])
async def api_refresh(request: Request):
    rate_limit(request, "refresh", 1, 60)
    if parse_lock.locked():
        raise HTTPException(409, "Сбор уже выполняется")
    mode = "backfill" if await asyncio.to_thread(db.is_empty) else "update"
    start_background_parser(mode)
    return JSONResponse({"started": True, "mode": mode}, status_code=202)


@app.get("/api/digest", dependencies=[Depends(require_user)])
async def api_digest():
    markdown = await asyncio.to_thread(db.get_setting, "last_digest_markdown")
    if not markdown:
        raise HTTPException(404, "Дайджест ещё не сформирован")
    generated_at = await asyncio.to_thread(db.get_setting, "last_digest_at")
    articles = int(await asyncio.to_thread(db.get_setting, "last_digest_articles", "0") or 0)
    return {"markdown": markdown, "generated_at": generated_at, "articles": articles}


@app.post("/api/summarize", dependencies=[Depends(require_user)])
async def api_summarize(request: Request, payload: SummaryRequest):
    rate_limit(request, "summarize", 5, 600)
    try:
        return await generate_digest(send_telegram=payload.send_telegram, ids=payload.ids)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    except SummaryUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc


@app.post("/api/telegram/send", dependencies=[Depends(require_user)])
async def api_telegram_send(request: Request, payload: TelegramRequest):
    rate_limit(request, "telegram", 5, 600)
    try:
        messages = await telegram.send_digest(payload.markdown)
    except TelegramError as exc:
        raise HTTPException(503, str(exc)) from exc
    return {"sent": True, "messages": messages}


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException):
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers or {})
