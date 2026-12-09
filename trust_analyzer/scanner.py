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
import re
import ssl
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from . import reputation
from .crawler import PageRecord, crawl_site, page_text
from .safety import FetchResult, is_ip_literal, registrable_domain, resolve_public_ips, safe_fetch, validate_url, UnsafeUrl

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

PHISHY_WORDS = (
    "login", "signin", "sign-in", "verify", "verification", "secure", "account",
    "update", "billing", "wallet", "recovery", "unlock", "confirm", "password",
)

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
        payload["issues"] = [
            {"id": f.id, "label": f.label, "severity": _severity(f), "evidence": f.evidence}
            for f in self.findings if f.status in {"fail", "partial"}
        ]
        payload["evidence_count"] = len(self.findings)
        payload["verified_count"] = sum(1 for f in self.findings if f.status != "unavailable")
        return payload


def _severity(finding: Finding) -> str:
    if finding.max_points >= 7 and finding.status == "fail":
        return "high"
    if finding.status == "fail":
        return "medium"
    return "low"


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


def compute_score(findings: list[Finding], home_error: str | None = None) -> tuple[int, str]:
    """Normalise earned points over the checks that actually ran, out of 100.

    Unavailable checks leave the denominator, so our own outages never lower a
    site's score. A thin evidence base is capped instead of trusted.
    """
    available_max = sum(f.max_points for f in findings if f.status != "unavailable")
    earned = sum(f.points for f in findings)
    score = round(100 * earned / available_max) if available_max else 0
    if not home_error and available_max < 55:
        score = min(score, 70)
    if home_error:
        score = min(score, 30)
    confidence = "high" if available_max >= 80 else ("medium" if available_max >= 55 else "low")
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
        ctx = ssl.create_default_context()
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(ips[0], 443, ssl=ctx, server_hostname=host), timeout=10
        )
        try:
            sslobj = writer.get_extra_info("ssl_object")
            info["version"] = sslobj.version() or ""
            cipher = sslobj.cipher()
            info["cipher"] = cipher[0] if cipher else ""
            cert = sslobj.getpeercert() or {}
            issuer = dict(x[0] for x in cert.get("issuer", ()))
            info["issuer"] = issuer.get("organizationName") or issuer.get("commonName") or "unknown issuer"
            not_after = datetime.strptime(cert["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
            info["days_left"] = (not_after - datetime.now(timezone.utc)).days
            info["ok"] = True
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:  # noqa: BLE001
                pass
    except UnsafeUrl as exc:
        info["error"] = str(exc)
    except (ssl.SSLError, ssl.CertificateError) as exc:
        info["error"] = f"certificate rejected: {exc.__class__.__name__}: {exc}"
    except (asyncio.TimeoutError, OSError) as exc:
        info["error"] = f"no TLS handshake possible: {exc.__class__.__name__}"
    return info


def _header_value(headers: dict[str, str], name: str) -> str:
    value = headers.get(name, "")
    return value if len(value) <= 220 else value[:217] + "..."


def _meta_description(soup: BeautifulSoup) -> str:
    for attrs in ({"name": "description"}, {"property": "og:description"}):
        tag = soup.find("meta", attrs=attrs)
        if tag and tag.get("content"):
            return tag["content"].strip()
    return ""


def _collect_trackers(soup: BeautifulSoup, base_url: str) -> tuple[list[str], int]:
    sources: list[str] = []
    for script in soup.find_all("script", src=True):
        sources.append(script["src"].lower())
    for iframe in soup.find_all("iframe", src=True):
        sources.append(iframe["src"].lower())
    inline = " ".join(s.get_text()[:4000] for s in soup.find_all("script", src=False)).lower()
    vendors: set[str] = set()
    for needle, vendor in TRACKERS.items():
        hay = sources if "/" in needle else [*sources, inline]
        if any(needle in src for src in hay) or (needle in inline and needle not in {"google-analytics.com", "hotjar.com"}):
            vendors.add(vendor)
    return sorted(vendors), len(sources)


def _contact_details(text: str) -> dict:
    emails = sorted(set(EMAIL_RE.findall(text)))
    phones = [p for p in set(PHONE_RE.findall(text)) if 9 <= len(re.sub(r"\D", "", p)) <= 15]
    addresses = [a.strip() for a in set(ADDRESS_RE.findall(text))]
    return {"emails": emails[:5], "phones": sorted(phones)[:3], "addresses": addresses[:3]}


def _has_org_markup(soup: BeautifulSoup) -> str:
    import json
    for block in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = block.string or block.get_text() or ""
        for candidate in re.findall(r"\{.*?\}", raw, re.DOTALL)[:20]:
            try:
                data = json.loads(candidate)
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict) and data.get("@type") in {"Organization", "Corporation", "LocalBusiness", "OnlineStore"}:
                name = data.get("name") or data.get("@id") or "organization"
                return f"schema.org {data['@type']} markup present ({name})"
    return ""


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
    for brand, official in BRAND_DOMAINS.items():
        if root == official:
            continue
        if any(
            label == brand
            or label.startswith(brand + "-")
            or label.startswith(brand + "_")
            or label.endswith("-" + brand)
            for label in labels
        ):
            signals.append(
                f"hostname label impersonates the '{brand}' brand while the registrable domain is {root}, not {official}"
            )
            major = True
            break
    for word in PHISHY_WORDS:
        subdomain = host[: -len(domain)] if host.endswith(domain) and host != domain else ""
        if word in subdomain:
            signals.append(f"credential bait word '{word}' in the hostname ({subdomain.rstrip('.')})")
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


def _redirect_findings(hops: list, home: FetchResult) -> list[Finding]:
    # A redirect is a hop that answered 3xx with a Location; the final 200 is not one.
    redirects = [h for h in hops if h.location and 300 <= h.status < 400]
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

    # ---- transport -------------------------------------------------------
    tls = await tls_probe(host) if host else {"ok": False, "error": "no host"}
    meta["tls"] = tls
    https = final_url.startswith("https://")
    if home.error and home.error_kind in {"timeout", "network", "dns"} and not https:
        findings.append(Finding("https", "HTTPS", "transport", 0, 8, "unavailable",
                                f"Could not confirm the scheme: {home.error}"))
    else:
        findings.append(Finding(
            "https", "HTTPS", "transport", 8 if https else 0, 8,
            "pass" if https else "fail",
            f"Final URL is {final_url}" + (f" after {len(home.hops)} redirect(s)" if home.hops else ""),
            "" if https else "Serve the site over HTTPS only.",
        ))
    if tls.get("ok"):
        days = tls.get("days_left")
        if days is not None and days < 14:
            status, pts = "partial", 4
        else:
            status, pts = "pass", 8
        findings.append(Finding(
            "tls", "TLS certificate", "transport", pts, 8, status,
            f"{tls.get('version', 'TLS')} with {tls.get('cipher', 'unknown cipher')}; certificate issued by "
            f"{tls.get('issuer') or 'unknown CA'}, valid for {days} more day(s); handshake with {tls.get('ip')}",
            "" if status == "pass" else "Renew the certificate before it expires.",
        ))
    else:
        findings.append(Finding(
            "tls", "TLS certificate", "transport", 0, 8, "unavailable",
            f"TLS handshake to {host}:443 did not complete ({tls.get('error') or 'unknown error'})",
        ))

    # ---- headers + page-derived checks -----------------------------------
    if home.error or "html" not in home.content_type:
        why = home.error or f"response content-type was {home.content_type or 'missing'}"
        for key, name, label, cap, why_text in SECURITY_HEADERS:
            findings.append(Finding(f"header-{key}", label, "headers", 0, cap, "unavailable",
                                    f"Headers unavailable: {why}"))
        for cid, label, cap in (("privacy-page", "Privacy policy", 7), ("terms-page", "Terms of service", 5),
                                 ("about-page", "About page", 3), ("contact-page", "Contact page", 3),
                                 ("contact-details", "Contact details", 2)):
            findings.append(Finding(cid, label, "content", 0, cap, "unavailable", f"Crawl skipped: {why}"))
        for cid, label, cap in (("title", "Page title", 3), ("description", "Meta description", 2),
                                ("org-markup", "Organisation markup", 3), ("email-domain", "Email domain", 2)):
            findings.append(Finding(cid, label, "identity", 0, cap, "unavailable", f"No HTML to inspect: {why}"))
        findings.append(Finding("trackers", "Third-party trackers", "privacy", 0, 8, "unavailable", f"No HTML to inspect: {why}"))
        pages: list[PageRecord] = []
    else:
        soup = BeautifulSoup(home.body, "html.parser")
        for key, header, label, cap, meaning in SECURITY_HEADERS:
            value = _header_value(home.headers, header)
            if value:
                findings.append(Finding(f"header-{key}", label, "headers", cap, cap, "pass",
                                        f"{header}: {value}"))
            else:
                findings.append(Finding(f"header-{key}", label, "headers", 0, cap, "fail",
                                        f"{header} absent from the response headers of {final_url} ({meaning})",
                                        f"Send the {label} header."))

        description = _meta_description(soup)
        title = soup.title.get_text(strip=True) if soup.title else ""
        pages = await crawl_site(final_url, home, home.body)
        page_by_kind: dict[str, PageRecord] = {}
        for page in pages:
            if page.error or page.status >= 400 or len(page.text) < 120:
                continue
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
        findings.append(Finding("title", "Page title", "identity", {"pass": 3, "partial": 1.5, "fail": 0}[title_status], 3,
                                title_status, f"<title> is {title!r}" if title else "No <title> element"))
        findings.append(Finding("description", "Meta description", "identity", 2 if description else 0, 2,
                                "pass" if description else "fail",
                                f"<meta name=description> is {description[:160]!r}" if description else
                                "No meta description or og:description"))

        org = _has_org_markup(soup)
        findings.append(Finding("org-markup", "Organisation markup", "identity", 3 if org else 0, 3,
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

        hygiene_pts, hygiene_signals = _url_hygiene(final_url, domain)
        if hygiene_signals:
            findings.append(Finding("url-hygiene", "URL hygiene", "redirects", hygiene_pts, 6,
                                    "fail" if hygiene_pts == 0 else "partial",
                                    "; ".join(hygiene_signals), "Use a clean domain name without brand or bait words."))
        else:
            findings.append(Finding("url-hygiene", "URL hygiene", "redirects", 6, 6, "pass",
                                    f"Final host {host} shows no IP literal, punycode, brand impersonation or bait words"))

        impersonation = _impersonation(soup, host, title)
        if impersonation:
            findings.append(Finding("impersonation", "Brand impersonation", "redirects", 0, 0, "fail",
                                    impersonation, "If this is not the brand's real site, do not enter credentials."))

    # ---- redirects -------------------------------------------------------
    findings.extend(_redirect_findings(home.hops, home))

    # ---- reputation ------------------------------------------------------
    reputation_data = await reputation.gather_reputation(domain) if domain else {}
    meta["reputation"] = {k: {"available": v.available, "summary": v.summary, "evidence": v.evidence, "data": v.data}
                          for k, v in reputation_data.items()}
    age = reputation_data.get("age")
    if age is not None:
        if not age.available:
            findings.append(Finding("domain-age", "Domain age", "reputation", 0, 8, "unavailable", age.evidence))
        else:
            days = age.data.get("age_days", 0)
            pts = 8 if days >= 730 else (4 if days >= 180 else 0)
            findings.append(Finding("domain-age", "Domain age", "reputation", pts, 8,
                                    "pass" if pts == 8 else ("partial" if pts else "fail"), age.evidence,
                                    "" if pts == 8 else "Young domains carry more risk; check the operator."))
    for key, cid, label, cap in (
        ("cloudflare", "blocklist-cf", "Cloudflare malware/phishing list", 4),
        ("quad9", "blocklist-quad9", "Quad9 malware/phishing list", 2),
        ("spamhaus", "blocklist-spamhaus", "Spamhaus DBL", 2),
        ("surbl", "blocklist-surbl", "SURBL", 2),
    ):
        entry = reputation_data.get(key)
        if entry is None:
            findings.append(Finding(cid, label, "reputation", 0, cap, "unavailable", "Source did not run"))
            continue
        if not entry.available:
            findings.append(Finding(cid, label, "reputation", 0, cap, "unavailable", entry.evidence))
            continue
        listed = bool(entry.data.get("listed"))
        findings.append(Finding(cid, label, "reputation", 0 if listed else cap, cap,
                                "fail" if listed else "pass", entry.evidence,
                                "Request removal or avoid this site." if listed else ""))

    # ---- score -----------------------------------------------------------
    score, confidence = compute_score(findings, home.error)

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
        redirects=[h.as_dict() for h in home.hops],
        pages=[p.as_dict() for p in pages],
        meta={**meta, "home": {"status": home.status, "error": home.error,
                               "resolved_ip": home.resolved_ip, "content_type": home.content_type}},
        scanned_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        duration_ms=int((time.perf_counter() - started) * 1000),
    )


def _impersonation(soup: BeautifulSoup, host: str, title: str) -> str:
    lowered_title = title.lower()
    root = registrable_domain(host)
    for brand, official in BRAND_DOMAINS.items():
        if brand not in lowered_title:
            continue
        if root == official:
            return ""
        has_password = bool(soup.find("input", attrs={"type": "password"}))
        if has_password:
            return (f"Page titled {title!r} presents a password field while being served from {root}, "
                    f"not {official} — a classic credential-phishing pattern")
    return ""
