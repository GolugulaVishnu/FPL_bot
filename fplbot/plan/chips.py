"""Chip decision for a gameweek (system-flow.md, section 5). One chip at most.

Order of checks when more than one qualifies: Bench Boost, Triple Captain, Wildcard, Free Hit.
Wildcard and Free Hit checks are not built yet; this module says so on the card
rather than silently skipping them.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .squad import SquadPlan

BENCH_BOOST_THRESHOLD = 14.5   # owner's rule: projected total of the 4 bench players
# Owner's rule (2026-11-05): play Triple Captain at 8+ projected points, judging the rest of the chip
# window (to GW19) including players who could be transferred in. A later week only justifies holding
# the chip if it is clearly better, by more than TRIPLE_CAPTAIN_MARGIN points.
TRIPLE_CAPTAIN_MIN_XP = 8.0
TRIPLE_CAPTAIN_MARGIN = 1.0


@dataclass
class ChipDecision:
    chip: str | None                  # "bboost", "3xc", "wildcard", "freehit" or None
    lines: list[str] = field(default_factory=list)


def decide(plan: SquadPlan, chips_available: set[str], first_gameweek: bool,
           best_later_captain: tuple | None = None) -> ChipDecision:
    """`best_later_captain`: (xP, gameweek[, player]) of the best captain score for the rest of the
    Triple Captain chip window, over owned players and affordable transfer targets. Without it, the
    planning horizon over the squad is used instead."""
    g0 = plan.gws[0]
    lines = []
    bench_total = sum(p.xp_by_gw[g0] for p in plan.bench)
    chip = None

    if "bboost" in chips_available:
        ok = bench_total >= BENCH_BOOST_THRESHOLD
        lines.append(f"Bench Boost: bench projects {bench_total:.1f} pts against the {BENCH_BOOST_THRESHOLD} threshold "
                     f"-> {'PLAY' if ok else 'hold'}.")
        if ok:
            chip = "bboost"
    else:
        lines.append("Bench Boost: not available.")

    cap = plan.captain
    if "3xc" in chips_available:
        if best_later_captain is not None:
            best_later, best_gw = best_later_captain[0], best_later_captain[1]
            who = f" {best_later_captain[2]}" if len(best_later_captain) > 2 else ""
            span = f"the rest of the chip window, owned or affordable players (best:{who} GW{best_gw})"
        else:
            best_later = max((max(p.xp_by_gw[g] for p in plan.squad) for g in plan.gws[1:]), default=0.0)
            span = f"the rest of the {len(plan.gws)}-week horizon"
        xp = cap.xp_by_gw[g0]
        ok = xp >= TRIPLE_CAPTAIN_MIN_XP and xp >= best_later - TRIPLE_CAPTAIN_MARGIN
        verdict = "qualifies" if ok else "hold"
        if not ok and xp >= TRIPLE_CAPTAIN_MIN_XP:
            verdict = f"hold (a later week is more than {TRIPLE_CAPTAIN_MARGIN:.0f} point better)"
        if ok and chip:
            verdict = "qualifies, but only one chip per gameweek and Bench Boost comes first"
        why = "" if ok or xp >= TRIPLE_CAPTAIN_MIN_XP else f" (below the {TRIPLE_CAPTAIN_MIN_XP:.0f}-point floor)"
        lines.append(f"Triple Captain: {cap.name} projects {xp:.2f} this week; best captain score in "
                     f"{span} is {best_later:.2f} -> {verdict}{why}.")
        if ok and not chip:
            chip = "3xc"
    else:
        lines.append("Triple Captain: not available.")

    if first_gameweek:
        lines.append("Wildcard: not needed (transfers are already unlimited before the team's first deadline).")
        lines.append("Free Hit: not allowed in a team's first gameweek.")
    else:
        lines.append("Wildcard / Free Hit: checks not built yet, so held this week.")
    return ChipDecision(chip, lines)


# Owner-approved proposals (2026-10-29): Wildcard when the fresh squad gains 15+ over the horizon,
# Free Hit when the one-week team gains 10+.
WILDCARD_GAIN = 15.0
FREE_HIT_GAIN = 10.0
EXPIRING = ("wildcard", "3xc", "freehit", "bboost")   # play order when forced: Wildcard's benefit lasts longest


def plan_chips(base: ChipDecision, available: set[str], windows: dict[str, int], g0: int,
               wc_gain: float | None, fh_gain: float | None, tc_now: float,
               best_later_captain: tuple | None) -> ChipDecision:
    """Use-it-or-lose-it planning for chips whose window is ending (owner, 2026-12-18).

    `base` is the ordinary decision (Bench Boost / Triple Captain rules). `windows` maps each available
    chip to the last gameweek of its current window. When the weeks left in a window are no more than
    the chips still unused in it, one must be played now or a chip is lost.
    """
    lines = [line for line in base.lines if not line.startswith("Wildcard / Free Hit:")]
    chip = base.chip
    if wc_gain is not None:
        lines.append(f"Wildcard: a fresh squad gains {wc_gain:+.1f} weighted xP over the horizon (plays at {WILDCARD_GAIN:.0f}+).")
    if fh_gain is not None:
        lines.append(f"Free Hit: a one-week team gains {fh_gain:+.1f} xP this week (plays at {FREE_HIT_GAIN:.0f}+).")
    if chip is None and wc_gain is not None and wc_gain >= WILDCARD_GAIN:
        chip = "wildcard"
    elif chip is None and fh_gain is not None and fh_gain >= FREE_HIT_GAIN:
        chip = "freehit"

    if windows:
        stop = min(windows.values())
        unused = [c for c in EXPIRING if c in available and windows.get(c) == stop]
        weeks_left = stop - g0 + 1
        if unused:
            names = ", ".join(_NAMES[c] for c in unused)
            lines.append(f"Expiring: {names} must be played by GW{stop} ({weeks_left} week(s) left including this one, "
                         f"one chip per week).")
        # Near the end of a window (at most one spare week), Triple Captain goes in its best remaining week:
        # waiting only risks rotation and a forced, worse week later (bot's call, 2026-12-18).
        later_tc = best_later_captain[0] if best_later_captain else 0.0
        if (chip is None and "3xc" in unused and weeks_left <= len(unused) + 1 and weeks_left > len(unused)
                and tc_now >= later_tc):
            chip = "3xc"
            lines.append(f"-> Triple Captain's best remaining week before GW{stop}: {tc_now:.2f} now vs {later_tc:.2f} at best "
                         f"later in the window, so it is played now (the 8-point floor gives way near expiry).")
        if chip is None and unused and weeks_left <= len(unused):
            later = best_later_captain[0] if best_later_captain else 0.0
            if "wildcard" in unused:
                chip = "wildcard"
            elif "3xc" in unused and (weeks_left == 1 or tc_now >= later - TRIPLE_CAPTAIN_MARGIN):
                chip = "3xc"
            elif "freehit" in unused:
                chip = "freehit"
            else:
                chip = unused[0]
            lines.append(f"-> Not enough weeks left to wait: playing {_NAMES[chip]} now so it is not lost"
                         f"{' (ahead of the 8-point floor, which only applies while there is time to wait)' if chip == '3xc' and tc_now < TRIPLE_CAPTAIN_MIN_XP else ''}.")
            if weeks_left < len(unused):
                lost = [c for c in unused if c != chip][weeks_left - 1:]
                lines.append(f"   Too few weeks for all of them: {', '.join(_NAMES[c] for c in lost)} will expire unused.")
    if chip and chip != base.chip:
        lines.append(f"Decision: {_NAMES[chip]}.")
    return ChipDecision(chip, lines)


_NAMES = {"wildcard": "Wildcard", "freehit": "Free Hit", "3xc": "Triple Captain", "bboost": "Bench Boost"}
