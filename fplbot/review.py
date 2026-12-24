"""Post-gameweek review: what each decision card projected against what actually happened.

Reads the bot's final cards from `decision-cards/<season>/`, and the actual results
from FPL's public pages (the team's history and picks, and each gameweek's live
player data). Writes one review per gameweek plus a season summary to `reviews/`.
The summary's bias table is the input for fixing the model: it shows, by
position, whether projections run high or low and how often projected starters
didn't play.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .fpl_api import FplPublicClient

BIG_MISS = 4.0   # points either way that count as a big miss for one player

# Column layout of a card's XI/bench rows (plan/card.py, _row).
_COLS = {"pos": (2, 6), "name": (6, 27), "team": (27, 32), "xp": (51, 57), "mins": (64, 70)}
_TAG = re.compile(r"\s*(\(C\)|\(V\)|\[\d+\])\s*$")


@dataclass
class CardRow:
    slot: str            # "xi" or "bench"
    pos: str
    name: str
    team: str
    xp: float
    mins: float
    captain: bool = False
    vice: bool = False


@dataclass
class Card:
    gw: int
    projected: float | None
    chip: str
    rows: list[CardRow] = field(default_factory=list)
    transfers_in: list[str] = field(default_factory=list)
    transfers_out: list[str] = field(default_factory=list)

    @property
    def captain(self) -> CardRow | None:
        return next((r for r in self.rows if r.captain), None)


def parse_card(text: str, gw: int) -> Card:
    card = Card(gw=gw, projected=None, chip="none")
    m = re.search(r"Projected points GW\d+: ([\d.]+)", text)
    if m:
        card.projected = float(m.group(1))
    m = re.search(r"^  Chip: (.+)$", text, re.MULTILINE)
    if m:
        card.chip = m.group(1).strip()
    card.transfers_out = re.findall(r"^  OUT (.+?) \(", text, re.MULTILINE)
    card.transfers_in = re.findall(r"(?:^  IN  |  ->  IN )(.+?) \(", text, re.MULTILINE)
    slot = None
    for line in text.splitlines():
        if line.startswith("STARTING XI"):
            slot = "xi"
        elif line.startswith("BENCH"):
            slot = "bench"
        elif not line.strip() or not line.startswith("  ") or line.startswith("  Order rule"):
            slot = None
        elif slot and not line.startswith("  Pos "):
            cut = lambda k: line[_COLS[k][0]:_COLS[k][1]].strip()
            try:
                xp, mins = float(cut("xp")), float(cut("mins"))
            except ValueError:
                continue
            raw = cut("name")
            card.rows.append(CardRow(slot, cut("pos"), _TAG.sub("", raw), cut("team"), xp, mins,
                                     captain="(C)" in raw, vice="(V)" in raw))
    return card


@dataclass
class PlayerResult:
    row: CardRow
    element: int | None
    points: int
    minutes: int


@dataclass
class GwReview:
    gw: int
    card: Card
    actual_points: int          # team points after transfer costs
    rank: int | None
    total_players: int
    players: list[PlayerResult]
    followed_squad: bool
    followed_xi: bool
    followed_captain: bool
    owner_captain: str | None
    owner_captain_points: int | None
    best_captain: PlayerResult | None
    bench_points: int
    active_chip: str | None


def fetch_and_review(client: FplPublicClient, entry: int, cards: dict[int, Card]) -> list[GwReview]:
    boot = client.bootstrap(max_age=1800)
    total = boot.get("total_players") or 0
    teams = {t["id"]: t["short_name"] for t in boot["teams"]}
    by_name = {(e["web_name"], teams[e["team"]]): e["id"] for e in boot["elements"]}
    by_web = {}
    for e in boot["elements"]:
        by_web.setdefault(e["web_name"], []).append(e["id"])
    names = {e["id"]: e["web_name"] for e in boot["elements"]}
    finished = {e["id"] for e in boot["events"] if e.get("finished") and e.get("data_checked")}
    hist = {r["event"]: r for r in client.get(f"entry/{entry}/history/", max_age=600).get("current", [])}

    out = []
    for gw in sorted(cards):
        if gw not in finished or gw not in hist:
            continue
        card = cards[gw]
        live = client.event_live(gw, max_age=10 * 365 * 24 * 3600)
        stats = {e["id"]: e["stats"] for e in live.get("elements", [])}
        picks = client.get(f"entry/{entry}/event/{gw}/picks/", max_age=10 * 365 * 24 * 3600)
        owned = [p["element"] for p in picks.get("picks", [])]
        xi = {p["element"] for p in picks.get("picks", []) if p.get("position", 99) <= 11}
        cap = next((p["element"] for p in picks.get("picks", []) if p.get("is_captain")), None)

        players = []
        for r in card.rows:
            el = by_name.get((r.name, r.team))
            if el is None and len(by_web.get(r.name, [])) == 1:
                el = by_web[r.name][0]   # player has since changed club
            s = stats.get(el, {})
            players.append(PlayerResult(r, el, int(s.get("total_points", 0)), int(s.get("minutes", 0))))
        card_ids = {p.element for p in players}
        card_xi = {p.element for p in players if p.row.slot == "xi"}
        card_cap = next((p.element for p in players if p.row.captain), None)
        xi_players = [p for p in players if p.row.slot == "xi"]
        h = hist[gw]
        out.append(GwReview(
            gw=gw, card=card, actual_points=h["points"] - h.get("event_transfers_cost", 0), rank=h.get("rank"),
            total_players=total, players=players,
            followed_squad=card_ids == set(owned), followed_xi=card_xi == xi,
            followed_captain=card_cap == cap,
            owner_captain=names.get(cap), owner_captain_points=int(stats.get(cap, {}).get("total_points", 0)) if cap else None,
            best_captain=max(xi_players, key=lambda p: p.points) if xi_players else None,
            bench_points=h.get("points_on_bench", 0), active_chip=picks.get("active_chip")))
    return out


def gw_text(r: GwReview) -> str:
    c = r.card
    L = [f"FPL BOT REVIEW | GW{r.gw}", "=" * 78]
    top = f" (top {100 * r.rank / r.total_players:.1f}%)" if r.rank and r.total_players else ""
    L.append(f"Points: {r.actual_points} actual vs {c.projected if c.projected is not None else '?'} projected on the card. "
             f"GW rank {r.rank:,}{top}." if r.rank else f"Points: {r.actual_points} actual vs {c.projected} projected.")
    L.append(f"Chip: card said {c.chip}; played {r.active_chip or 'none'}. Bench points: {r.bench_points}.")
    followed = [k for k, v in (("squad", r.followed_squad), ("XI", r.followed_xi), ("captain", r.followed_captain)) if not v]
    L.append("Card followed: yes." if not followed else f"Card followed: no ({', '.join(followed)} differed).")
    cap = next((p for p in r.players if p.row.captain), None)
    if cap:
        L.append(f"Captain: card {cap.row.name} {cap.points} pts (projected {cap.row.xp:.2f}); owner's captain "
                 f"{r.owner_captain} {r.owner_captain_points} pts; best in the XI {r.best_captain.row.name} "
                 f"{r.best_captain.points} pts.")
    if c.transfers_in:
        ins = [p for p in r.players if p.row.name in c.transfers_in]
        L.append("Transfers in: " + ", ".join(f"{p.row.name} {p.points} pts" for p in ins)
                 + f" (out: {', '.join(c.transfers_out)}).")
    L += ["", f"  {'Player':<20}{'Slot':<6}{'xP':>6}{'Pts':>5}{'Diff':>6}{'xMin':>6}{'Min':>5}  Note"]
    for p in r.players:
        diff = p.points - p.row.xp
        note = []
        if p.row.mins >= 60 and p.minutes == 0:
            note.append("projected to play, didn't")
        if abs(diff) >= BIG_MISS:
            note.append("big miss" if diff < 0 else "big beat")
        L.append(f"  {p.row.name[:19]:<20}{p.row.slot:<6}{p.row.xp:>6.2f}{p.points:>5}{diff:>+6.1f}"
                 f"{p.row.mins:>6.0f}{p.minutes:>5}  {', '.join(note)}")
    return "\n".join(L) + "\n"


def summary_text(reviews: list[GwReview]) -> str:
    L = ["FPL BOT REVIEW | SEASON SUMMARY", "=" * 78]
    if not reviews:
        return "\n".join(L + ["No reviewed gameweeks yet."]) + "\n"
    proj = [r.card.projected for r in reviews if r.card.projected is not None]
    act = sum(r.actual_points for r in reviews)
    L.append(f"Gameweeks GW{reviews[0].gw}-GW{reviews[-1].gw}: {act} actual points vs {sum(proj):.1f} projected "
             f"({act - sum(proj):+.1f}).")
    L.append("")
    L.append(f"  {'GW':>3}{'Proj':>7}{'Actual':>7}{'Top %':>8}  Chip       Followed")
    for r in reviews:
        top = f"{100 * r.rank / r.total_players:.1f}%" if r.rank and r.total_players else "-"
        fol = "yes" if (r.followed_squad and r.followed_xi and r.followed_captain) else "partly"
        L.append(f"  {r.gw:>3}{(r.card.projected or 0):>7.1f}{r.actual_points:>7}{top:>8}  {(r.active_chip or 'none'):<10} {fol}")

    rows = [p for r in reviews for p in r.players]
    L += ["", "Player projections (every squad player on every card):",
          f"  {'Position':<10}{'N':>4}{'Avg xP':>8}{'Avg pts':>8}{'Bias':>7}{'MAE':>6}{'No-shows':>10}"]
    for pos in ("GKP", "DEF", "MID", "FWD", "ALL"):
        ps = [p for p in rows if pos == "ALL" or p.row.pos == pos]
        if not ps:
            continue
        n = len(ps)
        axp = sum(p.row.xp for p in ps) / n
        apt = sum(p.points for p in ps) / n
        mae = sum(abs(p.points - p.row.xp) for p in ps) / n
        noshow = sum(1 for p in ps if p.row.mins >= 60 and p.minutes == 0)
        L.append(f"  {pos:<10}{n:>4}{axp:>8.2f}{apt:>8.2f}{axp - apt:>+7.2f}{mae:>6.2f}{noshow:>10}")
    L.append("  Bias = average projected minus average actual: positive means the model runs high.")

    caps = [(r, next((p for p in r.players if p.row.captain), None)) for r in reviews]
    caps = [(r, c) for r, c in caps if c and r.best_captain]
    if caps:
        hit = sum(1 for r, c in caps if c.points >= r.best_captain.points)
        L += ["", f"Captaincy: card's captain averaged {sum(c.points for _, c in caps) / len(caps):.1f} pts; "
                  f"best in the XI averaged {sum(r.best_captain.points for r, _ in caps) / len(caps):.1f}; "
                  f"card picked the best (or tied) {hit} of {len(caps)} weeks."]
    xi = [p for p in rows if p.row.slot == "xi"]
    if xi:
        mins_err = sum(abs(p.minutes - p.row.mins) for p in xi) / len(xi)
        L.append(f"Minutes: starters' expected minutes were off by {mins_err:.0f} on average.")
    return "\n".join(L) + "\n"


def load_cards(repo: Path, season: str) -> dict[int, Card]:
    cards = {}
    for f in sorted((repo / "decision-cards" / season).glob("gw*-final.txt")):
        gw = int(re.search(r"gw(\d+)", f.name).group(1))
        cards[gw] = parse_card(f.read_text(encoding="utf-8"), gw)
    return cards


def write(repo: Path, season: str, reviews: list[GwReview]) -> list[Path]:
    out_dir = repo / "reviews" / season
    out_dir.mkdir(parents=True, exist_ok=True)
    files = []
    for r in reviews:
        f = out_dir / f"gw{r.gw:02d}-review.txt"
        f.write_text(gw_text(r), encoding="utf-8")
        files.append(f)
    f = out_dir / "summary.txt"
    f.write_text(summary_text(reviews), encoding="utf-8")
    files.append(f)
    return files
