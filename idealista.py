import re
import time
import random
from curl_cffi import requests
from bs4 import BeautifulSoup
from tqdm import tqdm

from common import price_per_m2

LISTING_URL = "https://www.idealista.com/venta-viviendas/igualada-barcelona/con-precio-hasta_250000/" # "https://www.idealista.com/venta-viviendas/igualada-barcelona/con-precio-hasta_180000/"
BASE_URL = "https://www.idealista.com"
HEADERS = {
    "Accept-Language": "es-ES,es;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
}
# DataDome rejects most curl_cffi fingerprints (403); safari17_2_ios currently passes.
IMPERSONATE = "safari17_2_ios"


def _get(session, url, referer=None):
    headers = {**HEADERS}
    if referer:
        headers["Referer"] = referer
    time.sleep(random.uniform(2, 4))
    return session.get(url, impersonate=IMPERSONATE, headers=headers)


def scrape(limit=None):
    session = requests.Session()
    stub_offers = []
    current_url = LISTING_URL
    prev_url = None

    while current_url:
        resp = _get(session, current_url, referer=prev_url)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        for article in soup.select("article.item"):
            link = article.select_one("a.item-link")
            if not link:
                continue
            url = BASE_URL + link["href"]
            stub_offers.append(url)
            if limit is not None and len(stub_offers) >= limit:
                break

        if limit is not None and len(stub_offers) >= limit:
            break

        next_link = soup.select_one("a.icon-arrow-right-after")
        prev_url = current_url
        current_url = BASE_URL + next_link["href"] if next_link else None

    offers = []
    for url in tqdm(stub_offers, desc="Scraping details", unit="property"):
        resp = _get(session, url, referer=LISTING_URL)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        offers.append(_parse_detail(soup, url))

    return offers


def scrape_individual(property_id):
    url = f"{BASE_URL}/inmueble/{property_id}/"
    session = requests.Session()
    # Warm up session through listing page to avoid bot challenge
    _get(session, LISTING_URL)
    resp = _get(session, url, referer=LISTING_URL)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    return _parse_detail(soup, url)


def _parse_detail(soup, url):
    m_id = re.search(r"/inmueble/(\d+)/", url)

    title_el = soup.select_one("h1")
    title = title_el.get_text(strip=True) if title_el else "N/A"

    price_el = soup.select_one("span.info-data-price")
    price = _clean_price(price_el.get_text(strip=True)) if price_el else "N/A"

    features = [li.get_text(" ", strip=True) for li in soup.select(".details-property_features li")]
    features_text = " | ".join(features)

    m_rooms = re.search(r"(\d+)\s*habitaci[oó]n", features_text, re.IGNORECASE)
    rooms = f"{m_rooms.group(1)} hab." if m_rooms else "N/A"

    m_surface = re.search(r"(\d+)\s*m²", features_text)
    surface = f"{m_surface.group(1)} m²" if m_surface else "N/A"

    zone = _parse_zone(soup, title)

    # Planta
    planta = None
    for f in features:
        m = re.search(r"(\d+)[ªaáo°]\s*planta", f, re.IGNORECASE)
        if m:
            planta = int(m.group(1))
            break

    # Ascensor
    ascensor = None
    for f in features:
        if re.search(r"con\s+ascensor", f, re.IGNORECASE):
            ascensor = 1
            break
        if re.search(r"sin\s+ascensor", f, re.IGNORECASE):
            ascensor = 0
            break

    # Orientación → compass code
    _ORIENT_MAP = {
        "sureste": "SE", "suroeste": "SO", "noreste": "NE", "noroeste": "NO",
        "sudeste": "SE", "sudoeste": "SO",
        "sur": "S", "sud": "S", "norte": "N", "nord": "N",
        "este": "E", "est": "E", "oeste": "O", "oest": "O",
    }
    orientacion = None
    for f in features:
        m = re.search(r"orientaci[oó]n\s+(\w+)", f, re.IGNORECASE)
        if m:
            orientacion = _ORIENT_MAP.get(m.group(1).lower(), m.group(1).upper())
            break

    # Trastero / Terraza
    trastero = 0
    for f in features:
        if re.search(r"trastero", f, re.IGNORECASE):
            trastero = 1
            break

    terraza = 0
    for f in features:
        if re.search(r"terraza", f, re.IGNORECASE):
            terraza = 1
            break

    # Certificado energético: class is icon-energy-c-<rating> (c = consumo)
    cert_el = soup.find("span", class_=re.compile(r"icon-energy-c-"))
    cert = None
    if cert_el:
        m = re.search(r"icon-energy-c-([a-gA-G])\b", " ".join(cert_el.get("class", [])))
        if m:
            cert = m.group(1).upper()

    # Inmobiliaria
    adv_el = soup.select_one(".about-advertiser-name") or soup.select_one("p.advertiser-name")
    inmobiliaria = None
    if adv_el:
        raw = adv_el.get_text(strip=True)
        inmobiliaria = re.sub(r"\s*\.\s*$", "", raw).strip() or None

    # Description
    desc_el = soup.select_one("div.adCommentsLanguage")
    description = " ".join(desc_el.get_text(" ", strip=True).split()) if desc_el else None

    return {
        "id": m_id.group(1) if m_id else "N/A",
        "name": title,
        "price": price,
        "url": url,
        "rooms": rooms,
        "surface": surface,
        "price_m2": price_per_m2(price, surface),
        "zone": zone,
        "description": description,
        "planta": planta,
        "ascensor": ascensor,
        "orientacion": orientacion,
        "trastero": trastero,
        "terraza": terraza,
        "certificado_energetico": cert,
        "inmobiliaria": inmobiliaria,
    }



def _clean_price(text):
    # "325.000€" → "325.000 €"
    return re.sub(r"(\d)€", r"\1 €", text)


def _parse_zone(soup, title):
    """Zone from the location block ('Distrito Ponent' / 'Barrio Centre'), falling back to the title."""
    for li in soup.select("#headerMap li"):
        text = li.get_text(" ", strip=True)
        m = re.match(r"(?:Distrito|Barrio|Zona)\s+(.+)$", text, re.IGNORECASE)
        if m:
            return m.group(1).strip()

    # "Ático en venta en Ponent" / "Piso en Centre, Igualada" → text after the last "en "
    parts = [p.strip() for p in title.split(",")]
    m = re.search(r"\ben\s+(?!venta\b)(.+)$", parts[0])
    return m.group(1).strip() if m else "N/A"
