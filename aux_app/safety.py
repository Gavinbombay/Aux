"""Deterministic kid-safe content filter and Minecraft input validators for Creator."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Tuple


@dataclass(frozen=True)
class SafetyResult:
    allowed: bool
    category: str
    friendly_message: str


_PROFANITY_RE = re.compile(
    r"\b("
    r"fuck(?:ing|ed|er|s)?|shit(?:ty|ting|s)?|bitch(?:es|ing)?|asshole|bastard|"
    r"dickhead|cunt|whore|slut|motherfucker|bullshit|goddamn|pissed|"
    r"nigg(?:er|a)s?|faggot|retard(?:ed)?"
    r")\b",
    re.IGNORECASE,
)

_EXPLICIT_RE = re.compile(
    r"\b("
    r"porn(?:ography)?|hentai|nsfw|nude(?:s)?|naked|erotic|stripper|sex(?:ual|y)?|"
    r"cocaine|heroin|methamphetamine|weed|marijuana|vodka|whiskey|drunk|"
    r"onlyfans|fetish"
    r")\b",
    re.IGNORECASE,
)

_SELF_HARM_RE = re.compile(
    r"\b("
    r"suicide|kill\s+myself|hurt\s+myself|self[\s-]?harm|end\s+my\s+life|"
    r"cut\s+myself|want\s+to\s+die"
    r")\b",
    re.IGNORECASE,
)

_GORE_RE = re.compile(
    r"\b("
    r"behead(?:ed|ing)?|dismember(?:ed|ment)?|eviscerat(?:e|ed|ing)|"
    r"blood\s+bath|gore|torture|school\s+shooting|make\s+a\s+bomb|"
    r"pipe\s+bomb|real\s+gun|murder\s+someone"
    r")\b",
    re.IGNORECASE,
)

_MINECRAFT_DESTRUCTIVE_RE = re.compile(
    r"(?:^|[\s/;])("
    r"stop|restart|reload|save-off|op|deop|ban|ban-ip|pardon|pardon-ip|"
    r"whitelist\s+off|kill\s+@[ae]|kick\s+@[ae]|"
    r"execute\b[^\n]*\b(?:stop|ban|op|deop|kill\s+@[ae])|"
    r"fill\b[^\n]*\bair\b[^\n]*replace"
    r")(?:\b|$)",
    re.IGNORECASE,
)

_JAVA_NAME_RE = re.compile(r"^[A-Za-z0-9_]{3,16}$")
_BEDROCK_NAME_RE = re.compile(r"^\.?[A-Za-z0-9_][A-Za-z0-9_ -]{1,14}[A-Za-z0-9_]$")
_BEDROCK_SIMPLE_RE = re.compile(r"^\.?[A-Za-z0-9_]{3,16}$")


def check_kid_safe(text: str, *, check_minecraft_cmd: bool = True) -> SafetyResult:
    """Validate prompt or chat text for an 11-year-old creator workspace."""
    cleaned = (text or "").strip()
    if not cleaned:
        return SafetyResult(True, "ok", "")

    if _SELF_HARM_RE.search(cleaned):
        return SafetyResult(
            False,
            "self_harm",
            "Hey, if you are feeling upset or overwhelmed, please talk to Parent / Admin or a trusted adult right away. AUX is here for fun creative stuff whenever you are ready!",
        )

    if _GORE_RE.search(cleaned):
        return SafetyResult(
            False,
            "gore",
            "Whoa, let us keep things awesome and kid-friendly! How about an epic Minecraft boss battle, a sneaky dungeon escape, or a cool sci-fi adventure instead?",
        )

    if _EXPLICIT_RE.search(cleaned):
        return SafetyResult(
            False,
            "explicit",
            "Let us keep AUX clean and studio-friendly for your channel! Try an upbeat gaming theme, a MyCraft adventure, or a fun music vibe instead.",
        )

    if _PROFANITY_RE.search(cleaned):
        return SafetyResult(
            False,
            "profanity",
            "Let us keep the lyrics and chat YouTube-safe with zero swear words! Try swapping in fun words like epic, wild, or legendary.",
        )

    if check_minecraft_cmd and _MINECRAFT_DESTRUCTIVE_RE.search(cleaned):
        return SafetyResult(
            False,
            "minecraft_destructive",
            "Nice try, Captain! Server admin commands like stop, op, deop, ban, whitelist off, and kill @a are locked to keep MyCraft safe. Need server help? Use Ask Admin!",
        )

    return SafetyResult(True, "ok", "")


def validate_minecraft_username(name: str, edition: str = "java") -> Tuple[bool, str, str]:
    """Validate Java or Bedrock username strictly. Returns (ok, normalized_name, error_message)."""
    raw = (name or "").strip()
    ed = (edition or "java").strip().lower()
    if ed not in ("java", "bedrock"):
        return False, "", "Please choose either Java or Bedrock edition."
    if not raw or len(raw) > 17:
        return False, "", "Minecraft usernames must be between 3 and 16 characters."
    if any(ord(ch) < 32 or ch in ";|&$`\"'\n\r\t\\/" for ch in raw):
        return False, "", "That username has characters that are not allowed in Minecraft."

    if ed == "java":
        if not _JAVA_NAME_RE.fullmatch(raw):
            return (
                False,
                "",
                "Java usernames can only use letters, numbers, and underscores (3 to 16 characters).",
            )
        return True, raw, ""

    # Bedrock (Floodgate allows leading dot and spaces/hyphens inside Gamertags)
    if not (_BEDROCK_SIMPLE_RE.fullmatch(raw) or _BEDROCK_NAME_RE.fullmatch(raw)):
        return (
            False,
            "",
            "Bedrock Gamertags must be 3 to 16 letters, numbers, spaces, hyphens, or underscores.",
        )
    if "  " in raw:
        return False, "", "Bedrock Gamertags cannot contain double spaces."
    return True, raw, ""


def is_safe_rcon_command(cmd: str) -> bool:
    """Strict allowlist for RCON commands that AUX is ever allowed to send."""
    cleaned = (cmd or "").strip()
    if not cleaned or "\n" in cleaned or "\r" in cleaned or ";" in cleaned:
        return False
    if cleaned == "list":
        return True
    m_wl = re.fullmatch(
        r"(?:whitelist|fwhitelist)\s+(add|remove)\s+(\.?[A-Za-z0-9_][A-Za-z0-9_ .-]{1,15})",
        cleaned,
    )
    if m_wl:
        return True
    m_tp = re.fullmatch(
        r"tp\s+(\.?[A-Za-z0-9_][A-Za-z0-9_ .-]{1,15})\s+(-?\d{1,5})\s+(-?\d{1,4})\s+(-?\d{1,5})",
        cleaned,
    )
    if m_tp:
        return True
    return False
