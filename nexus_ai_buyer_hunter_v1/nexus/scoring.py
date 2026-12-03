from datetime import date, datetime

def score_buyer(b):
    """Transparent heuristic score. This is prioritization, not a prediction of purchase certainty."""
    score = 0
    rfq = (b.get("rfq_text") or "").strip()
    activity = (b.get("purchase_activity") or "").strip()
    product = (b.get("product_interest") or "").strip()
    email = (b.get("email") or "").strip()
    website = (b.get("website") or "").strip()
    verified = str(b.get("verified","")).lower() in ("1","true","yes","verified")
    buyer_type = (b.get("buyer_type") or "").lower()

    if rfq: score += 35
    if activity: score += 15
    if product: score += 15
    if website.startswith(("http://","https://")): score += 10
    if email and "@" in email: score += 10
    if verified: score += 10
    if any(x in buyer_type for x in ["importer","distributor","wholesaler"]): score += 5

    last = (b.get("last_activity_date") or "").strip()
    if last:
        try:
            d = datetime.strptime(last[:10], "%Y-%m-%d").date()
            age = (date.today() - d).days
            if age <= 30: score += 10
            elif age <= 90: score += 6
            elif age <= 180: score += 3
        except ValueError:
            pass

    score = min(score, 100)
    tier = "Hot" if score >= 70 else "Warm" if score >= 40 else "Cold"
    return score, tier
