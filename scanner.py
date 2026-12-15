"""Trust scanner: fetches a site, crawls its policy pages, scores 100 points.

Scoring model (100 points):

    transport    16   HTTPS in use, valid certificate, modern TLS
    headers      12   HSTS, CSP, nosniff, referrer policy, frame options
    content      20   privacy, terms, about and contact pages
    identity     10   title, description, organisation markup, email domain
    privacy       8   third-party tracker load
    reputation   18   domain age (RDAP), Cloudflare, Spamhaus, SURBL
    redirects    16   redirect depth, redirect safety, URL hygiene

Checks that cannot run (network failure, source down) are reported as
``unavailable`` and removed from the denominator, so the score never punishes a
site for our own outages. Every finding carries the evidence it was based on.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import ssl
import time
from dataclasses import asdict, dataclass, field, fields
from datetime import UTC, datetime
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

import reputation
from crawler import PageRecord, crawl_site, page_text
from safety import (
    FetchResult,
    Hop,
    UnsafeUrl,
    is_ip_literal,
    registrable_domain,
    resolve_public_ips,
    safe_fetch,
    tls_details,
    validate_url,
    verified_tls_context,
)

CATEGORIES: dict[str, tuple[str, int]] = {
    "transport": ("Transport & TLS", 16),
    "headers": ("Security headers", 12),
    "content": ("Policies & contact", 20),
    "identity": ("Identity", 10),
    "privacy": ("Trackers", 8),
    "reputation": ("Reputation", 18),
    "redirects": ("Redirects & URL", 16),
}

SECURITY_HEADERS = (
    ("hsts", "strict-transport-security", "Strict-Transport-Security", 4,
     "Tells browsers to refuse plain HTTP for this domain."),
    ("csp", "content-security-policy", "Content-Security-Policy", 3,
     "Restricts which scripts may run, blunting injection attacks."),
    ("xcto", "x-content-type-options", "X-Content-Type-Options", 2,
     "Stops browsers from MIME-sniffing responses."),
    ("referrer", "referrer-policy", "Referrer-Policy", 1,
     "Limits how much URL data leaks to third parties."),
    ("xfo", "x-frame-options", "X-Frame-Options", 2,
     "Blocks clickjacking by refusing to be framed."),
)
BLOCKLIST_CHECKS = (
    ("cloudflare", "blocklist-cf", "Cloudflare malware/phishing list", 4),
    ("quad9", "blocklist-quad9", "Quad9 malware/phishing list", 2),
    ("spamhaus", "blocklist-spamhaus", "Spamhaus DBL", 2),
    ("surbl", "blocklist-surbl", "SURBL", 2),
)
REFERRER_POLICIES = {
    "no-referrer", "no-referrer-when-downgrade", "origin", "origin-when-cross-origin",
    "same-origin", "strict-origin", "strict-origin-when-cross-origin", "unsafe-url",
}
SCRIPT_POLICY_DIRECTIVES = {"default-src", "script-src", "script-src-elem", "script-src-attr"}

TRACKERS = {
    "google-analytics.com": "Google Analytics",
    "googletagmanager.com": "Google Tag Manager",
    "doubleclick.net": "Google Ads",
    "facebook.net": "Meta Pixel",
    "facebook.com/tr": "Meta Pixel",
    "hotjar.com": "Hotjar",
    "segment.com": "Segment",
    "segment.io": "Segment",
    "mixpanel.com": "Mixpanel",
    "amplitude.com": "Amplitude",
    "clarity.ms": "Microsoft Clarity",
    "criteo.com": "Criteo",
    "adnxs.com": "AppNexus",
    "tiktok.com": "TikTok Pixel",
    "snap.licdn.com": "LinkedIn Insight",
    "hubspot.com": "HubSpot",
    "intercom.io": "Intercom",
    "fullstory.com": "FullStory",
}

BRAND_DOMAINS = {
    "paypal": "paypal.com", "apple": "apple.com", "icloud": "icloud.com",
    "google": "google.com", "gmail": "gmail.com", "microsoft": "microsoft.com",
    "outlook": "outlook.com", "amazon": "amazon.com", "netflix": "netflix.com",
    "facebook": "facebook.com", "instagram": "instagram.com", "whatsapp": "whatsapp.com",
    "coinbase": "coinbase.com", "binance": "binance.com", "metamask": "metamask.io",
    "chase": "chase.com", "wellsfargo": "wellsfargo.com", "bankofamerica": "bankofamerica.com",
    "citibank": "citibank.com", "hsbc": "hsbc.com", "dhl": "dhl.com", "fedex": "fedex.com",
    "usps": "usps.com", "steam": "steampowered.com", "linkedin": "linkedin.com",
    "dropbox": "dropbox.com", "adobe": "adobe.com", "spotify": "spotify.com",
    "venmo": "venmo.com", "cashapp": "cash.app", "zelle": "zellepay.com",
}

# Other registrable domains the brand owners themselves run.
# ponytail: hand-maintained. A brand label on a root missing here fails URL hygiene, and
# is capped only with a second signal (see _imitation_finding). Extend when a real host is misflagged.
BRAND_OWNED_ROOTS = frozenset(BRAND_DOMAINS.values()) | {
    "live.com", "office.com", "office365.com", "google-analytics.com", "googleblog.com",
    "google.github.io", "microsoft.github.io", "facebook.github.io", "amazon-adsystem.com",
    "icloud-content.com", "apple-cloudkit.com", "instagram-engineering.com", "adobelogin.com",
    "paypal.me", "steamcommunity.com",
}
# Country suffixes under which a brand-named domain (amazon.in, google.co.uk) is taken to be
# the brand's own. ponytail: major markets, not per brand; under any other suffix
# (paypal.xyz, paypal.com.co) the name is a foreign root. Swap for per-brand lists if it misfires.
BRAND_COUNTRY_SUFFIXES = frozenset({
    "at", "be", "ca", "ch", "cn", "de", "dk", "es", "fi", "fr", "ie", "in", "it", "jp", "nl",
    "no", "pl", "pt", "se", "sg", "ae", "sa", "eg",
    "co.in", "co.jp", "co.kr", "co.nz", "co.uk", "co.za",
    "com.au", "com.br", "com.hk", "com.mx", "com.sg", "com.tr",
})

PHISHY_WORDS = (
    "login", "signin", "sign-in", "verify", "verification", "secure", "account",
    "update", "billing", "wallet", "recovery", "unlock", "confirm", "password",
)

# Characters phishers swap in for letters. "1" stands for either l or i.
HOMOGLYPHS = (("0", "o"), ("3", "e"), ("5", "s"), ("rn", "m"), ("vv", "w"))
TYPO_MIN_BRAND_LEN = 5  # shorter brands (dhl, usps, hsbc) are one edit away from too many real names
ORG_TYPES = frozenset({"Organization", "Corporation", "LocalBusiness", "OnlineStore"})
JSON_LD_MAX_DEPTH = 8

# Hard ceilings applied after normalisation: (limit, reason).
CAP_BLOCKLISTED = 20
CAP_IMPERSONATION = 35
CAP_UNREACHABLE = 30
CAP_THIN_EVIDENCE = 70
MIN_EVIDENCE_POINTS = 55
# Findings that cap the score at CAP_IMPERSONATION when they fail: id -> reason shown to the user.
IMPERSONATION_FINDINGS = {
    "impersonation": "Brand impersonation",
    "brand-lookalike": "Hostname imitates a known brand",
}
YOUNG_DOMAIN_DAYS = 180

BAIT_ONLY_RE = re.compile("(?:" + "|".join(w.replace("-", "") for w in PHISHY_WORDS) + ")+")
# "Sign in with Google or Apple" offers a federated login; it does not claim to be either brand.
_BRAND_ALT = "|".join(BRAND_DOMAINS)
FEDERATED_RE = re.compile(
    rf"\b(?:with|via|using)\s+(?:your\s+)?(?:{_BRAND_ALT})(?:\s*(?:,|/|or|and)\s*(?:{_BRAND_ALT}))*\b"
)

# Anti-bot interstitials served instead of the site. Scoring one as the site would
# fail every content check, so the page-derived checks become unavailable instead.
# ponytail: hand-maintained marker list; extend when a new vendor shows up in scans.
BOT_CHALLENGE_MARKERS = (
    ("Akamai", ("bm-verify", "triggerinterstitialchallenge", "_abck")),
    ("Cloudflare", ("cf-chl-", "cf_chl_opt", "just a moment...", "attention required! | cloudflare",
                    "/cdn-cgi/challenge-platform/h/")),
    ("PerimeterX", ("px-captcha", "_pxcaptcha", "captcha.px-cdn.net")),
    ("DataDome", ("captcha-delivery.com",)),
    ("Imperva", ("_incapsula_resource", "incapsula incident id")),
    ("AWS WAF", ("awswafintegration", "challenge.compact.js")),
    ("Sucuri", ("sucuri_cloudproxy_js", "sucuri website firewall")),
)
# Real pages can embed challenge scripts too; an interstitial has almost no visible text.
BOT_CHALLENGE_MAX_TEXT = 600

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)[\s.-]?)?\d{3,4}[\s.-]\d{3,4}[\s.-]?\d{0,4}")
ADDRESS_RE = re.compile(
    r"\b\d{1,5}\s+[A-Z][\w.'-]*(?:\s+[\w.'-]+){0,4}\s+"
    r"(?:Street|St|Road|Rd|Avenue|Ave|Boulevard|Blvd|Lane|Ln|Drive|Dr|Way|Place|Pl)\b",
    re.IGNORECASE,
)
REG_NUMBER_RE = re.compile(r"\b(?:VAT|UID|CRN|Company\s+No\.?|Registration\s+No\.?)\s*[:#]?\s*[A-Z0-9-]{6,}", re.IGNORECASE)


@dataclass
class Finding:
    id: str
    label: str
    category: str
    points: float
    max_points: float
    status: str  # pass | partial | fail | unavailable
    evidence: str
    recommendation: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class Report:
    url: str
    final_url: str
    host: str
    domain: str
    score: int
    grade: str
    reachable: bool
    confidence: str
    findings: list[Finding] = field(default_factory=list)
    redirects: list[dict] = field(default_factory=list)
    pages: list[dict] = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    scanned_at: str = ""
    duration_ms: int = 0

    def as_dict(self) -> dict:
        cats = []
        for key, (label, cap) in CATEGORIES.items():
            rows = [f for f in self.findings if f.category == key]
            available = [f for f in rows if f.status != "unavailable"]
            cats.append({
                "id": key,
                "label": label,
                "cap": cap,
                "earned": round(sum(f.points for f in rows), 1),
                "available": round(sum(f.max_points for f in available), 1),
                "unavailable": len(rows) - len(available),
                "status": _rollup(rows),
            })
        payload = asdict(self)
        payload["categories"] = cats
        payload["caps"] = self.meta.get("caps", [])
        payload["issues"] = [
            {"id": f.id, "label": f.label, "severity": _severity(f), "evidence": f.evidence}
            for f in self.findings if f.status in {"fail", "partial"}
        ]
        payload["evidence_count"] = len(self.findings)
        payload["verified_count"] = sum(1 for f in self.findings if f.status != "unavailable")
        return payload

    @classmethod
    def from_dict(cls, data: dict) -> "Report":
        """Rebuild a report from as_dict() output, ignoring the derived keys it adds."""
        known = {f.name for f in fields(cls)} - {"findings"}
        return cls(**{k: v for k, v in data.items() if k in known},
                   findings=[Finding(**f) for f in data.get("findings", [])])


def _severity(finding: Finding) -> str:
    if finding.status != "fail":
        return "low"
    # Zero-point fails are cap triggers (impersonation, lookalikes); blocklists are verdicts on their own.
    if finding.max_points >= 7 or finding.max_points == 0 or finding.id.startswith("blocklist-"):
        return "high"
    return "medium" if finding.max_points >= 4 else "low"


def _rollup(rows: list[Finding]) -> str:
    if not rows:
        return "unavailable"
    statuses = {r.status for r in rows}
    if statuses == {"unavailable"}:
        return "unavailable"
    if "fail" in statuses:
        return "fail"
    if "partial" in statuses:
        return "partial"
    if "unavailable" in statuses:
        return "partial"
    return "pass"


def _available_max(findings: list[Finding]) -> float:
    return sum(f.max_points for f in findings if f.status != "unavailable")


def _raw_score(findings: list[Finding]) -> int:
    available_max = _available_max(findings)
    return round(100 * sum(f.points for f in findings) / available_max) if available_max else 0


def score_caps(findings: list[Finding], home_error: str | None = None) -> list[dict]:
    """Ceilings that actually lowered this score, lowest first: ``{"limit", "reason"}``.

    Points alone cannot express "this site is dangerous": a blocklist listing is
    worth a few points and an impersonation finding none, so those are ceilings.
    """
    caps: list[tuple[int, str]] = []
    listed = [f.label for f in findings if f.id.startswith("blocklist-") and f.status == "fail"]
    if listed:
        caps.append((CAP_BLOCKLISTED, f"Listed by reputation sources: {', '.join(listed)}"))
    for f in findings:
        if f.status == "fail" and f.id in IMPERSONATION_FINDINGS:
            caps.append((CAP_IMPERSONATION, f"{IMPERSONATION_FINDINGS[f.id]}: {f.evidence}"))
    if home_error:
        caps.append((CAP_UNREACHABLE, f"The site could not be reached: {home_error}"))
    elif _available_max(findings) < MIN_EVIDENCE_POINTS:
        caps.append((CAP_THIN_EVIDENCE, "Too few checks could run to trust a higher score"))
    raw = _raw_score(findings)
    return [{"limit": limit, "reason": reason} for limit, reason in sorted(caps) if limit < raw]


def compute_score(findings: list[Finding], home_error: str | None = None) -> tuple[int, str]:
    """Normalise earned points over the checks that actually ran, out of 100.

    Unavailable checks leave the denominator, so our own outages never lower a
    site's score. A thin evidence base is capped instead of trusted, and so is
    a site that is unreachable, blocklisted or imitating a brand (see score_caps).
    """
    available_max = _available_max(findings)
    score = min([_raw_score(findings), *(c["limit"] for c in score_caps(findings, home_error))])
    tls_unknown = any(f.id == "tls" and f.status == "unavailable" for f in findings)
    blocklists = [f for f in findings if f.id in {row[1] for row in BLOCKLIST_CHECKS}]
    missing_reputation = bool(blocklists) and all(f.status == "unavailable" for f in blocklists)
    if home_error or available_max < MIN_EVIDENCE_POINTS:
        confidence = "low"
    else:
        confidence = "high" if available_max >= 80 and not (tls_unknown or missing_reputation) else "medium"
    return score, confidence


def grade_for(score: int) -> str:
    if score >= 90:
        return "A"
    if score >= 80:
        return "B"
    if score >= 65:
        return "C"
    if score >= 50:
        return "D"
    return "F"


async def tls_probe(host: str) -> dict:
    """Handshake against the host's own IP on 443 and read the certificate."""
    info: dict = {"ok": False, "error": "", "issuer": "", "days_left": None, "version": "", "cipher": "", "ip": ""}
    try:
        ips = await resolve_public_ips(host)
        info["ip"] = ips[0]
        ctx = verified_tls_context()
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(ips[0], 443, ssl=ctx, server_hostname=host), timeout=10
        )
        try:
            sslobj = writer.get_extra_info("ssl_object")
            if sslobj is not None:
                info.update(tls_details(sslobj, info["ip"]))
            else:
                info["error"] = "TLS connection did not expose its certificate"
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(writer.wait_closed(), timeout=1)
    except UnsafeUrl as exc:
        info["error"] = str(exc)
    except ssl.CertificateError as exc:  # expired, self-signed, wrong host, untrusted issuer
        info["rejected"] = True
        info["error"] = f"certificate rejected: {exc.__class__.__name__}: {exc}"
    except ssl.SSLError as exc:
        info["error"] = f"TLS handshake failed: {exc.__class__.__name__}: {exc}"
    except (TimeoutError, OSError) as exc:
        info["error"] = f"no TLS handshake possible: {exc.__class__.__name__}"
    return info


def _tls_finding(tls: dict, host: str) -> Finding:
    if tls.get("ok"):
        days = tls.get("days_left")
        status, pts = ("partial", 4) if days is not None and days < 14 else ("pass", 8)
        return Finding(
            "tls", "TLS certificate", "transport", pts, 8, status,
            f"{tls.get('version', 'TLS')} with {tls.get('cipher', 'unknown cipher')}; certificate issued by "
            f"{tls.get('issuer') or 'unknown CA'}, valid for {days} more day(s); handshake with {tls.get('ip')}",
            "" if status == "pass" else "Renew the certificate before it expires.",
        )
    if tls.get("rejected"):
        return Finding(
            "tls", "TLS certificate", "transport", 0, 8, "fail",
            f"{host}:443 presented a certificate browsers would refuse ({tls.get('error')})",
            "Install a valid, unexpired certificate from a trusted CA that covers this hostname.",
        )
    return Finding(
        "tls", "TLS certificate", "transport", 0, 8, "unavailable",
        f"TLS handshake to {host}:443 did not complete ({tls.get('error') or 'unknown error'})",
    )


def _bot_challenge(html: str) -> str:
    """Name of the anti-bot vendor if ``html`` is a challenge page, else ""."""
    if len(page_text(html)[1]) > BOT_CHALLENGE_MAX_TEXT:
        return ""
    lowered = html.lower()
    for vendor, markers in BOT_CHALLENGE_MARKERS:
        if any(marker in lowered for marker in markers):
            return vendor
    return ""


def _header_value(headers: dict[str, str], name: str) -> str:
    value = headers.get(name, "")
    return value if len(value) <= 220 else value[:217] + "..."


def _header_findings(home: FetchResult, https: bool) -> list[Finding]:
    csp = home.headers.get("content-security-policy", "")
    directives = [
        (parts[0], parts[1:])
        for directive in re.split(r"[;,]", csp.lower())
        if (parts := directive.split())
    ]
    script_policy = any(name in SCRIPT_POLICY_DIRECTIVES and "*" not in values for name, values in directives)
    frame_policy = any(name == "frame-ancestors" and values and "*" not in values and
                       "http:" not in values and "https:" not in values for name, values in directives)
    values = {key: home.headers.get(header, "").strip() for key, header, *_ in SECURITY_HEADERS}
    ages = re.findall(r'(?:^|;)\s*max-age\s*=\s*"?([0-9]+)"?\s*(?=;|$)', values["hsts"].lower())
    referrer = [part.strip() for part in values["referrer"].lower().split(",")]
    recognized = [policy for policy in referrer if policy in REFERRER_POLICIES]
    protections = {
        "hsts": https and len(ages) == 1 and bool(ages[0].strip("0")),
        "csp": script_policy,
        "xcto": values["xcto"].lower() == "nosniff",
        "referrer": bool(recognized) and recognized[-1] != "unsafe-url",
        "xfo": frame_policy or values["xfo"].lower() in {"deny", "sameorigin"},
    }
    findings = []
    for key, header, label, cap, meaning in SECURITY_HEADERS:
        value = _header_value(home.headers, header)
        if protections[key]:
            evidence = f"{header}: {value}"
            if key == "xfo" and frame_policy:
                evidence = "Enforcing Content-Security-Policy frame-ancestors directive"
            findings.append(Finding(f"header-{key}", label, "headers", cap, cap, "pass", evidence))
        else:
            observed = f"{header}: {value!r} did not establish the checked protection" if value else f"{header} absent"
            findings.append(Finding(f"header-{key}", label, "headers", 0, cap, "fail",
                                    f"{observed} on {home.final_url} ({meaning})",
                                    f"Configure an effective {label} policy."))
    return findings


def _meta_description(soup: BeautifulSoup) -> str:
    for attrs in ({"name": "description"}, {"property": "og:description"}):
        tag = soup.find("meta", attrs=attrs)
        if tag and tag.get("content"):
            return tag["content"].strip()
    return ""


def _collect_trackers(soup: BeautifulSoup, base_url: str) -> tuple[list[str], int]:
    sources = [tag["src"] for tag in soup.find_all(("script", "iframe"), src=True)]
    inline = [
        url for script in soup.find_all("script", src=False)
        for url in re.findall(r"""['"]((?:https?:)?//[^'"\s]+)['"]""", script.get_text()[:4000])
    ]
    base_host = urlparse(base_url).hostname
    vendors: set[str] = set()
    for source in [*sources, *inline]:
        try:
            parsed = urlparse(urljoin(base_url, source))
            host = (parsed.hostname or "").rstrip(".")
        except ValueError:
            continue
        if parsed.scheme not in {"http", "https"} or host == base_host:
            continue
        for signature, vendor in TRACKERS.items():
            tracker_host, _, tracker_path = signature.partition("/")
            if host != tracker_host and not host.endswith("." + tracker_host):
                continue
            path = "/" + tracker_path
            if not tracker_path or parsed.path.rstrip("/") == path or parsed.path.startswith(path + "/"):
                vendors.add(vendor)
    return sorted(vendors), len(sources)


def _contact_details(text: str) -> dict:
    emails = sorted(set(EMAIL_RE.findall(text)))
    phones = [p for p in set(PHONE_RE.findall(text)) if 9 <= len(re.sub(r"\D", "", p)) <= 15]
    addresses = [a.strip() for a in set(ADDRESS_RE.findall(text))]
    return {"emails": emails[:5], "phones": sorted(phones)[:3], "addresses": addresses[:3]}


def _find_org(node: object, depth: int = 0) -> tuple[str, dict] | None:
    """Depth-first search of parsed JSON-LD for the first organisation: (type, object)."""
    if depth > JSON_LD_MAX_DEPTH:
        return None
    if isinstance(node, dict):
        types = node.get("@type")
        types = types if isinstance(types, list) else [types]
        for kind in types:
            if isinstance(kind, str) and kind in ORG_TYPES:
                return kind, node
        children: list = list(node.values())
    elif isinstance(node, list):
        children = node
    else:
        return None
    for child in children:
        found = _find_org(child, depth + 1)
        if found:
            return found
    return None


def _has_org_markup(soup: BeautifulSoup) -> str:
    for block in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            data = json.loads(block.string or block.get_text() or "")
        except (json.JSONDecodeError, RecursionError):
            continue
        found = _find_org(data)
        if found:
            kind, org = found
            name = org.get("name") or org.get("@id") or "organization"
            return f"schema.org {kind} markup present ({name})"
    return ""


def _edit_distance_is_one(a: str, b: str) -> bool:
    """True when one insertion, deletion or substitution turns a into b."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = next((k for k in range(len(a)) if a[k] != b[k]), len(a))
    return a[i + 1:] == b[i + 1:] if len(a) == len(b) else a[i:] == b[i + 1:]


def _deglyph(label: str) -> set[str]:
    """The label read the way the eye reads it: digit and letter-pair lookalikes undone."""
    for fake, real in HOMOGLYPHS:
        label = label.replace(fake, real)
    return {label.replace("1", "l"), label.replace("1", "i")}


def _owns_brand_name(root: str, brand: str) -> bool:
    """amazon.in or google.co.in: the registrable name is the brand, under a country suffix.

    Anyone can register the name under a generic suffix (paypal.xyz) or as a tenant
    of a shared host (paypal.vercel.app), so those never qualify.
    """
    name, _, suffix = root.partition(".")
    return name == brand and suffix in BRAND_COUNTRY_SUFFIXES


def _lookalike(name: str) -> tuple[str, bool]:
    """Compare a registrable name label with every brand: (signal, is_major)."""
    if name in BRAND_DOMAINS:
        return "", False
    readings = _deglyph(name)
    for brand in BRAND_DOMAINS:
        if brand in readings:
            return f"lookalike of the '{brand}' brand: '{name}' swaps in look-alike characters", True
        for reading in readings | {name}:
            # Only bait words may surround the brand, so "purchase-update" is not a 'chase' lookalike.
            rest = re.sub(r"[^a-z]", "", reading.replace(brand, "", 1))
            if brand in reading and BAIT_ONLY_RE.fullmatch(rest):
                return f"lookalike of the '{brand}' brand: '{name}' wraps it in credential bait words", True
    for brand in BRAND_DOMAINS:
        # ponytail: one edit also hits real names (email/gmail, stream/steam), so it only
        # costs points and never caps. Promote to major if a dictionary allowlist is added.
        if len(brand) >= TYPO_MIN_BRAND_LEN and _edit_distance_is_one(name, brand):
            return f"domain name '{name}' is one character away from the '{brand}' brand", False
    return "", False


def _brand_imitation(host: str) -> tuple[str, str]:
    """(signal, kind) when the host borrows a brand it does not own.

    kind is "label" (a brand as a hostname label on someone else's domain),
    "lookalike" (the registrable name is a disguised brand), "typo" (one edit away) or "".
    """
    root = registrable_domain(host)
    if root in BRAND_OWNED_ROOTS or is_ip_literal(host):
        return "", ""
    for brand, official in BRAND_DOMAINS.items():
        if _owns_brand_name(root, brand):
            continue
        if any(
            label == brand
            or label.startswith((brand + "-", brand + "_"))
            or label.endswith("-" + brand)
            for label in host.split(".")
        ):
            return (f"hostname label impersonates the '{brand}' brand while the registrable domain "
                    f"is {root}, not {official}"), "label"
    signal, major = _lookalike(root.split(".")[0])
    return signal, ("lookalike" if major else "typo") if signal else ""


def _imitation_finding(host: str, has_password: bool, young: bool) -> Finding | None:
    """The finding that caps the score when the host poses as a brand, or None.

    A disguised brand name (paypa1.com) is enough on its own. A plain brand label on
    someone else's domain is also how apple.stackexchange.com is built, so it only
    caps with a second signal; alone it just fails URL hygiene.
    """
    signal, kind = _brand_imitation(host)
    backing = [text for present, text in (
        (any(word in host for word in PHISHY_WORDS), "credential bait words in the hostname"),
        (has_password, "a password field on the page"),
        (young, f"a domain registered under {YOUNG_DOMAIN_DAYS} days ago"),
    ) if present]
    if kind == "lookalike" or (kind == "label" and backing):
        return Finding("brand-lookalike", "Brand lookalike host", "redirects", 0, 0, "fail",
                       signal + (f", together with {' and '.join(backing)}" if backing else ""),
                       "If this is not the brand's real site, do not enter credentials.")
    return None


def _url_hygiene(url: str, domain: str) -> tuple[float, list[str]]:
    """Return (points out of 6, list of suspicious signals with evidence)."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    signals: list[str] = []
    major = False
    if is_ip_literal(host):
        signals.append(f"host is a raw IP address ({host}) instead of a domain name")
        major = True
    if host.startswith("xn--") or any(label.startswith("xn--") for label in host.split(".")):
        signals.append(f"punycode host ({host}) can disguise lookalike characters")
        major = True
    if any(ch for ch in host if ord(ch) > 127):
        signals.append(f"non-ASCII characters in host ({host})")
        major = True
    labels = host.split(".")
    hyphenated = [label for label in labels if label.count("-") >= 2]
    if hyphenated:
        signals.append(f"multi-hyphen label ({hyphenated[0]}) typical of throwaway domains")
    if len(labels) > 4:
        signals.append(f"{len(labels)} labels in the hostname (unusually deep subdomain nesting)")
    root = registrable_domain(host)
    name = root.split(".")[0]
    brand_signal, brand_kind = _brand_imitation(host)
    if brand_signal:
        signals.append(brand_signal)
        major = major or brand_kind != "typo"
    subdomain = host[: -len(domain)] if host.endswith(domain) and host != domain else ""
    for word in PHISHY_WORDS:
        if word in subdomain:
            signals.append(f"credential bait word '{word}' in the hostname ({subdomain.rstrip('.')})")
            break
        if word in name and root not in BRAND_OWNED_ROOTS:
            signals.append(f"credential bait word '{word}' in the domain name ({root})")
            break
    if parsed.port and parsed.port not in (80, 443):
        signals.append(f"non-standard port {parsed.port}")
    if len(parsed.query) > 120 and re.search(r"[A-Za-z0-9+/=]{40,}", parsed.query):
        signals.append("long encoded query string, often used to hide a target URL")
    if major:
        return 0.0, signals
    if signals:
        return 3.0, signals
    return 6.0, []


def _redirect_hops(hops: list[Hop]) -> list[Hop]:
    """A redirect is a hop that answered 3xx with a Location; the final 200 is not one."""
    return [h for h in hops if h.location and 300 <= h.status < 400]


def _redirect_findings(hops: list, home: FetchResult) -> list[Finding]:
    if home.error and not hops:
        return [
            Finding("redirect-depth", "Redirect depth", "redirects", 0, 6, "unavailable", home.error),
            Finding("redirect-safety", "Redirect safety", "redirects", 0, 4, "unavailable", home.error),
        ]
    redirects = _redirect_hops(hops)
    depth = len(redirects)
    evidence = " -> ".join(f"{h.url} [{h.status}]" for h in redirects) if redirects else (
        f"{home.final_url} answered directly (HTTP {home.status})"
    )
    if depth <= 2:
        depth_finding = Finding("redirect-depth", "Redirect depth", "redirects", 6, 6, "pass",
                                f"{depth} redirect(s): {evidence}")
    elif depth <= 4:
        depth_finding = Finding("redirect-depth", "Redirect depth", "redirects", 3, 6, "partial",
                                f"{depth} redirects before the final page: {evidence}",
                                "Reduce the chain to a single hop.")
    else:
        depth_finding = Finding("redirect-depth", "Redirect depth", "redirects", 0, 6, "fail",
                                f"{depth} redirects before the final page: {evidence}",
                                "Collapse the redirect chain.")

    problems: list[str] = []
    for hop in redirects:
        if hop.location:
            if hop.url.startswith("https://") and hop.location.startswith("http://"):
                problems.append(f"{hop.url} downgrades to plain HTTP at {hop.location}")
            src_domain = registrable_domain(urlparse(hop.url).hostname or "")
            dst_domain = registrable_domain(urlparse(hop.location).hostname or "")
            if src_domain != dst_domain:
                problems.append(f"cross-domain hop {src_domain} -> {dst_domain}")
            if is_ip_literal(urlparse(hop.location).hostname or ""):
                problems.append(f"redirects to a bare IP address ({hop.location})")
    if not redirects:
        safety = Finding("redirect-safety", "Redirect safety", "redirects", 4, 4, "pass",
                         "No redirect was followed, so nothing could bounce the browser elsewhere.")
    elif problems:
        safety = Finding("redirect-safety", "Redirect safety", "redirects", 0, 4, "fail",
                         "; ".join(problems), "Keep redirects on the same domain and always over HTTPS.")
    else:
        safety = Finding("redirect-safety", "Redirect safety", "redirects", 4, 4, "pass",
                         "Every hop stayed on the same registrable domain and kept HTTPS.")

    return [depth_finding, safety]


async def _gather_scan_evidence(
    home: FetchResult, final_url: str, host: str, domain: str, crawl: bool,
) -> tuple[dict, list[PageRecord], dict[str, reputation.ReputationResult]]:
    async with asyncio.TaskGroup() as tasks:
        tls_task = tasks.create_task(tls_probe(host)) if host and not home.tls else None
        pages_task = tasks.create_task(crawl_site(final_url, home, home.body)) if crawl else None
        reputation_task = tasks.create_task(reputation.gather_reputation(domain)) if domain else None
    tls = tls_task.result() if tls_task else home.tls or {"ok": False, "error": "no host"}
    return tls, pages_task.result() if pages_task else [], reputation_task.result() if reputation_task else {}


async def scan(raw_url: str) -> Report:
    started = time.perf_counter()
    url = validate_url(raw_url)
    home = await safe_fetch(url)
    if home.error_kind == "blocked":
        raise UnsafeUrl(home.error or "URL rejected")

    final_url = home.final_url or url
    host = (urlparse(final_url).hostname or "").lower()
    domain = registrable_domain(host)
    findings: list[Finding] = []
    meta: dict = {"tls": {}, "contact": {}, "trackers": [], "sources": []}
    redirects = _redirect_hops(home.hops)
    has_password = False
    is_html = not home.error and "html" in home.content_type
    challenge = _bot_challenge(home.body) if is_html else ""
    readable_page = is_html and not challenge and 200 <= home.status < 300
    tls, pages, reputation_data = await _gather_scan_evidence(home, final_url, host, domain, readable_page)

    # ---- transport -------------------------------------------------------
    meta["tls"] = tls
    https = final_url.startswith("https://")
    if home.error and not home.status and not tls.get("rejected"):
        findings.append(Finding("https", "HTTPS", "transport", 0, 8, "unavailable",
                                f"Could not confirm the scheme: {home.error}"))
    elif home.error and not home.status and tls.get("rejected") and https:
        findings.append(Finding("https", "HTTPS", "transport", 0, 8, "fail",
                                "HTTPS did not complete with a trusted certificate."))
    else:
        findings.append(Finding(
            "https", "HTTPS", "transport", 8 if https else 0, 8,
            "pass" if https else "fail",
            f"Final URL is {final_url}" + (f" after {len(redirects)} redirect(s)" if redirects else ""),
            "" if https else "Serve the site over HTTPS only.",
        ))
    findings.append(_tls_finding(tls, host))

    # ---- URL (needs no page) ---------------------------------------------
    hygiene_pts, hygiene_signals = _url_hygiene(final_url, domain)
    if hygiene_signals:
        findings.append(Finding("url-hygiene", "URL hygiene", "redirects", hygiene_pts, 6,
                                "fail" if hygiene_pts == 0 else "partial",
                                "; ".join(hygiene_signals), "Use a clean domain name without brand or bait words."))
    else:
        findings.append(Finding("url-hygiene", "URL hygiene", "redirects", 6, 6, "pass",
                                f"Final host {host} shows no IP literal, punycode, brand impersonation or bait words"))

    # ---- headers + page-derived checks -----------------------------------
    meta["bot_challenge"] = challenge
    if not readable_page:
        why = home.error or (
            f"the site answered with a bot-check page ({challenge}) instead of its content" if challenge
            else f"the site returned HTTP {home.status} for this page" if home.status >= 400
            else f"response content-type was {home.content_type or 'missing'}"
        )
        if not home.error and not challenge and 200 <= home.status < 300:
            findings.extend(_header_findings(home, https))
        else:
            for key, _, label, cap, _ in SECURITY_HEADERS:
                findings.append(Finding(f"header-{key}", label, "headers", 0, cap, "unavailable",
                                        f"Headers unavailable: {why}"))
        for cid, label, cap in (("privacy-page", "Privacy policy", 7), ("terms-page", "Terms of service", 5),
                                 ("about-page", "About page", 3), ("contact-page", "Contact page", 3),
                                 ("contact-details", "Contact details", 2)):
            findings.append(Finding(cid, label, "content", 0, cap, "unavailable", f"Crawl skipped: {why}"))
        for cid, label, cap in (("title", "Page title", 3), ("description", "Meta description", 2),
                                ("org-markup", "Organization markup", 3), ("email-domain", "Email domain", 2)):
            findings.append(Finding(cid, label, "identity", 0, cap, "unavailable", f"No HTML to inspect: {why}"))
        findings.append(Finding("trackers", "Third-party trackers", "privacy", 0, 8, "unavailable", f"No HTML to inspect: {why}"))
    else:
        soup = BeautifulSoup(home.body, "html.parser")
        findings.extend(_header_findings(home, https))

        description = _meta_description(soup)
        title = soup.title.get_text(strip=True) if soup.title else ""
        page_by_kind: dict[str, PageRecord] = {}
        for page in pages:
            if page.relevant:
                page_by_kind.setdefault(page.kind, page)

        for kind, cid, label, cap in (
            ("privacy", "privacy-page", "Privacy policy", 7),
            ("terms", "terms-page", "Terms of service", 5),
            ("about", "about-page", "About page", 3),
            ("contact", "contact-page", "Contact page", 3),
        ):
            page = page_by_kind.get(kind)
            attempted = [p for p in pages if p.kind == kind]
            if page:
                via = "linked from the homepage" if page.discovered_via == "link" else "found by probing a common path"
                findings.append(Finding(cid, label, "content", cap, cap, "pass",
                                        f"{page.url} (HTTP {page.status}, {len(page.text):,} chars of text, {via})"))
            elif attempted and all(p.error for p in attempted):
                findings.append(Finding(cid, label, "content", 0, cap, "unavailable",
                                        f"Could not load {attempted[0].url}: {attempted[0].error}"))
            else:
                checked = ", ".join(p.url for p in attempted) or "no candidate URL"
                findings.append(Finding(cid, label, "content", 0, cap, "fail",
                                        f"No usable {label.lower()} found (checked {checked})",
                                        f"Publish a {label.lower()} page and link it from the footer."))

        all_text = " ".join([home.body and page_text(home.body)[1], *(p.text for p in pages)])
        contact = _contact_details(all_text)
        meta["contact"] = contact
        if not contact["emails"] and not contact["phones"] and not contact["addresses"]:
            findings.append(Finding("contact-details", "Contact details", "content", 0, 2, "fail",
                                    "No email address, phone number or street address found on the homepage or crawled pages",
                                    "Publish at least one verifiable contact channel."))
        else:
            found = []
            if contact["emails"]:
                found.append(f"email {', '.join(contact['emails'][:2])}")
            if contact["phones"]:
                found.append(f"phone {contact['phones'][0]}")
            if contact["addresses"]:
                found.append(f"address {contact['addresses'][0]}")
            pts = 2 if (contact["emails"] or contact["phones"]) and contact["addresses"] else 1
            findings.append(Finding("contact-details", "Contact details", "content", pts, 2,
                                    "pass" if pts == 2 else "partial", "Found " + "; ".join(found)))

        vendors, script_count = _collect_trackers(soup, final_url)
        meta["trackers"] = vendors
        if not vendors:
            findings.append(Finding("trackers", "Third-party trackers", "privacy", 8, 8, "pass",
                                    f"No known tracker in {script_count} external script(s)"))
        elif len(vendors) <= 2:
            findings.append(Finding("trackers", "Third-party trackers", "privacy", 5, 8, "partial",
                                    f"{len(vendors)} tracker vendor(s) in {script_count} external script(s): {', '.join(vendors)}",
                                    "Drop trackers you do not strictly need."))
        else:
            findings.append(Finding("trackers", "Third-party trackers", "privacy", 0, 8, "fail",
                                    f"{len(vendors)} tracker vendors in {script_count} external script(s): {', '.join(vendors)}",
                                    "Reduce third-party tracking."))

        title_status = "pass" if 3 <= len(title) <= 120 else ("partial" if title else "fail")
        title_preview = title[:240] + ("…" if len(title) > 240 else "")
        findings.append(Finding("title", "Page title", "identity", {"pass": 3, "partial": 1.5, "fail": 0}[title_status], 3,
                                title_status, f"<title> is {title_preview!r} ({len(title)} characters)"
                                if title else "No <title> element"))
        findings.append(Finding("description", "Meta description", "identity", 2 if description else 0, 2,
                                "pass" if description else "fail",
                                f"<meta name=description> is {description[:160]!r}" if description else
                                "No meta description or og:description"))

        org = _has_org_markup(soup)
        findings.append(Finding("org-markup", "Organization markup", "identity", 3 if org else 0, 3,
                                "pass" if org else "fail",
                                org or "No schema.org Organization/LocalBusiness JSON-LD on the homepage",
                                "Add Organization JSON-LD with legal name and address."))

        email_domain_pts = 0
        email_note = "No email address found to compare"
        email_status = "unavailable"
        if contact["emails"]:
            matching = [e for e in contact["emails"] if registrable_domain(e.split("@")[-1]) == domain]
            if matching:
                email_domain_pts, email_status = 2, "pass"
                email_note = f"Email {matching[0]} uses the site's own domain {domain}"
            else:
                email_domain_pts, email_status = 1, "partial"
                email_note = f"Emails found ({', '.join(contact['emails'][:2])}) are on free or foreign domains, not {domain}"
        findings.append(Finding("email-domain", "Email domain", "identity", email_domain_pts, 2, email_status, email_note))

        has_password = bool(soup.find("input", attrs={"type": "password"}))
        impersonation = _impersonation(soup, host, title)
        if impersonation:
            findings.append(Finding("impersonation", "Brand impersonation", "redirects", 0, 0, "fail",
                                    impersonation, "If this is not the brand's real site, do not enter credentials."))

    # ---- redirects -------------------------------------------------------
    findings.extend(_redirect_findings(home.hops, home))

    # ---- reputation ------------------------------------------------------
    meta["reputation"] = {k: {"available": v.available, "summary": v.summary, "evidence": v.evidence, "data": v.data}
                          for k, v in reputation_data.items()}
    age = reputation_data.get("age")
    days = age.data.get("age_days") if age is not None and age.available else None
    if type(days) is not int or days < 0:
        findings.append(Finding("domain-age", "Domain age", "reputation", 0, 8, "unavailable",
                                age.evidence if age else "Domain age lookup did not run"))
    else:
        pts = 8 if days >= 730 else (4 if days >= YOUNG_DOMAIN_DAYS else 0)
        findings.append(Finding("domain-age", "Domain age", "reputation", pts, 8,
                                "pass" if pts == 8 else ("partial" if pts else "fail"), age.evidence,
                                "" if pts == 8 else "Young domains carry more risk; check the operator."))
    for key, cid, label, cap in BLOCKLIST_CHECKS:
        entry = reputation_data.get(key)
        if entry is None:
            findings.append(Finding(cid, label, "reputation", 0, cap, "unavailable", "Source did not run"))
            continue
        if not entry.available:
            findings.append(Finding(cid, label, "reputation", 0, cap, "unavailable", entry.evidence))
            continue
        listed = entry.data.get("listed")
        if not isinstance(listed, bool):
            findings.append(Finding(cid, label, "reputation", 0, cap, "unavailable",
                                    "Reputation source did not return a conclusive verdict"))
            continue
        findings.append(Finding(cid, label, "reputation", 0 if listed else cap, cap,
                                "fail" if listed else "pass", entry.evidence,
                                "Request removal or avoid this site." if listed else ""))

    young = any(f.id == "domain-age" and f.status == "fail" for f in findings)
    lookalike = _imitation_finding(host, has_password, young)
    if lookalike:
        findings.append(lookalike)

    # ---- score -----------------------------------------------------------
    score, confidence = compute_score(findings, home.error)
    meta["caps"] = score_caps(findings, home.error)

    return Report(
        url=url,
        final_url=final_url,
        host=host,
        domain=domain,
        score=score,
        grade=grade_for(score),
        reachable=home.error is None,
        confidence=confidence,
        findings=findings,
        redirects=[h.as_dict() for h in redirects],
        pages=[p.as_dict() for p in pages],
        meta={**meta, "home": {"status": home.status, "error": home.error,
                               "resolved_ip": home.resolved_ip, "content_type": home.content_type}},
        scanned_at=datetime.now(UTC).isoformat(timespec="seconds"),
        duration_ms=int((time.perf_counter() - started) * 1000),
    )


def _impersonation(soup: BeautifulSoup, host: str, title: str) -> str:
    claimed = FEDERATED_RE.sub(" ", title.lower())
    root = registrable_domain(host)
    for brand, official in BRAND_DOMAINS.items():
        # Whole words only: "Pineapple Express" and "Purchase orders" name no brand.
        if not re.search(rf"\b{brand}\b", claimed):
            continue
        if root in BRAND_OWNED_ROOTS or _owns_brand_name(root, brand):
            return ""
        has_password = bool(soup.find("input", attrs={"type": "password"}))
        if has_password:
            return (f"Page titled {title!r} presents a password field while being served from {root}, "
                    f"not {official} — a classic credential-phishing pattern")
    return ""
