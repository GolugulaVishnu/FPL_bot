from fplbot.plan import chips, rules, squad

from .test_transfers import G3, _current, pool3

W = {"wildcard": 19, "freehit": 19, "3xc": 19}


def base():
    return chips.ChipDecision(None, ["Bench Boost: not available."])


def test_not_forced_with_time_to_spare():
    d = chips.plan_chips(base(), set(W), W, 16, wc_gain=5.0, fh_gain=3.0, tc_now=6.0, best_later_captain=(6.2, 18))
    assert d.chip is None and any("Expiring" in line for line in d.lines)


def test_thresholds_trigger_early():
    assert chips.plan_chips(base(), set(W), W, 16, 16.0, 3.0, 6.0, (6.2, 18)).chip == "wildcard"
    assert chips.plan_chips(base(), set(W), W, 16, 5.0, 11.0, 6.0, (6.2, 18)).chip == "freehit"


def test_forced_schedule_wildcard_first_then_best_captain_week():
    # GW17: 3 weeks, 3 chips -> Wildcard now.
    assert chips.plan_chips(base(), set(W), W, 17, 2.0, 1.0, 6.0, (6.5, 19)).chip == "wildcard"
    left = {"freehit": 19, "3xc": 19}
    # GW18: 2 weeks, 2 chips. Captain this week close to the best later week -> Triple Captain now.
    d = chips.plan_chips(base(), set(left), left, 18, None, 1.0, 6.0, (6.5, 19))
    assert d.chip == "3xc" and any("8-point floor" in line for line in d.lines)
    # Later week clearly better -> Free Hit now, Triple Captain kept for GW19.
    assert chips.plan_chips(base(), set(left), left, 18, None, 1.0, 5.0, (6.5, 19)).chip == "freehit"
    # GW19: last week, last chip.
    assert chips.plan_chips(base(), {"3xc"}, {"3xc": 19}, 19, None, None, 5.0, None).chip == "3xc"


def test_too_few_weeks_says_what_is_lost():
    d = chips.plan_chips(base(), set(W), W, 19, 2.0, 1.0, 6.0, None)
    assert d.chip == "wildcard" and any("will expire unused" in line for line in d.lines)


def test_wildcard_squad_from_current_team():
    projs, team_of = pool3()
    start = squad.pick_squad(projs, G3, rules.DEFAULT, team_of)
    owned = _current(start)
    victim = min((p for p in start.xi if p.position == "MID"), key=lambda p: p.xp_by_gw[9])
    for g in G3:
        victim.xp_by_gw[g] = 0.0
    wc = squad.pick_squad(projs, G3, rules.DEFAULT, team_of, current=owned, bank=0)
    normal = squad.pick_squad(projs, G3, rules.DEFAULT, team_of, current=owned, bank=0, free_transfers=1)
    assert victim.element in {p.element for p in wc.sold}
    assert wc.base_value >= normal.base_value - 1e-6 and wc.hits == 0


def test_triple_captain_in_its_best_week_with_one_spare_week():
    # GW16: 4 weeks, 3 chips (one spare). Captain projects best now -> Triple Captain now.
    d = chips.plan_chips(base(), set(W), W, 16, 2.0, 1.0, 6.0, (5.9, 18))
    assert d.chip == "3xc" and any("best remaining week" in line for line in d.lines)
    # A better week is still ahead -> wait.
    assert chips.plan_chips(base(), set(W), W, 16, 2.0, 1.0, 6.0, (6.4, 18)).chip is None
    # Plenty of weeks left (GW12): no early play.
    assert chips.plan_chips(base(), set(W), W, 12, 2.0, 1.0, 6.0, (5.9, 18)).chip is None
