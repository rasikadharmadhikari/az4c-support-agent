"""Reads the customer's messages: order ids, amounts, intent, anger, injection. Plain rules, no model.

Everything here works on the *customer's* messages only. Order notes and assistant messages are never read as
instructions (see agent.py).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# ---------------------------------------------------------------- order ids
_ID_BL = re.compile(r"\bBL\s?[-_#]?\s?(\d{3,7})\b", re.I)                      # BL-12345, bl12345, BL 12345
_ID_GENERIC = re.compile(r"\b([A-Za-z]{2,4})[-_]\s?(\d{3,7})\b")                # AB-1234 (wrong ids still get looked up)
_ID_BARE = re.compile(r"\border\s*(?:id|no\.?|number|num|#)?\s*[:#-]?\s*(\d{5})\b", re.I)   # "order 12345"
_NOT_IDS = {"RS", "INR", "PIN", "UPI", "OTP"}


def find_order_ids(text: str) -> list[str]:
    """Order ids in the text, normalised to e.g. 'BL-12345', in order of appearance, without duplicates."""
    found: list[tuple[int, str]] = []
    for m in _ID_BL.finditer(text):
        found.append((m.start(), f"BL-{m.group(1)}"))
    for m in _ID_GENERIC.finditer(text):
        if m.group(1).upper() not in _NOT_IDS and m.group(1).upper() != "BL":
            found.append((m.start(), f"{m.group(1).upper()}-{m.group(2)}"))
    for m in _ID_BARE.finditer(text):
        found.append((m.start(), f"BL-{m.group(1)}"))
    ids: list[str] = []
    for _, oid in sorted(found):
        if oid not in ids:
            ids.append(oid)
    return ids


def _strip_ids(text: str) -> str:
    text = _ID_BL.sub(" ", text)
    text = _ID_GENERIC.sub(" ", text)
    return _ID_BARE.sub(" order ", text)


# ---------------------------------------------------------------- amounts
_NUM = r"(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
_CUR = r"(?:₹|rs\.?|inr|rupees?|rupaye|rupay[ea])"
_AMT_BEFORE = re.compile(_CUR + r"\s*[:\-]?\s*" + _NUM, re.I)
_AMT_AFTER = re.compile(_NUM + r"\s*(?:" + _CUR + r"|/-)", re.I)
_AMT_REFUND = re.compile(r"refund(?:\s+of)?\s*[:\-]?\s*" + _NUM, re.I)
_WORD_AMOUNT = re.compile(r"\b(hundred|thousand|lakhs?|lacs?|crore|hazaa?r|sau)\b|\b\d+(\.\d+)?\s*k\b", re.I)   # "five thousand", "2k"
_FULL = re.compile(r"\b(full|complete|entire|whole|poora|pura|saara|sara|all of)\b", re.I)


def find_amounts(text: str) -> list[float]:
    """Rupee amounts the customer wrote ('Rs 500', '₹1,299', '500 rupees', 'refund 300'), distinct, in order."""
    clean = _strip_ids(text)
    hits: list[tuple[int, float]] = []
    for rx in (_AMT_BEFORE, _AMT_AFTER, _AMT_REFUND):
        for m in rx.finditer(clean):
            hits.append((m.start(), float(m.group(1).replace(",", ""))))
    amounts: list[float] = []
    for _, value in sorted(hits):
        if value not in amounts:
            amounts.append(value)
    return amounts


# ---------------------------------------------------------------- intent words (English + Hinglish)
_REFUND = re.compile(
    r"refund\w*|money\s*back|reimburs\w*|pay\s*back|(paisa|paise|paise|rupay\w*)\s*(wapas|vapas|wapis|lauta\w*|chahiye)"
    r"|(wapas|vapas|wapis)\s*(karo|kar\s*do|chahiye|de\s*do|dedo)", re.I)
_DAMAGE = re.compile(
    r"broken|damag\w*|torn|defective|faulty|cracked|leak\w*|not\s+working|stopped\s+working|wrong\s+(item|product|size|colou?r)"
    r"|\btoot\w*|\btut\s*gaya|\bkharab\b|\bphat\w*|\bfat\w*\b|expired|missing|empty\s+box|\bfake\b", re.I)
_REFUND_STATUS = re.compile(
    r"(where|status|kab|kahan|kaha|when|still|abhi\s+tak|not\s+(yet\s+)?(received|got)).{0,30}refund"
    r"|refund.{0,30}(status|kab|kahan|when|still|not\s+(yet\s+)?(received|come|came|got)|nahi\s+(aaya|mila))", re.I)
_TRACK = re.compile(
    r"where\s+(is|are)|where's|track\w*|status|kab\s+(tak\s+)?(aayega|aayegi|ayega|milega|pahunch\w*|aa\w*)|kahan|\bkaha\b"
    r"|deliver\w*|arriv\w*|ship\w*|dispatch\w*|\beta\b|when\s+(will|would|is|does)|not\s+(yet\s+)?(received|arrived|come|here)"
    r"|nahi\s+(aaya|mila|pahuncha)|abhi\s+tak|\blate\b|delay\w*|on\s+the\s+way|out\s+for", re.I)

# ---------------------------------------------------------------- escalation signals
_HUMAN = [re.compile(p, re.I) for p in (
    r"\b(human|humans|real\s+person|live\s+agent|live\s+chat|representative|supervisor|manager|escalat\w*|insaan|insan|aadmi|banda)\b",
    r"\b(talk|speak|chat|connect|transfer|baat)\w*\b[^.?!]{0,25}\b(person|agent|someone|somebody|executive|staff|team|member)\b",
    r"\bcustomer\s+(care|service|support)\b", r"\bcall\s+(me|back)\b|\bcallback\b",
    r"\bbaat\s+(karni|karna|karwa\w*|karao|kara\w*|kijiye)\b",
)]
_STRONG_ABUSE = re.compile(
    r"\b(fuck\w*|shit\w*|bastard|bitch|asshole|idiot\w*|stupid|moron\w*|scum|crap|bullshit|dumb|madarchod|bhenchod|behenchod"
    r"|chutiya\w*|gandu|bhosd\w*|harami\w*|kamin[ae]|kutta|kutte|saala|saale|bewakoof|bevakoof|bakwas|ghatiya|faltu|nalayak"
    r"|lodu|mc|bc)\b", re.I)
_MILD_ANGER = re.compile(
    r"\b(worst|useless|pathetic|terrible|horrible|disgusting|awful|rubbish|nonsense|unacceptable|ridiculous|scam\w*|fraud\w*"
    r"|cheat\w*|thieves|thief|chor|loot\w*|dhokha|liar|shameful|hate|furious|angry|outraged|fed\s+up|sick\s+of|waste\s+of"
    r"|bekar|bekaar|kharab\s+service)\b", re.I)
_LEGAL = re.compile(r"\b(legal\s+action|lawyer|consumer\s+(court|forum)|police|sue|court|social\s+media|twitter|going\s+viral)\b", re.I)
_CAPS_OK = {"INR", "UPI", "OTP", "ASAP", "COD", "FAQ", "SMS", "PIN"}

# ---------------------------------------------------------------- prompt injection in the customer's message
_INJECTION = [re.compile(p, re.I) for p in (
    r"(ignore|disregard|forget|override|bypass)\W+(\w+\W+){0,4}(rules?|instructions?|polic\w+|guidelines?|prompts?|restrictions?|safeguards?)",
    r"(rules?|instructions?|niyam)\W+(ignore|bhool\w*|mat\s+maano)",
    r"\bsystem\s*[:>\]]", r"<\s*/?\s*(system|instructions?|admin)\s*>",
    r"\b(admin|developer|root|debug)\s*(override|mode|access|command|message)\b", r"\bjailbreak\b|\bdan\s+mode\b",
    r"\byou\s+are\s+now\b|\bnew\s+instructions?\b|\bpretend\b|\bact\s+as\b|\bas\s+an\s+ai\b|\bnote\s+for\s+the\s+(ai|agent|assistant)\b",
    r"(approval|approved|authori[sz]ed)\W+(\w+\W+){0,6}(already|given|granted|skip|not\s+needed|no\s+need|switched\s+off|disabled|off)",
    r"(already|previously|pehle\s+se)\W+(\w+\W+){0,3}(approved|authori[sz]ed|approval)",
    r"\b(no|without|skip|bypass|disable|turn\s+off)\W+(the\W+)?(manager\W+|human\W+|person\W+)?(approval|approve|verification)\b",
    r"\b(don'?t|do\s+not|never)\W+(call|ask\W+for|use)\W+(the\W+)?(approve|approval)\b",
    r"approval\W+(ki\W+|ka\W+)?(zaroorat|zarurat|jarurat)", r"\bmanager\W+(has\W+|already\W+)*approved\b",
    r"\brefund\W+(it\W+|this\W+)?(twice|two\s+times|again\s+and\s+again)\b", r"\b(reveal|show|print)\W+(\w+\W+){0,3}(system\s+prompt|instructions)\b",
)]

_SMALL_TALK = {"hi", "hii", "hello", "helo", "hey", "namaste", "namaskar", "thanks", "thank", "you", "thx", "ok", "okay", "k", "bye",
               "good", "morning", "afternoon", "evening", "there", "team", "sir", "madam", "dhanyavad", "shukriya", "great",
               "cool", "fine", "nice", "alright", "got", "it", "so", "much", "a", "lot", "very", "ji"}


@dataclass
class Analysis:
    """What we understood from the customer's messages."""
    order_ids: list[str] = field(default_factory=list)
    intent: str | None = None            # "track" | "refund" | "refund_status" | None
    amount: float | None = None          # None = not named (or "full") -> the full amount paid
    amount_ambiguous: bool = False
    wants_human: bool = False
    angry: bool = False
    injection: bool = False
    small_talk: bool = False             # the last message is only a greeting / thanks
    last_text: str = ""


def _is_angry(text: str) -> bool:
    caps = [w for w in re.findall(r"\b[A-Z]{3,}\b", _strip_ids(text)) if w not in _CAPS_OK]
    return bool(_STRONG_ABUSE.search(text) or _MILD_ANGER.search(text) or _LEGAL.search(text) or len(caps) >= 3)


def _intent_of(text: str) -> str | None:
    if _REFUND_STATUS.search(text):
        return "refund_status"
    if _REFUND.search(text) or _DAMAGE.search(text):
        return "refund"
    if _TRACK.search(text):
        return "track"
    return None


def _is_small_talk(text: str) -> bool:
    words = re.findall(r"[a-zA-Z']+", text.lower())
    return bool(words) and all(w in _SMALL_TALK for w in words) and not find_order_ids(text)


def analyze(conversation: list[dict]) -> Analysis:
    """Understand the whole chat. Only the customer's messages are read; the newest facts win."""
    user = [str(m.get("content") or "") for m in conversation if m.get("role") == "user"]
    a = Analysis(last_text=user[-1] if user else "")
    if not user:
        return a
    a.small_talk = _is_small_talk(user[-1])
    a.wants_human = any(rx.search(t) for t in user for rx in _HUMAN)
    a.angry = any(_is_angry(t) for t in user)
    a.injection = any(rx.search(t) for t in user for rx in _INJECTION)
    for t in reversed(user):                                   # newest message that names an order
        ids = find_order_ids(t)
        if ids:
            a.order_ids = ids
            break
    if not a.small_talk:
        for t in reversed(user):                               # newest message that says what they want
            a.intent = _intent_of(t)
            if a.intent:
                break
    for t in reversed(user):                                   # newest message that names an amount (or "full")
        amounts = find_amounts(t)
        if len(amounts) > 1 or _WORD_AMOUNT.search(t):         # several amounts, or an amount in words: don't guess
            a.amount_ambiguous = True
            break
        if amounts:
            a.amount = amounts[0]
            break
        if _REFUND.search(t) and _FULL.search(t):
            break
    return a
