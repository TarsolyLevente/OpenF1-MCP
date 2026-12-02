import datetime as dt
import logging
import re
import unicodedata
from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from openf1_mcp.http_client import OpenF1Client

mcp = MCPServer("openf1")

logging.getLogger("httpx").setLevel(logging.WARNING)

client = OpenF1Client()

SessionName = Literal[
    "Race", "Sprint", "Qualifying", "Sprint Qualifying",
    "Practice 1", "Practice 2", "Practice 3",
]


class SessionInfo(BaseModel):
    session_key: int = Field(description="ID of this session; pass it to the other tools")
    session_name: str = Field(description='"Race", "Sprint", "Qualifying", "Practice 1", ...')
    meeting_name: str = Field(description='Grand Prix name, e.g. "Italian Grand Prix"')
    circuit: str
    location: str
    country: str
    date_start: str = Field(description="Start time, UTC, ISO 8601")
    finished: bool = Field(description="False = still in the future, so there is no data yet")
    cancelled: bool


@mcp.tool()
async def find_sessions(
    year: Annotated[int, Field(ge=2023, description="Season, e.g. 2025. OpenF1 has data from 2023 on.")],
    location: Annotated[
        str | None,
        Field(description='Grand Prix name, country, city or circuit, e.g. "Monza", "Italy", '
                          '"Italian GP", "Las Vegas". Omit to list the whole season.'),
    ] = None,
    session_name: Annotated[
        SessionName | None,
        Field(description='"Race" = the main Grand Prix on Sunday. "Sprint" = the short Saturday race '
                          "on sprint weekends. Omit to get every session of the weekend."),
    ] = None,
) -> list[SessionInfo]:
    """Find Formula 1 sessions (races, qualifying, practice) and their session_key.

    Every other tool needs a session_key, so call this first. Results are sorted by date.
    A country can host more than one Grand Prix in a season (Italy: Imola and Monza;
    United States: Miami, Austin and Las Vegas), so check meeting_name before picking one.
    """
    sessions = await client.get("sessions", year=year, session_name=session_name)
    if not sessions:
        raise ToolError(
            f"OpenF1 has no {session_name or ''} sessions for {year}. "
            "Data covers 2023 to the current season; future seasons appear once scheduled."
        )
    meetings = {m["meeting_key"]: m for m in await client.get("meetings", year=year)}
    candidates = [(session, meetings.get(session["meeting_key"], {})) for session in sessions]

    if location is not None and _words(location):
        scored = [(_match_quality(location, s, m), s, m) for s, m in candidates]
        best = max(quality for quality, _, _ in scored)
        candidates = [(s, m) for quality, s, m in scored if quality == best and quality > 0]

    now = dt.datetime.now(dt.UTC)
    found = [_session_info(session, meeting, now) for session, meeting in candidates]
    if not found:
        grand_prix = sorted({m["meeting_name"] for m in meetings.values()})
        raise ToolError(
            f"No {year} session matches location {location!r}. "
            f"Use a Grand Prix name, country, city or circuit. The {year} events are: {', '.join(grand_prix)}."
        )
    return sorted(found, key=lambda s: s.date_start)


def _session_info(session: dict[str, Any], meeting: dict[str, Any], now: dt.datetime) -> SessionInfo:
    end = dt.datetime.fromisoformat(session.get("date_end") or session["date_start"])
    return SessionInfo(
        session_key=session["session_key"],
        session_name=session["session_name"],
        meeting_name=meeting.get("meeting_name", ""),
        circuit=session["circuit_short_name"],
        location=session["location"],
        country=session["country_name"],
        date_start=session["date_start"],
        finished=end <= now,
        cancelled=bool(session.get("is_cancelled")),
    )


def _match_quality(query: str, session: dict[str, Any], meeting: dict[str, Any]) -> int:
    """How well ``query`` matches the session's GP name, location, country or circuit.

    2 = every query word is a whole word there, 1 = only word prefixes ("Ital" -> "Italy"),
    0 = no match. The caller keeps only the best level, so "Spa" means Spa-Francorchamps,
    not also the Spanish GP. Prefixes rather than substrings, so "USA" doesn't hit "Lusail".
    """
    words = set(_words(" ".join((
        meeting.get("meeting_name", ""),
        session["location"],
        session["country_name"],
        session["country_code"],
        session["circuit_short_name"],
    ))))
    parts = _words(query)
    if all(part in words for part in parts):
        return 2
    if all(any(word.startswith(part) for word in words) for part in parts):
        return 1
    return 0


def _words(text: str) -> list[str]:
    """'São Paulo Grand Prix' -> ['sao', 'paulo', 'gp'], so 'Sao Paulo GP' matches too."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    return re.findall(r"[a-z0-9]+", text.replace("grand prix", "gp"))


if __name__ == "__main__":
    mcp.run()
