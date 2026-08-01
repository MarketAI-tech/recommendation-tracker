import re


COMPANY_SUFFIXES = {
    "LTD",
    "LIMITED",
    "PVT",
    "PRIVATE",
    "CO",
    "COMPANY",
    "INDIA",
    "METAL",
    "METALS",
    "ALUMINIUM",
    "STEEL",
    "BANK",
    "FINANCE",
    "SERVICES",
}


def _num(value):
    return float(str(value).replace(",", "").strip())


def parse_recommendation(message):
    text = " ".join(message.replace("\n", " ").split())
    upper = text.upper()

    action_match = re.search(r"\b(BUY|SELL)\b", upper)
    if not action_match:
        action_match = re.search(r"(BUY|SELL)(?=[A-Z])", upper)
    if not action_match:
        raise ValueError("Could not find Buy or Sell in the message.")

    cmp_match = re.search(r"\bCMP\s*[:\-]?\s*([0-9]+(?:\.[0-9]+)?)", upper)
    sl_match = re.search(r"\bSL\s*[:\-]?\s*([0-9]+(?:\.[0-9]+)?)", upper)
    tgt_match = re.search(r"\bTGT\s*[:\-]?\s*([0-9]+(?:\.[0-9]+)?)(?:\s*[/-]\s*([0-9]+(?:\.[0-9]+)?))?", upper)
    if not cmp_match or not sl_match or not tgt_match:
        raise ValueError("Message must contain CMP, SL, and TGT.")

    action = action_match.group(1).title()
    before_action = text[: action_match.start()].strip()
    category = before_action.split()[0].upper() if before_action else "POSITIONAL"
    period_match = re.search(r"(\d+\s*/\s*\d+\s*Months?|\d+\s*Months?)", before_action, re.I)
    period = period_match.group(1).replace(" ", "") if period_match else ""

    stock_name = text[action_match.end() : cmp_match.start()].strip(" :-")
    source = ""
    if ":" in text[tgt_match.end() :]:
        source = text.split(":", 1)[1].strip()

    tokens = re.sub(r"[^A-Za-z0-9 ]", " ", stock_name).upper().split()
    symbol_words = [word for word in tokens if word not in COMPANY_SUFFIXES]
    symbol = symbol_words[0] if symbol_words else (tokens[0] if tokens else "")

    return {
        "raw_message": message.strip(),
        "category": category,
        "period": period,
        "action": action,
        "symbol": symbol,
        "stock_name": stock_name,
        "cmp": _num(cmp_match.group(1)),
        "sl": _num(sl_match.group(1)),
        "tgt1": _num(tgt_match.group(1)),
        "tgt2": _num(tgt_match.group(2)) if tgt_match.group(2) else None,
        "source": source,
    }
