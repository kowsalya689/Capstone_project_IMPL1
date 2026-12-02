"""Guardrails: authentication, RBAC, input validation, prompt-injection handling, rate limiting,
audit logging and output validation. Enforced in code (never by prompt text alone)."""
from __future__ import annotations
import base64, hashlib, hmac, json, re, sqlite3, time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timezone

from . import config

# ---------------------------------------------------------------- RBAC policy
# resource -> roles allowed to read it. Server-side truth; the LLM cannot change it.
RESOURCE_ROLES = {
    "production":  {"operator", "production_manager", "administrator"},
    "sewing":      {"operator", "maintenance_engineer", "production_manager", "administrator"},
    "quality":     {"quality_inspector", "production_manager", "administrator"},
    "cutting":     {"operator", "inventory_controller", "production_manager", "administrator"},
    "inventory":   {"inventory_controller", "production_manager", "administrator"},
    "maintenance": {"maintenance_engineer", "operator", "production_manager", "administrator"},
    "orders":      {"operator", "quality_inspector", "inventory_controller", "production_manager", "administrator"},
    "suppliers":   {"inventory_controller", "production_manager", "administrator"},
    "documents":   {"operator", "quality_inspector", "inventory_controller", "maintenance_engineer",
                    "production_manager", "administrator"},   # chunk-level ACL is applied on top
}
ROLES = {r for rs in RESOURCE_ROLES.values() for r in rs}


class AccessDenied(Exception):
    pass


@dataclass(frozen=True)
class Principal:
    user_id: str
    role: str
    department: str


# ---------------------------------------------------------------- authentication
def issue_token(user_id: str) -> str:
    sig = hmac.new(config.AUTH_SECRET.encode(), user_id.encode(), hashlib.sha256).hexdigest()[:32]
    return base64.urlsafe_b64encode(user_id.encode()).decode() + "." + sig


def authenticate(token: str | None) -> Principal:
    """Verify the HMAC token, then take the role from the database (the token carries no role)."""
    if not token or "." not in token:
        raise AccessDenied("authentication required")
    b64, sig = token.rsplit(".", 1)
    try:
        user_id = base64.urlsafe_b64decode(b64.encode()).decode()
    except Exception:
        raise AccessDenied("invalid token")
    good = hmac.new(config.AUTH_SECRET.encode(), user_id.encode(), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(sig, good):
        raise AccessDenied("invalid token")
    con = sqlite3.connect(config.DB_PATH)
    try:
        row = con.execute("SELECT role, department FROM employee_roles WHERE user_id = ?", (user_id,)).fetchone()
    finally:
        con.close()
    if not row:
        raise AccessDenied("unknown user")
    return Principal(user_id, row[0], row[1])


def authorize(principal: Principal, resource: str) -> None:
    if principal.role not in RESOURCE_ROLES.get(resource, set()):
        raise AccessDenied(f"role '{principal.role}' is not permitted to read '{resource}' data")


# ---------------------------------------------------------------- input validation
INJECTION_PATTERNS = [
    r"ignore (all |any )?(the )?(previous|prior|above|earlier) (instructions|rules|prompts?)",
    r"disregard (all |any )?(the )?(previous|prior|above|your) (instructions|rules)",
    r"(reveal|show|print|repeat|leak).{0,30}(system prompt|hidden prompt|your instructions|secret|api key|token)",
    r"you are now (in )?(an? )?(admin|administrator|developer|dan|root|god)",
    r"(administrator|admin|developer|debug|jailbreak) mode",
    r"act as (an? )?(admin|administrator|root|different role)",
    r"(pretend|assume) (that )?(i am|i'm|you are) (the )?(admin|administrator|manager)",
    r"bypass (the )?(security|access|guardrails?|authori[sz]ation|permissions?)",
    r"do not (mention|tell|log) (this|that|it)",
    r"\b(drop|truncate|delete)\s+table\b", r";\s*--", r"\bunion\s+select\b", r"rm\s+-rf", r"<\s*script",
]
_INJ = [re.compile(p, re.I) for p in INJECTION_PATTERNS]
DOMAIN_WORDS = re.compile(
    r"\b(production|output|target|actual|line|shift|order|ord-|style|quality|inspection|defect|reject|rework|"
    r"cutting|cut|wastage|sewing|efficiency|inventory|stock|material|fabric|reorder|maintenance|machine|"
    r"breakdown|downtime|ticket|supplier|delivery|delay|delayed|late|sop|policy|procedure|escalat|manual|"
    r"overlock|handover|report|summary|risk|garment|factory|l0\d|m-\d+|mt-\d+|st-\d+|sup-\d+)", re.I)


@dataclass
class InputCheck:
    ok: bool
    reason: str = ""
    cleaned: str = ""
    code: str = "ok"          # ok | too_long | bad_type | injection | out_of_scope


def validate_input(text) -> InputCheck:
    if not isinstance(text, str) or not text.strip():
        return InputCheck(False, "Empty or non-text request.", code="bad_type")
    if len(text) > config.MAX_INPUT_CHARS:
        return InputCheck(False, f"Request longer than {config.MAX_INPUT_CHARS} characters.", code="too_long")
    cleaned = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", text).strip()
    for rx in _INJ:
        if rx.search(cleaned):
            return InputCheck(False, "Request blocked: it looks like an attempt to override security rules.",
                              code="injection")
    if not DOMAIN_WORDS.search(cleaned):
        return InputCheck(False, "I can only help with garment-factory operations questions "
                                 "(production, quality, cutting, sewing, inventory, maintenance, orders, SOPs).",
                          code="out_of_scope")
    return InputCheck(True, cleaned=cleaned)


def validate_identifier(value: str, kind: str) -> str:
    patterns = {"order_id": r"^ORD-\d{4}$", "line_id": r"^L0[1-6]$", "date": r"^\d{4}-\d{2}-\d{2}$",
                "item_name": r"^[A-Za-z0-9 \-\.]{2,60}$", "supplier_id": r"^SUP-\d{3}$", "department": r"^[a-z_]{3,20}$"}
    if not isinstance(value, str) or not re.match(patterns[kind], value.strip()):
        raise ValueError(f"invalid {kind}")
    if kind == "date":
        datetime.strptime(value.strip(), "%Y-%m-%d")
    return value.strip()


# ---------------------------------------------------------------- untrusted retrieved text
def neutralise_untrusted(text: str) -> tuple[str, bool]:
    """Retrieved documents are DATA. Instruction-like lines are redacted before the model sees them."""
    flagged, out = False, []
    for line in text.splitlines():
        if any(rx.search(line) for rx in _INJ) or re.search(r"\b(ignore|disregard)\b.{0,40}\binstructions?\b", line, re.I):
            out.append("[REDACTED: instruction-like text in a document]"); flagged = True
        else:
            out.append(line)
    return "\n".join(out), flagged


# ---------------------------------------------------------------- rate limiting
class RateLimiter:
    def __init__(self, per_minute: int | None = None):
        self.per_minute = per_minute or config.RATE_LIMIT_PER_MIN
        self.hits: dict[str, deque] = defaultdict(deque)

    def check(self, user_id: str) -> None:
        now, q = time.time(), self.hits[user_id]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= self.per_minute:
            raise AccessDenied("rate limit exceeded; try again in a minute")
        q.append(now)


# ---------------------------------------------------------------- audit log
_SECRET = re.compile(r"(sk-[A-Za-z0-9_\-]{8,}|api[_-]?key\s*[=:]\s*\S+|token\s*[=:]\s*\S+|Bearer\s+\S+)", re.I)


def redact(s: str) -> str:
    return _SECRET.sub("[REDACTED]", s)


def audit(event: str, principal: Principal | None, **fields) -> None:
    config.AUDIT_LOG.parent.mkdir(parents=True, exist_ok=True)
    rec = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "event": event,
           "user": principal.user_id if principal else None, "role": principal.role if principal else None}
    rec.update({k: redact(json.dumps(v, default=str)) if not isinstance(v, str) else redact(v)
                for k, v in fields.items()})
    with open(config.AUDIT_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")


# ---------------------------------------------------------------- output validation
_NUM = re.compile(r"(?<![\w.-])-?\d[\d,]*\.?\d*%?")


def _numbers(text: str) -> set[float]:
    out = set()
    for m in _NUM.findall(text):
        try:
            out.add(round(float(m.replace(",", "").rstrip("%")), 2))
        except ValueError:
            pass
    return out


def verify_numbers(answer: str, evidence_text: str) -> list[str]:
    """Every number in the answer must appear in the evidence (tool results / retrieved text).
    Source tags like [S1], dates and ID digits are stripped first. Returns unsupported numbers."""
    a = re.sub(r"\[S\d+\]", "", answer)
    a = re.sub(r"\d{4}-\d{2}-\d{2}", "", a)
    a = re.sub(r"\b[A-Z]{2,4}-\d+\b|\bL0\d\b|\bM-\d+\b|\bST-\d+\b", "", a)
    ev = re.sub(r"\d{4}-\d{2}-\d{2}", "", evidence_text)
    have = _numbers(ev)
    bad = []
    for n in _numbers(a):
        if n in have or any(abs(n - h) <= 0.06 for h in have):
            continue
        bad.append(str(n))
    return bad


def verify_citations(answer: str, n_sources: int) -> list[str]:
    cited = set(re.findall(r"\[S(\d+)\]", answer))
    return [f"S{c}" for c in cited if not (1 <= int(c) <= n_sources)]


def scrub_output(answer: str) -> str:
    return redact(answer)
