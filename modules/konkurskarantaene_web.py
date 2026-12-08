"""HTTP side of the konkurskarantæne register: public pages and JSON API."""
import json
import os
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from . import konkurskarantaene as register
from .konkurskarantaene_content import CONTENT, FAQ

PAGE_PATH = "/konkurskarantaene"
OVERVIEW_PATH = f"{PAGE_PATH}/oversigt"
LIST_PATH = f"{PAGE_PATH}/register"
PERSON_PATH = f"{PAGE_PATH}/person/"
API_PAGE_PATH = f"{PAGE_PATH}/api"
OBJECTION_PATH = f"{PAGE_PATH}/indsigelse"
COMPANY_PATH = f"{PAGE_PATH}/virksomhed/"
SITEMAP_PREFIX = "/sitemap-konkurskarantaene-virksomheder-"
_SITEMAP_SIZE = 45000  # the protocol allows 50.000 URLs per file

PER_PAGE = 100
_NOINDEX = "noindex, nofollow"
_INDEX = "index, follow, max-snippet:-1"


def contact_email() -> str:
    return os.getenv("KONKURSKARANTAENE_KONTAKT", "noah@noahbohme.com")


def sitemap_paths() -> list:
    """Paths for the sitemap. Names and person pages only when indexing is on."""
    paths = [PAGE_PATH, OVERVIEW_PATH, API_PAGE_PATH, OBJECTION_PATH]
    if register.indexing_enabled():
        try:
            records, _ = register.snapshot()
        except register.Unavailable:
            return paths
        paths.append(LIST_PATH)
        paths += [PERSON_PATH + r["id"] for r in records]
    return paths


def company_sitemaps() -> list:
    """Paths of the company sitemaps; none unless indexing is on and data fresh."""
    if not register.indexing_enabled():
        return []
    try:
        count = len(register.linked_companies())
    except register.Unavailable:
        return []
    return [f"{SITEMAP_PREFIX}{n}.xml" for n in range(1, -(-count // _SITEMAP_SIZE) + 1)]


def company_sitemap(number: int):
    """Company page paths for sitemap file `number` (1-based), or None."""
    if not 1 <= number <= len(company_sitemaps()):
        return None
    cvrs = register.linked_companies()[(number - 1) * _SITEMAP_SIZE:number * _SITEMAP_SIZE]
    return [f"{COMPANY_PATH}{cvr}" for cvr in cvrs]


def company_tag(cvr) -> Optional[list]:
    """
    The ``konkurskarantaene`` field on company responses.

    A list of matches (empty: none found), or None when it could not be checked.
    Never lets a register problem break a company lookup.
    """
    try:
        matches = register.company_matches(int(cvr))
    except Exception:
        return None
    return [{
        "enhedsnummer": m["enhedsnummer"], "navn": m["navn"], "type": m["type"],
        "udloeber": m["udloeber"], "aktuel_rolle": m["aktuel"], "roller": m["roller"],
        "url": f"{os.getenv('SITE_URL', 'https://apicvr.dk').rstrip('/')}{PERSON_PATH}{m['id']}",
    } for m in matches]


def _private_headers(robots: str) -> dict:
    """For anything containing names: never cached, and noindex unless allowed."""
    headers = {"Cache-Control": "no-store"}
    if "noindex" in robots:
        headers["X-Robots-Tag"] = robots
    return headers


def _date(value: str) -> str:
    return "{2}.{1}.{0}".format(*value.split("-")) if value else ""


# --- Pages -------------------------------------------------------------------

def page_router(templates, site_context) -> APIRouter:
    """``site_context(request, lang, alt_urls)`` is the app's shared context."""
    router = APIRouter()
    templates.env.filters["dkdato"] = _date

    def render(request, template, path, *, title, description, h1, robots=_INDEX,
               status=200, headers=None, **extra):
        context = site_context(request, "da", {"da": path, "en": "/en/"})
        context.update(
            seo={"title": title, "description": description, "h1": h1},
            path=path,
            robots=robots,
            kk={"page": PAGE_PATH, "overview": OVERVIEW_PATH, "list": LIST_PATH,
                "person": PERSON_PATH, "company": COMPANY_PATH, "api": API_PAGE_PATH, "objection": OBJECTION_PATH},
            contact=contact_email(),
            source_name=register.SOURCE_NAME,
            **extra,
        )
        return templates.TemplateResponse(
            f"/{template}", context, status_code=status, headers=headers
        )

    def unavailable(request, path):
        return render(
            request, "kk_message.html", path,
            title="Registeret er midlertidigt utilgængeligt | APICVR.dk",
            description="Konkurskarantæneregisteret kan ikke vises lige nu.",
            h1="Registeret kan ikke vises lige nu",
            message="Vi har ikke en tilstrækkeligt frisk kopi af registeret, og vi viser ikke "
                    "forældede personoplysninger. Prøv igen senere, eller slå op på datacvr.virk.dk.",
            robots=_NOINDEX, status=503,
            headers={**_private_headers(_NOINDEX), "Retry-After": "3600"},
        )

    @router.get(PAGE_PATH, include_in_schema=False)
    def info(request: Request):
        try:
            records, synced = register.snapshot()
            numbers = register.statistics(records)
        except register.Unavailable:
            numbers, synced = None, None
        return render(
            request, "kk_info.html", PAGE_PATH,
            title=CONTENT["title"], description=CONTENT["description"], h1=CONTENT["h1"],
            c=CONTENT, faq=FAQ, numbers=numbers,
            updated=register.local_time(synced) if synced else None,
        )

    @router.get(OVERVIEW_PATH, include_in_schema=False)
    def overview(request: Request):
        try:
            records, synced = register.snapshot()
        except register.Unavailable:
            return unavailable(request, OVERVIEW_PATH)
        numbers = register.statistics(records)
        return render(
            request, "kk_overview.html", OVERVIEW_PATH,
            title="Aktive konkurskarantæner – antal, statistik og søgning | APICVR.dk",
            description=(
                f"{numbers['total']} igangværende konkurskarantæner i Danmark: fordeling på "
                "almindelig og skærpet karantæne, udløbsår og søgning i registeret. Opdateres dagligt."
            ),
            h1="Aktive konkurskarantæner",
            numbers=numbers, updated=register.local_time(synced),
            headers={"Cache-Control": "no-store"},
        )

    @router.get(LIST_PATH, include_in_schema=False)
    def name_list(request: Request, q: str = "", side: int = 1):
        try:
            records, synced = register.snapshot()
        except register.Unavailable:
            return unavailable(request, LIST_PATH)
        q = " ".join(q.split())[:100]
        if q:
            records = register.search(records, q)
        pages = max(1, -(-len(records) // PER_PAGE))
        side = min(max(side, 1), pages)
        # Search results are never indexed, whatever the flag says.
        robots = _INDEX if register.indexing_enabled() and not q else _NOINDEX
        path = LIST_PATH if side == 1 else f"{LIST_PATH}?side={side}"
        return render(
            request, "kk_list.html", path,
            title=("Søgning i konkurskarantæneregisteret | APICVR.dk" if q else
                   f"Register over aktive konkurskarantæner, side {side} | APICVR.dk"),
            description="Navne, karantænetype og udløbsdato for igangværende konkurskarantæner.",
            h1="Søg i registeret" if q else "Register over aktive konkurskarantæner",
            robots=robots, headers=_private_headers(robots),
            records=records[(side - 1) * PER_PAGE:side * PER_PAGE], total=len(records),
            q=q, side=side, pages=pages, updated=register.local_time(synced),
        )

    @router.get(PERSON_PATH + "{key}", include_in_schema=False)
    def person(request: Request, key: str):
        path = PERSON_PATH + key
        try:
            record, synced = register.get(key)
        except register.Unavailable:
            return unavailable(request, path)
        if record is None:
            # 410 for every address without an active quarantine. Telling expired
            # ones apart from unknown ones would mean remembering who had one.
            return render(
                request, "kk_message.html", path,
                title="Ingen aktiv konkurskarantæne | APICVR.dk",
                description="Der er ingen aktiv konkurskarantæne på denne adresse.",
                h1="Der er ingen aktiv konkurskarantæne her",
                message="Siden findes ikke længere. Udløbne og fjernede karantæner slettes.",
                robots=_NOINDEX, status=410, headers=_private_headers(_NOINDEX),
            )
        robots = _INDEX if register.indexing_enabled() else _NOINDEX
        companies = register.person_companies(key)
        related = f" Roller i {companies[0]['navn']}" if companies else ""
        if len(companies) > 1:
            related += f" og {len(companies) - 1} andre virksomheder"
        return render(
            request, "kk_person.html", path,
            title=f"{record['navn']} – konkurskarantæne til {_date(record['udloeber'])} | APICVR.dk",
            description=(
                f"Registreret konkurskarantæne for {record['navn']} med udløb "
                f"{_date(record['udloeber'])}.{related + '.' if related else ''} "
                "Kilde: Erhvervsstyrelsen."
            ),
            h1=record["navn"], robots=robots, headers=_private_headers(robots),
            record=record, companies=companies, updated=register.local_time(synced),
        )

    @router.get(COMPANY_PATH + "{cvr}", include_in_schema=False)
    def company(request: Request, cvr: str):
        path = COMPANY_PATH + cvr
        number = int(cvr) if cvr.isdigit() and len(cvr) <= 10 else None
        try:
            matches = register.company_matches(number)
            info = register.company_info(number)
            _, synced = register.snapshot()
        except register.Unavailable:
            return unavailable(request, path)
        if not matches:
            return render(
                request, "kk_message.html", path,
                title="Ingen aktiv konkurskarantæne | APICVR.dk",
                description="Der er ingen aktive konkurskarantæner knyttet til denne adresse.",
                h1="Der er ingen aktive konkurskarantæner her",
                message="Vi har ikke fundet personer med en aktiv konkurskarantæne blandt "
                        "virksomhedens nuværende eller tidligere ledelse og ejere.",
                robots=_NOINDEX, status=410, headers=_private_headers(_NOINDEX),
            )
        robots = _INDEX if register.indexing_enabled() else _NOINDEX
        return render(
            request, "kk_company.html", path,
            title=f"{info['navn']} (CVR {number}) – konkurskarantæne i ledelse og ejerkreds | APICVR.dk",
            description=(
                f"{info['navn']}, CVR {number}: {len(matches)} "
                f"{'person' if len(matches) == 1 else 'personer'} med aktiv konkurskarantæne har eller "
                "har haft en rolle som direktør, bestyrelsesmedlem eller ejer."
            ),
            h1=info["navn"], robots=robots, headers=_private_headers(robots),
            company=info, matches=matches, updated=register.local_time(synced),
        )

    @router.get(API_PAGE_PATH, include_in_schema=False)
    def api_page(request: Request):
        example = {
            "kilde": register.SOURCE_NAME,
            "opdateret": "2026-12-08T05:00:12+01:00",
            "antal": 1,
            "limit": 100,
            "offset": 0,
            "resultater": [{
                "id": "4000000000", "enhedsnummer": 4000000000, "navn": "Eksempel Eksempelsen",
                "type": "almindelig", "udloeber": "2029-03-14",
                "almindelig_udloeber": "2029-03-14", "skaerpet_udloeber": None,
            }],
        }
        return render(
            request, "kk_api.html", API_PAGE_PATH,
            title="Konkurskarantæne API – opslag i registeret som JSON | APICVR.dk",
            description=(
                "Gratis API til konkurskarantæneregisteret: list aktive karantæner, søg på navn "
                "og slå op på enhedsnummer. JSON, ingen API-nøgle, opdateres dagligt."
            ),
            h1="API til konkurskarantæneregisteret",
            example=json.dumps(example, ensure_ascii=False, indent=2),
        )

    @router.get(OBJECTION_PATH, include_in_schema=False)
    def objection(request: Request):
        return render(
            request, "kk_objection.html", OBJECTION_PATH,
            title="Indsigelse, indsigt og sletning – konkurskarantæne | APICVR.dk",
            description="Sådan gør du indsigelse, beder om indsigt eller får en oplysning skjult.",
            h1="Indsigelse, indsigt og sletning",
        )

    return router


# --- JSON API ----------------------------------------------------------------

class Karantaene(BaseModel):
    id: str = Field(..., description="Stabil nøgle for posten.")
    enhedsnummer: Optional[int] = Field(None, description="CVR-enhedsnummer; mangler på enkelte poster.")
    navn: str
    type: str = Field(..., description="'almindelig' eller 'skaerpet'.")
    udloeber: str = Field(..., description="Seneste udløbsdato (ÅÅÅÅ-MM-DD).")
    almindelig_udloeber: Optional[str] = None
    skaerpet_udloeber: Optional[str] = None


class KarantaeneListe(BaseModel):
    kilde: str
    opdateret: str = Field(..., description="Tidspunkt for seneste synkronisering.")
    antal: int = Field(..., description="Antal match i alt.")
    limit: int
    offset: int
    resultater: List[Karantaene]


class KarantaeneOpslag(Karantaene):
    kilde: str
    opdateret: str


_UNAVAILABLE = {503: {"description": "Ingen frisk kopi af registeret (REGISTER_UNAVAILABLE)"}}


def _fail(status: int, code: str, message: str, **headers):
    raise HTTPException(
        status_code=status,
        detail={"error": code, "message": message},
        headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex", **headers},
    )


def _snapshot_or_503():
    try:
        return register.snapshot()
    except register.Unavailable:
        _fail(503, "REGISTER_UNAVAILABLE", "No sufficiently fresh copy of the register.",
              **{"Retry-After": "3600"})


def _mark_private(response: Response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex"


def _listing(records, synced, limit, offset):
    return {
        "kilde": register.SOURCE_NAME,
        "opdateret": register.local_iso(synced),
        "antal": len(records),
        "limit": limit,
        "offset": offset,
        "resultater": records[offset:offset + limit],
    }


api_router = APIRouter(prefix="/api/v1/konkurskarantaene", tags=["Konkurskarantæne"])


@api_router.get("", summary="List active bankruptcy quarantines",
                response_model=KarantaeneListe, responses=_UNAVAILABLE)
def api_list(response: Response, limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
    """All running quarantines, sorted by name. Page with `limit` and `offset`."""
    records, synced = _snapshot_or_503()
    _mark_private(response)
    return _listing(records, synced, limit, offset)


@api_router.get("/search", summary="Search active quarantines by name",
                response_model=KarantaeneListe, responses=_UNAVAILABLE)
def api_search_name(response: Response, navn: str = Query(..., min_length=2, max_length=100),
                    limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
    """Every word in `navn` must start a word in the registered name."""
    records, synced = _snapshot_or_503()
    _mark_private(response)
    return _listing(register.search(records, navn), synced, limit, offset)


@api_router.get("/{enhedsnummer}", summary="Look up a quarantine by enhedsnummer",
                response_model=KarantaeneOpslag,
                responses={410: {"description": "No active quarantine (GONE)"}, **_UNAVAILABLE})
def api_lookup(response: Response, enhedsnummer: int):
    """
    The active quarantine for a CVR *enhedsnummer*.

    Returns **410** when there is none, whether it has expired, was removed or
    never existed.
    """
    records, synced = _snapshot_or_503()
    record = next((r for r in records if r["enhedsnummer"] == enhedsnummer), None)
    if record is None:
        _fail(410, "GONE", "No active quarantine for this enhedsnummer.")
    _mark_private(response)
    return {**record, "kilde": register.SOURCE_NAME, "opdateret": register.local_iso(synced)}


class Rolle(BaseModel):
    rolle: str
    fra: Optional[str] = None
    til: Optional[str] = None
    aktuel: bool


class Match(BaseModel):
    enhedsnummer: Optional[int] = None
    navn: str
    type: str
    udloeber: str
    aktuel_rolle: bool = Field(..., description="Har personen stadig en rolle i virksomheden?")
    roller: List[Rolle]
    url: str


class VirksomhedKarantaene(BaseModel):
    vat: int
    kilde: str
    opdateret: str
    personer: List[Match] = Field(..., description="Tom liste: ingen fundet.")


company_router = APIRouter(tags=["Konkurskarantæne"])


@company_router.get("/api/v1/{cvrNumber}/konkurskarantaene",
                    summary="Quarantined directors and owners of a company",
                    response_model=VirksomhedKarantaene, responses=_UNAVAILABLE)
def api_company_matches(response: Response, cvrNumber: int):
    """
    People with an **active** quarantine who are, or have been, director, board
    member, legal owner or fully liable participant in the company. Matched on
    CVR *enhedsnummer*. Expired quarantines are not included.
    """
    _, synced = _snapshot_or_503()
    personer = company_tag(cvrNumber)
    if personer is None:
        _fail(503, "REGISTER_UNAVAILABLE", "Company roles have not been synced recently.",
              **{"Retry-After": "3600"})
    _mark_private(response)
    return {"vat": cvrNumber, "kilde": register.SOURCE_NAME,
            "opdateret": register.local_iso(synced), "personer": personer}
