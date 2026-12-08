def extract_price(text, url, verified_at=""):
    """Only explicit labelled prices. A generic 'ab X pro Person' never becomes adult/child tariffs."""
    import re

    from .models import Price

    amount = "(\\d{1,4}(?:[,.]\\d{1,2})?)\\s*(?:€|EUR)"
    adult = re.search("Erwachsene(?:r|n)?\\s*:?\\s*" + amount, text, re.IGNORECASE)
    child = re.search(
        "Kinder\\s+unter\\s+(\\d{1,2})\\s*(?:Jahren?|J\\.)?\\s*:?\\s*" + amount,
        text,
        re.IGNORECASE,
    )
    free_child = re.search(
        "Kinder\\s+unter\\s+(\\d{1,2})\\s*(?:Jahren?|J\\.)?\\s*:?\\s*(?:frei|kostenlos)",
        text,
        re.IGNORECASE,
    )
    free = bool(
        re.search(
            "(?:^|\\n)\\s*Eintritt\\s*:?\\s*(?:frei|kostenlos)\\s*(?:[.!]|$)",
            text,
            re.IGNORECASE | re.MULTILINE,
        )
    )
    if not (adult or child or free_child or free):
        return Price()
    snippets = [m[0] for m in (adult, child, free_child) if m]
    if free:
        snippets.append("Eintritt frei")
    return Price(
        adult=float(adult[1].replace(",", ".")) if adult else None,
        child=float(child[2].replace(",", ".")) if child else None,
        child_under=int(child[1]) if child else None,
        child_free_under=int(free_child[1]) if free_child else None,
        free=free,
        evidence="; ".join(snippets)[:1000],
        url=url,
        verified_at=verified_at,
    )
