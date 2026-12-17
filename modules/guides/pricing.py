"""The pricing page, served at /priser and /en/pricing.

cvr.dev's prices were read from https://cvr.dev/prices/ on 11 December 2026.
Re-check them before editing, and update the date in the note.
"""

_CVRDEV = '<a href="https://cvr.dev/prices/" rel="nofollow">cvr.dev</a>'

PAGES = [
    {
        "id": "pricing",
        "family": "compare",
        "slug": {"da": "priser", "en": "pricing"},
        "path": {"da": "/priser", "en": "/en/pricing"},
        "related": ["comparison", "migrate-cvrapi", "system-til-system"],
        "updated": "2026-12-11",
        "da": {
            "title": "CVR API pris: 0 kr. – sammenlign priser | APICVR.dk",
            "description": (
                "Hvad koster et CVR API? apicvr.dk er gratis: 0 kr., ingen konto og ingen API-nøgle. "
                "Se prisen sammenlignet med cvr.dev, cvrapi.dk og System-til-System."
            ),
            "h1": "CVR API priser: 0 kr. om måneden",
            "lead": (
                "apicvr.dk er gratis. Der er ikke noget abonnement, ingen prøveperiode der udløber, og du "
                "skal hverken oprette en konto eller have en API-nøgle."
            ),
            "blocks": [
                ("h2", "Prisen på apicvr.dk"),
                ("table", ["", "apicvr.dk"], [
                    ["Pris pr. måned", "<strong>0 kr.</strong>"],
                    ["Oprettelse og betalingskort", "Ikke nødvendigt"],
                    ["Opslag pr. måned", "Ingen fast kvote, kun fair use"],
                    ["Opslag på CVR-nummer, navn, adresse, email og telefon", "Inkluderet"],
                    ["Ejere, direktion og P-enheder", "Inkluderet"],
                    ["Konkurskarantæne", "Inkluderet"],
                    ["Regnskaber og XBRL", "Findes ikke"],
                ]),
                ("code", "bash", "curl {site}/api/v1/24256790"),
                ("h2", "Sammenlignet med cvr.dev"),
                ("table", ["Abonnement", "Pr. måned", "Pr. år ved årlig betaling", "Opslag pr. måned", "Ejerskab og roller"], [
                    ["<strong>apicvr.dk</strong>", "<strong>0 kr.</strong>", "<strong>0 kr.</strong>", "Fair use", "Ejere og direktion med"],
                    ["cvr.dev Starter", "99 kr.", "990 kr.", "1.250", "Ikke med"],
                    ["cvr.dev Business", "499 kr.", "4.990 kr.", "75.000", "Med"],
                    ["cvr.dev Business Pro", "1.799 kr.", "17.990 kr.", "500.000", "Med"],
                ]),
                ("note", f"Priserne for {_CVRDEV} er ekskl. moms og aflæst 11. december 2026. De tilbyder 30 dages "
                         "gratis prøveperiode. “Ejerskab og roller” henviser til deres endpoints for ejerskabshierarki "
                         "og roller, som kan mere end ejer- og direktionsfelterne på apicvr.dk."),
                ("h2", "Andre muligheder"),
                ("ul", [
                    "<strong>cvrapi.dk</strong> er gratis op til 50 opslag pr. dag.",
                    "<strong>System-til-System</strong> fra Erhvervsstyrelsen er gratis, men kræver ansøgning, og du "
                    "skal selv skrive Elasticsearch-forespørgslerne. "
                    "<a href=\"/guides/cvr-system-til-system\">Læs hvad det indebærer</a>.",
                ]),
                ("h2", "Hvornår giver det mening at betale?"),
                ("p", "Skal du bruge regnskabstal, XBRL, ejerskabshierarkier eller segmentering, så har apicvr.dk "
                      "det ikke, og så er et betalt API som cvr.dev et fornuftigt valg. Skal du slå virksomheder op "
                      "i en checkout, et CRM, en onboarding eller et regneark, kan du klare det gratis. Se den "
                      "<a href=\"/guides/cvr-api-sammenligning\">fulde sammenligning af funktioner</a>."),
            ],
            "faq": [
                ("Hvad koster et CVR API?",
                 "apicvr.dk koster 0 kr. cvrapi.dk er gratis op til 50 opslag om dagen, og cvr.dev koster fra "
                 "99 kr. om måneden ekskl. moms (december 2026)."),
                ("Skal jeg oplyse betalingskort?",
                 "Nej. Der er ingen konto og ingen betaling. Du sender bare et GET-kald."),
                ("Hvad hvis jeg har meget trafik?",
                 "Der gælder fair use. Skal du bruge vedvarende høj trafik, så skriv til noah@noahbohme.com."),
            ],
        },
        "en": {
            "title": "Danish CVR API Pricing: Free | APICVR.dk",
            "description": (
                "What does a Danish CVR API cost? apicvr.dk is free: no account and no API key. See how it "
                "compares with cvr.dev, cvrapi.dk and System-til-System."
            ),
            "h1": "CVR API pricing: DKK 0 a month",
            "lead": (
                "apicvr.dk is free. There's no subscription, no trial that runs out, and you don't need an "
                "account or an API key."
            ),
            "blocks": [
                ("h2", "What apicvr.dk costs"),
                ("table", ["", "apicvr.dk"], [
                    ["Price per month", "<strong>DKK 0</strong>"],
                    ["Sign-up and payment card", "Not needed"],
                    ["Lookups per month", "No fixed quota, just fair use"],
                    ["Lookup by CVR number, name, address, email and phone", "Included"],
                    ["Owners, management and production units", "Included"],
                    ["Bankruptcy quarantines", "Included"],
                    ["Annual reports and XBRL", "Not available"],
                ]),
                ("code", "bash", "curl {site}/api/v1/24256790"),
                ("h2", "Compared with cvr.dev"),
                ("table", ["Plan", "Per month", "Per year, billed yearly", "Lookups per month", "Ownership and roles"], [
                    ["<strong>apicvr.dk</strong>", "<strong>DKK 0</strong>", "<strong>DKK 0</strong>", "Fair use", "Owners and management included"],
                    ["cvr.dev Starter", "DKK 99", "DKK 990", "1,250", "Not included"],
                    ["cvr.dev Business", "DKK 499", "DKK 4,990", "75,000", "Included"],
                    ["cvr.dev Business Pro", "DKK 1,799", "DKK 17,990", "500,000", "Included"],
                ]),
                ("note", f"{_CVRDEV} prices exclude VAT and were read on 11 December 2026. They offer a 30-day free "
                         "trial. “Ownership and roles” refers to their ownership hierarchy and roles endpoints, which "
                         "do more than the owner and management fields on apicvr.dk."),
                ("h2", "Other options"),
                ("ul", [
                    "<strong>cvrapi.dk</strong> is free up to 50 lookups a day.",
                    "<strong>System-til-System</strong> from the Danish Business Authority is free, but you have to "
                    "apply and write the Elasticsearch queries yourself. "
                    "<a href=\"/en/guides/cvr-system-til-system-access\">See what that involves</a>.",
                ]),
                ("h2", "When is it worth paying?"),
                ("p", "If you need financial statements, XBRL, ownership hierarchies or segmentation, apicvr.dk "
                      "doesn't have them, and a paid API like cvr.dev is a sensible choice. If you're looking up "
                      "companies in a checkout, CRM, onboarding flow or spreadsheet, you can do it for free. See "
                      "the <a href=\"/en/guides/cvr-api-comparison\">full feature comparison</a>."),
            ],
            "faq": [
                ("What does a Danish CVR API cost?",
                 "apicvr.dk is free. cvrapi.dk is free up to 50 lookups a day, and cvr.dev starts at DKK 99 a "
                 "month excluding VAT (December 2026)."),
                ("Do I need a payment card?",
                 "No. There's no account and no payment. You just send a GET request."),
                ("What if I have a lot of traffic?",
                 "Fair use applies. If you need sustained heavy traffic, email noah@noahbohme.com."),
            ],
        },
    },
]
