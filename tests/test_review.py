from fplbot import review

CARD = """FPL BOT DECISION CARD | 2026-27 GW12 | FINAL
SUMMARY
  Chip: none
  Projected points GW12: 20.0 (incl. captain)

TRANSFERS
  OUT Old (AAA, MID) 7.3 weighted xP
  IN  New (BBB, MID, 6.4m) 18.5 weighted xP  -> +11.2

STARTING XI
  Pos Player               Team    £m  GW12 opp        xP   xP6w  mins  breakdown
  MID New (C)              BBB    6.4  AAA (H)       5.00   26.8    88  app +2.00
  FWD Star (V)             AAA    9.0  BBB (A)       4.00   25.0    90  app +2.00

BENCH (substitution order; slot 12 is always the reserve goalkeeper)
  Pos Player               Team    £m  GW12 opp        xP   xP6w  mins  breakdown
  GKP Keeper [12]          AAA    4.5  BBB (A)       3.00   20.0    90  app +2.00
  Order rule: likeliest to play first, then expected points (rules file C2).
"""


class FakeClient:
    def __init__(self, data):
        self.data = data

    def bootstrap(self, max_age=0):
        return self.data["bootstrap-static/"]

    def get(self, path, max_age=0):
        return self.data[path]

    def event_live(self, gw, max_age=0):
        return self.data[f"event/{gw}/live/"]


def fake():
    return FakeClient({
        "bootstrap-static/": {"total_players": 1000, "teams": [{"id": 1, "short_name": "AAA"}, {"id": 2, "short_name": "BBB"}],
                              "elements": [{"id": 10, "web_name": "New", "team": 2}, {"id": 11, "web_name": "Star", "team": 1},
                                           {"id": 12, "web_name": "Keeper", "team": 1}],
                              "events": [{"id": 12, "finished": True, "data_checked": True}]},
        "entry/1/history/": {"current": [{"event": 12, "points": 30, "event_transfers_cost": 0, "rank": 100,
                                           "points_on_bench": 2}]},
        "entry/1/event/12/picks/": {"active_chip": None, "picks": [
            {"element": 10, "position": 1, "is_captain": False}, {"element": 11, "position": 2, "is_captain": True},
            {"element": 12, "position": 12, "is_captain": False}]},
        "event/12/live/": {"elements": [{"id": 10, "stats": {"total_points": 2, "minutes": 0}},
                                        {"id": 11, "stats": {"total_points": 13, "minutes": 90}},
                                        {"id": 12, "stats": {"total_points": 2, "minutes": 90}}]},
    })


def test_parse_card():
    c = review.parse_card(CARD, 12)
    assert c.projected == 20.0 and c.chip == "none" and c.transfers_in == ["New"] and c.transfers_out == ["Old"]
    assert [(r.name, r.slot, r.xp) for r in c.rows] == [("New", "xi", 5.0), ("Star", "xi", 4.0), ("Keeper", "bench", 3.0)]
    assert c.captain.name == "New" and c.rows[1].vice


def test_review_compares_card_with_results():
    reviews = review.fetch_and_review(fake(), 1, {12: review.parse_card(CARD, 12)})
    r = reviews[0]
    assert r.actual_points == 30 and r.followed_squad and r.followed_xi and not r.followed_captain
    assert r.owner_captain == "Star" and r.owner_captain_points == 13 and r.best_captain.row.name == "Star"
    text = review.gw_text(r)
    assert "projected to play, didn't" in text and "big beat" in text and "captain differed" in text
    summary = review.summary_text(reviews)
    assert "Bias" in summary and "card picked the best (or tied) 0 of 1" in summary
