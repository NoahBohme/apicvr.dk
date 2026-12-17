"""FastAPI application entrypoint for apicvr.dk."""
import os
import secrets
import time
from typing import List, Optional

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.routing import NoMatchFound

from apis.models import (
    Company,
    CompanyFuzzy,
    CompanyRelations,
    not_found_responses,
    upstream_error_responses,
)
from apis.searchcvr import (
    get_company_relations,
    search_cvr_api,
    search_cvr_by_address,
    search_cvr_by_email,
    search_cvr_by_email_domain,
    search_cvr_by_fuzzy_name,
    search_cvr_by_name,
    search_cvr_by_phone,
    search_cvr_combined,
)
from app.modules.kapitalsog import show_capital_result
from app.modules import api_reference, guides
from app.modules import konkurskarantaene, konkurskarantaene_web
from app.modules.homepage_content import CONTENT as HOMEPAGE_CONTENT, ENDPOINTS as HOMEPAGE_ENDPOINTS
from app.modules.site_ui import UI
from app.modules.stats import get_domain_requests, get_public_stats, get_stats, init_db, log_request


init_db()

# Public origin for canonical/hreflang/OG URLs. Behind the proxy the app
# sees plain http, so request.base_url can't be trusted for SEO tags.
SITE_URL = os.getenv("SITE_URL", "https://apicvr.dk").rstrip("/")
STATIC_DIR = os.path.join("frontend", "static")

security = HTTPBasic()


def verify_stats_auth(credentials: HTTPBasicCredentials = Depends(security)):
    stats_password = os.getenv("STATS_PASSWORD", "")
    if not stats_password:
        raise HTTPException(status_code=503, detail="STATS_PASSWORD not configured")
    if not secrets.compare_digest(
        credentials.password.encode("utf-8"),
        stats_password.encode("utf-8"),
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect password",
            headers={"WWW-Authenticate": "Basic"},
        )


class RequestLogMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        start = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - start) * 1000
        forwarded_for = request.headers.get("x-forwarded-for")
        ip = (
            forwarded_for.split(",")[0].strip()
            if forwarded_for
            else (request.client.host if request.client else None)
        )
        raw_referer = request.headers.get("referer") or request.headers.get("referrer")
        referer = raw_referer[:500] if raw_referer else None
        # Only queues the row (a background thread writes batches), so the
        # response never waits on, or fails because of, the stats DB.
        try:
            log_request(
                request.method,
                request.url.path,
                response.status_code,
                elapsed_ms,
                ip=ip,
                referer=referer,
                origin=request.headers.get("origin"),
            )
        except Exception:
            pass
        return response


_API_DESCRIPTION = """
Free & open-source JSON API for the Danish company register (CVR).

Every endpoint proxies **distribution.virk.dk** (ERST's official
distribution API), does the hard work of navigating its nested schema,
and returns a clean, stable shape.

### Quickstart

```bash
curl https://apicvr.dk/api/v1/41013583
```

### What you can do

* **Look up a company by CVR** — full profile, production units,
  current *direktion*, *fully-liable participants*, and *legal owners*.
* **Search** by name (prefix or fuzzy), email, email domain, phone,
  or street address.
* **Konkurskarantæner** — list, search and look up the running bankruptcy
  quarantines under `/api/v1/konkurskarantaene`.
* **Just the leadership** — hit `/api/v1/{cvr}/direktion-og-ansvarlig`
  for a slim response with only the people/entities that matter.

### Auth

None. Rate limits apply — please be nice. If you're building something
that needs sustained heavy traffic, drop a line: noah@noahbohme.com.

### Source & issues

<https://github.com/NoahBohme/apicvr.dk>
"""


_TAGS_METADATA = [
    {
        "name": "Companies",
        "description": "Look up a single company by CVR-number.",
    },
    {
        "name": "Relations",
        "description": "Current *direktion*, fully-liable participants, and legal owners.",
    },
    {
        "name": "Search",
        "description": "Find companies by name, email, phone, or address.",
    },
    {
        "name": "Konkurskarantæne",
        "description": "Running bankruptcy quarantines from ERST's register, synced daily.",
    },
]


app = FastAPI(
    title="APICVR.dk",
    description=_API_DESCRIPTION,
    version="1.0",
    openapi_tags=_TAGS_METADATA,
    contact={
        "name": "Noah Böhme Rasmussen",
        "url": "https://noahbohme.com",
        "email": "noah@noahbohme.com",
    },
    license_info={
        "name": "MIT License",
        "url": "https://raw.githubusercontent.com/NoahBohme/apicvr.dk/master/LICENSE",
    },
)

templates = Jinja2Templates(directory="frontend/templates")


def _format_number(value, lang="da"):
    return f"{value:,}".replace(",", "." if lang == "da" else ",")


templates.env.filters["num"] = _format_number


def _localize(value):
    """Swap the {site} placeholder in guide content for the public origin."""
    if isinstance(value, str):
        return value.replace("{site}", SITE_URL)
    if isinstance(value, (list, tuple)):
        return type(value)(_localize(v) for v in value)
    if isinstance(value, dict):
        return {k: _localize(v) for k, v in value.items()}
    return value


GUIDE_PAGES = [_localize(page) for page in guides.PAGES]
GUIDES_BY_ID = {page["id"]: page for page in GUIDE_PAGES}
GUIDES_BY_SLUG = {
    lang: {page["slug"][lang]: page for page in GUIDE_PAGES} for lang in ("da", "en")
}
GUIDES_UPDATED = "2026-10-28"


def guide_url(page: dict, lang: str) -> str:
    if "path" in page:
        return page["path"][lang]
    prefix = "/guides/" if lang == "da" else "/en/guides/"
    return prefix + page["slug"][lang]


templates.env.globals.update(
    guide_pages=GUIDE_PAGES,
    guide_families=guides.FAMILIES,
    guide_url=guide_url,
    guides_updated=GUIDES_UPDATED,
)

app.add_middleware(RequestLogMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- Helpers ---------------------------------------------------------------

_ERROR_STATUS = {
    "NOT_FOUND": 404,
    "INVALID_CVR": 400,
    "HTTP_ERROR": 502,
    "INVALID_RESPONSE": 502,
    "TRANSPORT_ERROR": 502,
}


def _unwrap(result):
    """Convert an error-dict from apis.searchcvr to an HTTPException; else pass through."""
    if isinstance(result, dict) and result.get("error"):
        code = result.get("error", "HTTP_ERROR")
        status_code = _ERROR_STATUS.get(code, 502)
        raise HTTPException(status_code=status_code, detail=result)
    return result


def _tag(result, key: str = "vat"):
    """Add the ``konkurskarantaene`` field to a company dict or list of them."""
    result = _unwrap(result)
    for company in result if isinstance(result, list) else [result]:
        company["konkurskarantaene"] = konkurskarantaene_web.company_tag(company.get(key))
    return result


def _base_context(request: Request) -> dict:
    base_url = str(request.base_url).rstrip("/")
    try:
        docs_url = request.url_for("swagger_ui_html")
    except NoMatchFound:
        docs_url = f"{base_url}/docs"
    return {"request": request, "base_url": base_url, "docs_url": docs_url, "swagger_url": docs_url, "site_url": SITE_URL}


# --- Homepages -------------------------------------------------------------

@app.get("/", include_in_schema=False)
async def home_da(request: Request):
    return await _render_homepage(request, "da")


@app.get("/en/", include_in_schema=False)
async def home_en(request: Request):
    return await _render_homepage(request, "en")


async def _render_homepage(request: Request, lang: str):
    context = _base_context(request)
    context.update(
        lang=lang,
        ui=UI[lang],
        alt_urls={"da": "/", "en": "/en/"},
        t=HOMEPAGE_CONTENT[lang],
        endpoints=HOMEPAGE_ENDPOINTS,
        stats=await run_in_threadpool(get_public_stats),
        docs_url=api_reference.PATHS[lang],
    )
    return templates.TemplateResponse("/homepage.html", context)


def _site_context(request: Request, lang: str, alt_urls: dict) -> dict:
    context = _base_context(request)
    context.update(lang=lang, ui=UI[lang], alt_urls=alt_urls, docs_url=api_reference.PATHS[lang])
    return context


# --- Guides (SEO content) --------------------------------------------------

@app.get("/guides/", include_in_schema=False)
async def guides_index_da(request: Request):
    return _render_guides_index(request, "da")


@app.get("/en/guides/", include_in_schema=False)
async def guides_index_en(request: Request):
    return _render_guides_index(request, "en")


@app.get("/guides/{slug}", include_in_schema=False)
async def guide_da(request: Request, slug: str):
    return _render_guide(request, "da", slug)


@app.get("/en/guides/{slug}", include_in_schema=False)
async def guide_en(request: Request, slug: str):
    return _render_guide(request, "en", slug)


def _render_guides_index(request: Request, lang: str):
    context = _site_context(request, lang, {"da": "/guides/", "en": "/en/guides/"})
    seo = UI[lang]
    context["seo"] = {"title": seo["hub_title"], "description": seo["hub_description"], "h1": seo["hub_h1"]}
    return templates.TemplateResponse("/guides_index.html", context)


def _render_guide(request: Request, lang: str, slug: str):
    page = GUIDES_BY_SLUG[lang].get(slug)
    if page is None:
        raise HTTPException(status_code=404, detail="Guide not found")
    if "path" in page and request.url.path != page["path"][lang]:
        return RedirectResponse(page["path"][lang], status_code=301)
    content = page[lang]
    context = _site_context(request, lang, {"da": guide_url(page, "da"), "en": guide_url(page, "en")})
    context.update(
        page=page,
        c=content,
        seo={"title": content["title"], "description": content["description"], "h1": content["h1"], "og_type": "article"},
        related=[GUIDES_BY_ID[rid] for rid in page.get("related", [])],
    )
    return templates.TemplateResponse("/guide.html", context)


# --- Pricing ---------------------------------------------------------------

@app.get("/priser", include_in_schema=False)
async def pricing_da(request: Request):
    return _render_guide(request, "da", "priser")


@app.get("/en/pricing", include_in_schema=False)
async def pricing_en(request: Request):
    return _render_guide(request, "en", "pricing")


# --- API reference (crawlable counterpart to /docs) ------------------------

@app.get("/api-dokumentation/", include_in_schema=False)
async def api_reference_da(request: Request):
    return _render_api_reference(request, "da")


@app.get("/en/api-reference/", include_in_schema=False)
async def api_reference_en(request: Request):
    return _render_api_reference(request, "en")


@app.get("/en/docs", include_in_schema=False)
async def en_docs_redirect():
    return RedirectResponse(api_reference.PATHS["en"], status_code=301)


def _schema_type(prop: dict) -> str:
    """Human-readable type for an OpenAPI property (pydantic v1 and v2 shapes)."""
    if "$ref" in prop:
        return prop["$ref"].rsplit("/", 1)[-1]
    if "anyOf" in prop:
        types = [_schema_type(p) for p in prop["anyOf"] if p.get("type") != "null"]
        return " | ".join(types) or "any"
    if prop.get("type") == "array":
        return _schema_type(prop.get("items", {})) + "[]"
    return prop.get("type", "any")


_REFERENCE_CACHE: dict = {}


def _reference_data(lang: str) -> dict:
    if lang in _REFERENCE_CACHE:
        return _REFERENCE_CACHE[lang]
    spec = app.openapi()
    company_props = spec["components"]["schemas"]["Company"]["properties"]
    endpoints = []
    for ep in api_reference.ENDPOINTS:
        op = spec["paths"][ep["path"]]["get"]
        params = [
            {
                "name": p["name"],
                "in": p["in"],
                "required": p.get("required", False),
                "type": _schema_type(p.get("schema", {})),
                "desc": api_reference.PARAMS.get(p["name"], {}).get(lang, ""),
            }
            for p in op.get("parameters", [])
        ]
        endpoints.append({**ep, **ep[lang], "params": params})
    fields = [
        {"name": name, "type": _schema_type(company_props.get(name, {})), "desc": da if lang == "da" else en}
        for name, da, en in api_reference.COMPANY_FIELDS
    ]
    _REFERENCE_CACHE[lang] = {"endpoints": endpoints, "fields": fields}
    return _REFERENCE_CACHE[lang]


def _render_api_reference(request: Request, lang: str):
    context = _site_context(request, lang, api_reference.PATHS)
    text = api_reference.TEXT[lang]
    context.update(
        r=text,
        seo={"title": text["title"], "description": text["description"], "h1": text["h1"], "og_type": "article"},
        errors=[(status, code, da if lang == "da" else en) for status, code, da, en in api_reference.ERRORS],
        **_reference_data(lang),
    )
    return templates.TemplateResponse("/api_reference.html", context)


# --- Konkurskarantæne ------------------------------------------------------

app.include_router(konkurskarantaene_web.page_router(templates, _site_context))


@app.on_event("startup")
def _start_register_sync():
    konkurskarantaene.start_scheduler()


# --- Search UI -------------------------------------------------------------

@app.get("/da/search/", include_in_schema=False)
async def search_ui_da(request: Request):
    return templates.TemplateResponse("/sogning.html", {"request": request})


# --- Company detail pages --------------------------------------------------

@app.get("/da/virksomhed/{cvrNumber}", include_in_schema=False)
async def company_page_da(request: Request, cvrNumber: str):
    return _company_page(request, "/virksomhed.html", cvrNumber, "da")


@app.get("/en/company/{cvrNumber}", include_in_schema=False)
async def company_page_en(request: Request, cvrNumber: str):
    return _company_page(request, "/virksomhed_en.html", cvrNumber, "en")


_PERSONAL_FORMS = ("enkeltmand", "personlig")


def _company_indexable(info: dict, quarantine) -> bool:
    """
    Whether a company page may be indexed.

    Pages that name natural persons stay noindex: sole proprietorships (the
    company *is* the person), advertising-protected companies, and companies
    tied to a bankruptcy quarantine. Management and owners are never in the
    indexable HTML; they are loaded from /api/, which robots.txt blocks.
    """
    if info.get("error") or info.get("protected") or quarantine:
        return False
    form = (info.get("companydesc") or "").lower()
    return not any(word in form for word in _PERSONAL_FORMS)


def _company_page(request: Request, template: str, cvr_number: str, lang: str):
    info = _lookup_for_template(cvr_number, lang=lang)
    matches = None if info.get("error") else konkurskarantaene_web.company_tag(info.get("vat"))
    indexable = _company_indexable(info, matches)
    headers = {} if indexable else {"X-Robots-Tag": "noindex"}
    if matches:
        headers["Cache-Control"] = "no-store"
    status = 200
    if info.get("error"):
        status = info.get("status") if info.get("status") in (400, 404, 429, 502, 503) else 502
    context = {"request": request, "cvrNumber": cvr_number, "info": info, "karantaene": matches, "indexable": indexable}
    if indexable:
        vat = info["vat"]
        context["alt_da"] = f"{SITE_URL}/da/virksomhed/{vat}"
        context["alt_en"] = f"{SITE_URL}/en/company/{vat}"
    return templates.TemplateResponse(template, context, status_code=status, headers=headers or None)


def _lookup_for_template(cvr_number: str, *, lang: str) -> dict:
    try:
        cvr_int = int(cvr_number)
    except ValueError:
        return {
            "error": "INVALID_CVR",
            "status": 400,
            "message": (
                "CVR-nummer skal bestå af 8 cifre." if lang == "da"
                else "CVR number must consist of 8 digits."
            ),
        }
    return search_cvr_api(cvr_int)


# --- Public JSON API -------------------------------------------------------
# Order matters: specific /api/v1/search* routes MUST come before the
# catch-all /api/v1/{cvrNumber} so "search" isn't parsed as an int CVR.

@app.get(
    "/api/v1/search",
    tags=["Search"],
    summary="Combined search by name and/or CVR",
    response_model=List[Company],
    responses=upstream_error_responses(),
)
def api_search(
    name: Optional[str] = None,
    cvr: Optional[int] = None,
    limit: int = 100,
):
    """
    Search by name (prefix), CVR number, or both. At least one is required.

    Returns a list of matching companies with the same shape as
    `GET /api/v1/{cvrNumber}` (minus production units and relations, which
    are only expanded for single-company lookups).
    """
    if not name and cvr is None:
        raise HTTPException(
            status_code=400,
            detail={"error": "MISSING_QUERY", "message": "At least one of 'name' or 'cvr' must be provided."},
        )
    return _tag(search_cvr_combined(name=name, cvr=cvr, limit=limit))


@app.get(
    "/api/v1/search/address",
    tags=["Search"],
    summary="Search by street address",
    response_model=List[Company],
    responses=upstream_error_responses(),
)
def api_search_by_address(address: str, postal_code: Optional[str] = None, limit: int = 100):
    """
    Find companies at a street address.

    The search runs three stages in order and returns the first non-empty
    result: exact `adressebetegnelse` match → structured street/number
    match → fuzzy multi-field match. Pass `postal_code` to narrow the
    search to a single postal district.
    """
    return _tag(search_cvr_by_address(address, postal_code, limit=limit))


@app.get(
    "/api/v1/search/company/{companyName}",
    tags=["Search"],
    summary="Prefix-match on company name",
    response_model=List[Company],
    responses=upstream_error_responses(),
)
def api_search_by_name(companyName: str, limit: int = 100):
    """Prefix-match on the current company name (`nyesteNavn`)."""
    return _tag(search_cvr_by_name(companyName, limit=limit))


@app.get(
    "/api/v1/search/fuzzy/{companyName}",
    tags=["Search"],
    summary="Fuzzy-match on company name",
    response_model=List[CompanyFuzzy],
    responses=upstream_error_responses(),
)
def api_search_fuzzy(companyName: str, limit: int = 100):
    """
    Fuzzy-match on the current company name.

    Returns a slimmer shape than the other search endpoints — useful for
    autocompletion and typo tolerance.
    """
    return _tag(search_cvr_by_fuzzy_name(companyName, limit=limit), "cvr_number")


@app.get(
    "/api/v1/search/email/{email}",
    tags=["Search"],
    summary="Search by registered email",
    response_model=List[Company],
    responses=upstream_error_responses(),
)
def api_search_by_email(email: str, limit: int = 100):
    """Find companies with the given email on their public CVR record."""
    return _tag(search_cvr_by_email(email, limit=limit))


@app.get(
    "/api/v1/search/email-domain/{domain}",
    tags=["Search"],
    summary="Search by email domain",
    response_model=List[Company],
    responses=upstream_error_responses(),
)
def api_search_by_email_domain(domain: str, limit: int = 100):
    """Find companies whose registered email is on the given domain."""
    return _tag(search_cvr_by_email_domain(domain, limit=limit))


@app.get(
    "/api/v1/search/phone/{phone}",
    tags=["Search"],
    summary="Search by registered phone number",
    response_model=List[Company],
    responses=upstream_error_responses(),
)
def api_search_by_phone(phone: str, limit: int = 100):
    """Find companies with the given phone number on their public CVR record."""
    return _tag(search_cvr_by_phone(phone, limit=limit))


# Must be registered before the /api/v1/{cvrNumber} catch-all.
app.include_router(konkurskarantaene_web.api_router)
app.include_router(konkurskarantaene_web.company_router)


# --- Legacy aliases (kept for backwards compatibility, hidden from /docs) --

@app.get("/api/v1/fuzzy_search/company/{companyName}", include_in_schema=False)
def _legacy_fuzzy_search(companyName: str, limit: int = 100):
    return _tag(search_cvr_by_fuzzy_name(companyName, limit=limit), "cvr_number")


@app.get("/api/v1/email/{email}", include_in_schema=False)
def _legacy_email(email: str, limit: int = 100):
    return _tag(search_cvr_by_email(email, limit=limit))


@app.get("/api/v1/email_domain/{domain}", include_in_schema=False)
def _legacy_email_domain(domain: str, limit: int = 100):
    return _tag(search_cvr_by_email_domain(domain, limit=limit))


@app.get("/api/v1/phone/{phone}", include_in_schema=False)
def _legacy_phone(phone: str, limit: int = 100):
    return _tag(search_cvr_by_phone(phone, limit=limit))


@app.get(
    "/api/v1/{cvrNumber}/direktion-og-ansvarlig",
    tags=["Relations"],
    summary="Direktion, fuldt ansvarlige & ejere",
    response_model=CompanyRelations,
    responses={**not_found_responses(), **upstream_error_responses()},
)
def api_relations(cvrNumber: int):
    """
    Return only the *currently-active* leadership and ownership of a company.

    * **direktion** — DIREKTØR / ADM. DIR.
    * **fuldt_ansvarlige** — participants with unlimited personal liability
      (typical for I/S, K/S, enkeltmandsvirksomhed).
    * **ejere** — legal owners with ≥5 % ownership or voting rights,
      including CVR display buckets (e.g. `25-33,32%`).
    """
    return _tag(get_company_relations(cvrNumber))


@app.get(
    "/api/v1/{cvrNumber}",
    tags=["Companies"],
    summary="Full company profile",
    response_model=Company,
    responses={**not_found_responses(), **upstream_error_responses()},
)
def api_company(cvrNumber: int):
    """
    Full company profile for a CVR-number.

    Includes: core metadata, contact info, industry, production units
    (P-numbers), plus currently-active *direktion*, *fuldt ansvarlige*
    and *legale ejere*.
    """
    return _tag(search_cvr_api(cvrNumber))


# --- Kapitalsøg (capital-raise search) ------------------------------------

@app.get("/da/kapitalsog/", include_in_schema=False)
async def kapitalsog_ui(request: Request):
    return templates.TemplateResponse("/kapitalsog.html", {"request": request})


@app.get("/da/kapitalindsigt/{cvrNumber}", include_in_schema=False)
async def kapitalindsigt_page(request: Request, cvrNumber: str):
    return templates.TemplateResponse(
        "/kapitalresultat.html",
        {"request": request, "data": show_capital_result(cvrNumber)},
    )


# --- Stats -----------------------------------------------------------------

@app.get("/stats", include_in_schema=False)
async def stats_dashboard(request: Request, _: bool = Depends(verify_stats_auth)):
    return templates.TemplateResponse("/stats.html", {"request": request, "stats": await run_in_threadpool(get_stats)})


@app.get("/stats/domains/{domain}", include_in_schema=False)
async def stats_domain_requests(domain: str, _: bool = Depends(verify_stats_auth)):
    return await run_in_threadpool(get_domain_requests, domain)


# --- SEO / crawler files ---------------------------------------------------

@app.get("/robots.txt", response_class=PlainTextResponse, include_in_schema=False)
async def robots_txt():
    # Cloudflare otherwise edge-caches .txt files for hours; keep changes quick.
    company_sitemaps = "".join(
        f"Sitemap: https://apicvr.dk{path}\n"
        for path in await run_in_threadpool(konkurskarantaene_web.company_sitemaps)
    )
    body = (
        "User-agent: *\n"
        "Disallow: /stats\n"
        "Disallow: /da/search/\n"
        "Disallow: /api/\n"
        "\n"
        "Sitemap: https://apicvr.dk/sitemap.xml\n"
        f"{company_sitemaps}"
        "# LLM-friendly overview: https://apicvr.dk/llms.txt\n"
    )
    return PlainTextResponse(body, headers={"Cache-Control": "public, max-age=300"})


def _llms_txt(full: bool) -> str:
    lines = [
        "# APICVR.dk",
        "",
        "> Free, open-source JSON API for the Danish company register (CVR). No API key, no account. "
        "Every endpoint is a GET request that returns JSON, with live data from the Danish Business "
        "Authority's official CVR distribution.",
        "",
        "Base URL: https://apicvr.dk. CORS is enabled. Fair-use rate limits apply. "
        "Check the `protected` field before using data for marketing (CVR Act sections 19 and 22).",
        "",
        "## Docs",
        f"- [API reference]({SITE_URL}{api_reference.PATHS['en']}): every endpoint, parameter, response field and error code",
        f"- [API-dokumentation (dansk)]({SITE_URL}{api_reference.PATHS['da']})",
        f"- [OpenAPI spec]({SITE_URL}/openapi.json)",
        "",
        "## Endpoints",
    ]
    for ep in api_reference.ENDPOINTS:
        lines.append(f"- `GET {ep['path']}`: {ep['en']['name']}. Example: {SITE_URL}{ep['example']}")
    if full:
        lines += ["", "## Company response fields"]
        lines += [f"- `{name}`: {en.replace('<code>', '`').replace('</code>', '`')}" for name, _, en in api_reference.COMPANY_FIELDS]
        lines += ["", "## Errors"]
        lines += [
            f"- HTTP {status} `{code}`: {en.replace('<code>', '`').replace('</code>', '`')}"
            for status, code, _, en in api_reference.ERRORS
        ]
    for family, labels in guides.FAMILIES.items():
        lines += ["", f"## Guides: {labels['en']}"]
        for page in GUIDE_PAGES:
            if page["family"] == family:
                lines.append(f"- [{page['en']['h1']}]({SITE_URL}{guide_url(page, 'en')}): {page['en']['description']}")
    lines += ["", "## Optional", "- [Source code (MIT)](https://github.com/NoahBohme/apicvr.dk)", f"- [Full version]({SITE_URL}/llms-full.txt)"]
    if full:
        lines.pop()
    return "\n".join(lines) + "\n"


@app.get("/llms.txt", response_class=PlainTextResponse, include_in_schema=False)
async def llms_txt():
    return _llms_txt(full=False)


@app.get("/llms-full.txt", response_class=PlainTextResponse, include_in_schema=False)
async def llms_full_txt():
    return _llms_txt(full=True)


# Icons and social-share images. Whitelisted so arbitrary paths can't be read.
_STATIC_FILES = {
    "favicon.ico": "image/x-icon",
    "favicon.svg": "image/svg+xml",
    "apple-touch-icon.png": "image/png",
    "og-da.png": "image/png",
    "og-en.png": "image/png",
}


def _static_response(name: str):
    if name not in _STATIC_FILES:
        raise HTTPException(status_code=404)
    return FileResponse(
        os.path.join(STATIC_DIR, name),
        media_type=_STATIC_FILES[name],
        headers={"Cache-Control": "public, max-age=604800"},
    )


@app.get("/favicon.ico", include_in_schema=False)
async def favicon_ico():
    return _static_response("favicon.ico")


@app.get("/favicon.svg", include_in_schema=False)
async def favicon_svg():
    return _static_response("favicon.svg")


@app.get("/apple-touch-icon.png", include_in_schema=False)
async def apple_touch_icon():
    return _static_response("apple-touch-icon.png")


@app.get("/static/{name}", include_in_schema=False)
async def static_file(name: str):
    return _static_response(name)


_HOME_HREFLANGS = [
    ("da", "https://apicvr.dk/"),
    ("en", "https://apicvr.dk/en/"),
    ("x-default", "https://apicvr.dk/"),
]

_GUIDES_HREFLANGS = [
    ("da", "https://apicvr.dk/guides/"),
    ("en", "https://apicvr.dk/en/guides/"),
    ("x-default", "https://apicvr.dk/guides/"),
]

_REFERENCE_HREFLANGS = [
    ("da", "https://apicvr.dk/api-dokumentation/"),
    ("en", "https://apicvr.dk/en/api-reference/"),
    ("x-default", "https://apicvr.dk/api-dokumentation/"),
]

_SITEMAP_URLS = [
    # (loc, hreflang_pairs, changefreq, priority)
    ("https://apicvr.dk/", _HOME_HREFLANGS, "daily", "1.0"),
    ("https://apicvr.dk/en/", _HOME_HREFLANGS, "daily", "1.0"),
    ("https://apicvr.dk/guides/", _GUIDES_HREFLANGS, "weekly", "0.9"),
    ("https://apicvr.dk/en/guides/", _GUIDES_HREFLANGS, "weekly", "0.9"),
    ("https://apicvr.dk/api-dokumentation/", _REFERENCE_HREFLANGS, "monthly", "0.9"),
    ("https://apicvr.dk/en/api-reference/", _REFERENCE_HREFLANGS, "monthly", "0.9"),
]

for _page in GUIDE_PAGES:
    _pairs = [
        ("da", "https://apicvr.dk" + guide_url(_page, "da")),
        ("en", "https://apicvr.dk" + guide_url(_page, "en")),
        ("x-default", "https://apicvr.dk" + guide_url(_page, "da")),
    ]
    _SITEMAP_URLS += [(_pairs[0][1], _pairs, "monthly", "0.7"), (_pairs[1][1], _pairs, "monthly", "0.7")]


@app.get("/sitemap.xml", include_in_schema=False)
async def sitemap():
    def _url(loc, hreflangs, freq, prio):
        lines = [f"  <url>", f"    <loc>{loc}</loc>"]
        for lang, href in hreflangs:
            lines.append(f'    <xhtml:link rel="alternate" hreflang="{lang}" href="{href}"/>')
        lines.append(f"    <changefreq>{freq}</changefreq>")
        lines.append(f"    <priority>{prio}</priority>")
        lines.append("  </url>")
        return "\n".join(lines)

    # Built per request: person pages come and go with the register.
    register_urls = [
        ("https://apicvr.dk" + path, [], "daily", "0.8" if "/person/" not in path else "0.3")
        for path in await run_in_threadpool(konkurskarantaene_web.sitemap_paths)
    ]
    body = "\n".join(_url(*entry) for entry in _SITEMAP_URLS + register_urls)
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"\n'
        '        xmlns:xhtml="http://www.w3.org/1999/xhtml">\n'
        f"{body}\n"
        "</urlset>"
    )
    return Response(content=content, media_type="application/xml", headers={"Cache-Control": "no-cache"})


@app.get(konkurskarantaene_web.SITEMAP_PREFIX + "{number}.xml", include_in_schema=False)
def company_sitemap(number: int):
    paths = konkurskarantaene_web.company_sitemap(number)
    if paths is None:
        raise HTTPException(status_code=404)
    urls = "".join(f"  <url><loc>https://apicvr.dk{path}</loc></url>\n" for path in paths)
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{urls}</urlset>"
    )
    return Response(content=content, media_type="application/xml", headers={"Cache-Control": "no-cache"})
