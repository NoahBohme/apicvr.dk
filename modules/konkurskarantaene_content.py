"""Copy for the konkurskarantæne information page (/konkurskarantaene).

The visible FAQ and its FAQPage JSON-LD are rendered from the same list.
Legal statements follow konkursloven §§ 157-169 (LBK nr. 1162 af 2024),
lov nr. 729 af 2026 and BEK nr. 1126 af 30/11/2026; update `reviewed` when
they are checked again.
"""

_KL = "https://www.retsinformation.dk/eli/lta/2024/1162/pdf"
_L729 = "https://www.retsinformation.dk/eli/lta/2026/729/pdf"
_BEK = "https://www.retsinformation.dk/eli/lta/2026/1126/pdf"
_PRESS = (
    "https://www.justitsministeriet.dk/pressemeddelelse/"
    "nu-bliver-det-muligt-for-alle-at-tjekke-for-konkurskarantaene/"
)

CONTENT = {
    "title": "Konkurskarantæne: regler, varighed og register | APICVR.dk",
    "description": (
        "Hvad er konkurskarantæne? Se forskellen på almindelig og skærpet karantæne, hvor længe "
        "den varer, hvem der kan få den, og hvordan det offentlige register virker."
    ),
    "h1": "Konkurskarantæne",
    "lead": (
        "En konkurskarantæne er et forbud, som skifteretten kan give en person, der har deltaget i "
        "ledelsen af en virksomhed, der er gået konkurs, og har drevet den groft uforsvarligt."
    ),
    "reviewed": "2026-12-08",
    "blocks": [
        ("h2", "Hvem kan få konkurskarantæne?"),
        ("p", (
            "Karantæne kan gives til den, der senere end 1 år før fristdagen har deltaget i ledelsen "
            "af virksomheden, og som på grund af groft uforsvarlig forretningsførelse ikke bør deltage "
            "i ledelsen af en erhvervsvirksomhed (konkurslovens § 157). Det kan også ramme den, der i "
            "den periode ikke har rettet op på tidligere forhold af den art. Fonde og foreninger med "
            "kun begrænset erhvervsdrift er undtaget."
        )),
        ("p", "Loven nævner blandt andet disse forhold:"),
        ("ul", [
            "grove overtrædelser af reglerne om skat, moms eller bogføring",
            "dispositioner uden forretningsmæssigt formål, der har formindsket boets værdier",
            "brug af stråmænd, eller at man har ledet virksomheden uden at være registreret som leder",
            "at virksomheden er drevet videre, selv om et væsentligt tab kunne forudses",
            "manglende medvirken efter konkursen",
        ]),
        ("h2", "Almindelig og skærpet konkurskarantæne"),
        ("table", ["", "Almindelig", "Skærpet"], [
            ["Ledelse af virksomhed med begrænset ansvar, fx ApS eller A/S", "Forbudt", "Forbudt"],
            ["Egen virksomhed med personlig og ubegrænset hæftelse, fx enkeltmandsvirksomhed",
             "Tilladt", "Forbudt"],
        ]),
        ("p", (
            "Den almindelige karantæne betyder, at man ikke må deltage i ledelsen af en "
            "erhvervsvirksomhed uden at hæfte personligt og ubegrænset (§ 159). Forbuddet gælder også "
            "virksomheder i udlandet."
        )),
        ("p", (
            "“Skærpet konkurskarantæne” er den gængse betegnelse for, at man heller ikke må "
            "drive virksomhed med personlig og ubegrænset hæftelse. Det <em>skal</em> ske, hvis en "
            "tidligere karantæne ikke var udløbet på fristdagen, og de nye forhold er sket, efter at "
            "den trådte i kraft. Det <em>kan</em> ske, når karantænen gives for mere end 3 år; den "
            "mulighed gælder konkurser, hvor dekretet er afsagt fra 1. juli 2024."
        )),
        ("h2", "Hvor længe varer den?"),
        ("ul", [
            "Udgangspunktet er 3 år (§ 158).",
            "Den kan under særlige omstændigheder gøres kortere og under ganske særlige omstændigheder udelades.",
            "Ved særdeles groft uforsvarlig forretningsførelse er den 5 år.",
            "Indgås der forlig, kan perioden nedsættes, men ikke til under 1 år (§ 164 a).",
            "En ny karantæne løber fra udløbet af den forrige, men udløber senest 10 år efter den seneste endelige afgørelse.",
        ]),
        ("h2", "Hvem afgør sagen?"),
        ("p", (
            "Det er kurator i konkursboet, der anlægger sagen (§ 160), og skifteretten, der afgør den "
            "ved kendelse (§ 164). Afgørelsen kan appelleres, og en appel har opsættende virkning."
        )),
        ("h2", "Hvad sker der, hvis den overtrædes?"),
        ("p", (
            "Den, der deltager i ledelsen i strid med en karantæne, kan komme til at hæfte personligt "
            "for virksomhedens udækkede gæld, hvis den går konkurs (§ 167). Overtrædelse kan desuden "
            "straffes efter straffeloven."
        )),
        ("h2", "Det offentlige register"),
        ("p", (
            "Siden 7. december 2026 har alle kunnet se i CVR, om en person har en igangværende "
            "konkurskarantæne. Oplysningen er offentlig, fra karantænen er registreret, og indtil den "
            "udløber. Derefter fjernes den. Registeret er derfor ikke en historik: At en person ikke "
            "står i det, siger ikke noget om tidligere karantæner."
        )),
    ],
    "sources": [
        ("Konkursloven, §§ 157-169 (lovbekendtgørelse nr. 1162 af 2024)", _KL),
        ("Lov nr. 729 af 2026 om offentliggørelse i CVR", _L729),
        ("Bekendtgørelse nr. 1126 af 30. november 2026", _BEK),
        ("Justitsministeriet: Nu bliver det muligt for alle at tjekke for konkurskarantæne", _PRESS),
    ],
}

FAQ = [
    (
        "Hvad er konkurskarantæne?",
        "Et forbud mod at deltage i ledelsen af en erhvervsvirksomhed uden at hæfte personligt og "
        "ubegrænset. Skifteretten kan give det efter en konkurs, når forretningsførelsen har været "
        "groft uforsvarlig.",
    ),
    (
        "Hvor lang tid varer en konkurskarantæne?",
        "Normalt 3 år og i særdeles grove tilfælde 5 år. Den kan være kortere, og flere karantæner "
        "kan ligge efter hinanden, dog højst til 10 år efter den seneste endelige afgørelse.",
    ),
    (
        "Hvad er forskellen på almindelig og skærpet konkurskarantæne?",
        "Med en almindelig karantæne må man stadig drive virksomhed, hvor man hæfter personligt og "
        "ubegrænset. Med en skærpet karantæne må man heller ikke det.",
    ),
    (
        "Må man have en enkeltmandsvirksomhed med konkurskarantæne?",
        "Ja ved en almindelig karantæne, fordi man hæfter personligt og ubegrænset. Nej ved en "
        "skærpet karantæne.",
    ),
    (
        "Hvordan ser jeg, om en person har konkurskarantæne?",
        'Slå personen op på <a href="https://datacvr.virk.dk">datacvr.virk.dk</a>, der er den '
        "autoritative kilde. Et navnematch alene viser ikke, at det er den samme person.",
    ),
    (
        "Hvornår forsvinder oplysningen fra registeret?",
        "Når karantænen udløber. Registeret viser kun igangværende karantæner.",
    ),
]
