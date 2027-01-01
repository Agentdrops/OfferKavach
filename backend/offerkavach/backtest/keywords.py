"""Every word list the keyword classifier and the query builder use. Edit here, nowhere else.

Each entry is a regular-expression fragment matched against lower-cased text (title, then each
sentence of the snippet). `GAP` stands for "up to four words in between".

Order matters in `RISK_PATTERNS`: the first signal type with a match wins, so the most specific
signals (an offer actually revoked) come before the general ones (layoffs).
"""

from __future__ import annotations

from offerkavach.contracts.domain import SignalType

GAP = r"(?:\S+\s+){0,4}?"

# Search topics. One query is sent per company name per topic, per step.
QUERY_TOPICS: tuple[str, ...] = (
    "layoffs",
    "hiring freeze",
    "onboarding delayed",
    "offers revoked",
    "shutdown",
)
QUERY_REGION = "India"

# Stripped from the end of a company name before matching it in text ("Example Grocer Pvt Ltd"
# is matched as "example grocer").
LEGAL_SUFFIXES: tuple[str, ...] = (
    "private limited",
    "pvt. ltd.",
    "pvt ltd",
    "pvt. ltd",
    "pvt",
    "limited",
    "ltd.",
    "ltd",
    "llp",
    "inc.",
    "inc",
    "corporation",
    "corp.",
    "corp",
)

# A promise that is reported as broken. Checked before REASSURANCE_PATTERNS so that
# "will not honour offers" is not read as "honour offers".
BROKEN_PROMISE_PATTERNS: tuple[str, ...] = (
    rf"(?:not|won't|wont|fail\w*|refus\w+|unable|yet)\s+(?:to\s+)?{GAP}honou?r\w*\s+{GAP}"
    r"(?:offers?|commitments?)",
)

# Risk signals, most specific first.
RISK_PATTERNS: tuple[tuple[SignalType, tuple[str, ...]], ...] = (
    (
        SignalType.OFFER_REVOKED,
        (
            rf"(?:revok\w+|rescind\w*|withdr[ae]w\w*|cancel\w*|roll\w*\s+back|scrap\w*)\s+{GAP}"
            r"offers?",
            rf"offers?\s+{GAP}(?:revoked|rescinded|withdrawn|cancelled|canceled|rolled\s+back"
            r"|scrapped)",
            r"offer\s+(?:revocations?|cancellations?|withdrawals?)",
        ),
    ),
    (
        SignalType.ONBOARDING_DELAY,
        (
            rf"(?:delay\w*|defer\w*|postpon\w*|push\w*|mov(?:e|es|ed|ing))\s+{GAP}"
            r"(?:on-?boarding|joining|start\s+dates?)",
            rf"(?:on-?boarding|joining(?:\s+dates?)?|start\s+dates?)\s+{GAP}"
            r"(?:delay\w*|deferr\w*|postpon\w*|pushed|moved|on\s+hold)",
            rf"(?:await\w*|waiting\s+for)\s+{GAP}(?:joining|on-?boarding)",
            r"yet\s+to\s+(?:be\s+)?on-?board\w*",
            r"not\s+yet\s+(?:been\s+)?on-?board\w*",
        ),
    ),
    (
        SignalType.SHUTDOWN,
        (
            r"shut\w*[\s-]*down",
            rf"shut(?:s|ting)?\s+{GAP}(?:shop|operations|business|cities|offices?|centres|centers"
            r"|units?)",
            r"(?:winds?|winding|wound)\s+(?:up|down)",
            r"ceas\w+\s+operations",
            r"clos\w+\s+down",
            r"insolvency",
            r"bankrupt\w*",
            r"liquidation",
        ),
    ),
    (
        SignalType.HIRING_FREEZE,
        (
            r"hiring\s+freeze",
            # freeze, freezes, freezing, froze, frozen
            rf"fr(?:eez|oz)\w*\s+{GAP}(?:hiring|recruitment|campus)",
            rf"(?:hiring|recruitment)\s+{GAP}(?:frozen|freeze|paused|halted|on\s+hold|suspended)",
            rf"(?:paus\w+|halt\w+|suspend\w+|stop\w+)\s+{GAP}(?:hiring|recruitment)",
            r"skip\w*\s+campus\s+(?:hiring|placements?|recruitment)",
        ),
    ),
    (
        SignalType.LAYOFFS,
        (
            r"lay(?:s|ing)?[\s-]*offs?",
            r"laid\s+off",
            r"job\s+cuts?",
            rf"(?:cut\w*|slash\w*|trim\w*|shed\w*|axe\w*)\s+{GAP}"
            r"(?:jobs|staff|workforce|employees|headcount|roles|positions)",
            r"retrench\w*",
            r"downsiz\w*",
            r"workforce\s+reduction",
            r"pink\s+slips?",
            rf"(?:sack\w*|fir(?:es|ed|ing))\s+{GAP}(?:employees|staff|workers)",
            r"let\s+go\s+of",
        ),
    ),
    (
        SignalType.FUNDING_TROUBLE,
        (
            r"(?:cash|funding|liquidity)\s+(?:crunch|crisis)",
            r"fail\w*\s+to\s+raise",
            r"down\s+round",
            r"running\s+out\s+of\s+(?:cash|money|funds)",
            r"unpaid\s+salar\w+",
            rf"salar(?:y|ies)\s+{GAP}(?:delayed|unpaid|pending|not\s+paid)",
            r"delay\w*\s+salar\w+",
            r"valuation\s+(?:cut|markdown|slashed)",
        ),
    ),
)

# Words that turn the risk phrase after them into a denial ("no layoffs", "denies hiring freeze").
NEGATORS: tuple[str, ...] = (
    r"no",
    r"not",
    r"never",
    r"\w+n['’]t",
    r"den(?:y|ies|ied|ying)",
    r"rul(?:e|es|ed|ing)\s+out",
    r"refut\w+",
    r"dismiss\w+",
    r"quash\w+",
    r"without",
    r"rumou?rs?\s+of",
    r"false\s+reports?\s+of",
)

# Phrases that start with a negator but are not a denial ("no end to layoffs"). They are
# neutralised before the NEGATORS are applied.
NOT_A_DENIAL: tuple[str, ...] = (
    r"no\s+(?:end|let-?up|respite|relief|stopping|pause)(?:\s+(?:to|in|for|from))?",
    r"not\s+the\s+(?:first|last|only)",
    r"not\s+only",
)

# Words that turn the risk phrase before them into a denial ("layoff rumours are baseless").
TRAILING_DENIALS: tuple[str, ...] = (
    r"rumou?rs?",
    r"baseless",
    r"false",
    r"untrue",
    r"denied",
    r"incorrect",
    r"fake",
)

# The company saying offers stand. Evidence against the warning.
REASSURANCE_PATTERNS: tuple[str, ...] = (
    rf"honou?r\w*\s+{GAP}(?:offers?|commitments?)",
    rf"offers?\s+{GAP}(?:stand|stands|remain\s+valid|intact|safe|(?:will|to)\s+be\s+honou?red)",
    rf"(?:on-?board\w*|joining\s+dates?|joining)\s+{GAP}"
    r"(?:on\s+track|on\s+schedule|as\s+planned|as\s+scheduled|unchanged)",
    rf"on-?board\w*\s+all\s+{GAP}(?:freshers|offer\s+holders|candidates|graduates|hires)",
)

# Signs the company is still hiring. Evidence against the warning.
HIRING_ACTIVE_PATTERNS: tuple[str, ...] = (
    rf"(?:to|will|plans?\s+to)\s+hire\s+{GAP}(?:freshers|graduates|engineers|people|employees)",
    r"hiring\s+spree",
    r"ramp\w*\s+up\s+hiring",
    r"(?:campus|fresher)\s+hiring\s+(?:drive|plans?|target)",
    r"step\w*\s+up\s+(?:campus\s+)?hiring",
)
