import re


def price_per_m2(price, surface):
    """Rounded €/m² from the scraped price and surface ('250.000 €', '85 m²'), or None if either is missing."""
    p = re.sub(r"[^0-9]", "", str(price or ""))
    s = re.search(r"[0-9]+", str(surface or ""))
    if not p or not s or int(s.group()) == 0:
        return None
    return round(int(p) / int(s.group()))
