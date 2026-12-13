import unittest

from update_nba_stats import build_period, empty_period, parse_game


class UpdateNbaStatsTests(unittest.TestCase):
    def test_parse_game_extracts_playing_box_score_rows(self):
        summary = {
            "boxscore": {
                "players": [{
                    "team": {
                        "abbreviation": "BOS",
                        "displayName": "Boston Celtics",
                    },
                    "statistics": [{
                        "labels": ["MIN", "PTS", "FG", "FT", "REB", "AST"],
                        "athletes": [
                            {
                                "athlete": {
                                    "id": "42",
                                    "displayName": "Example Player",
                                    "position": {"abbreviation": "G"},
                                },
                                "stats": ["30", "20", "7-15", "4-5", "6", "3"],
                            },
                            {
                                "athlete": {"id": "43", "displayName": "DNP"},
                                "didNotPlay": True,
                                "stats": [],
                            },
                        ],
                    }],
                }],
            },
        }

        rows = parse_game(summary, {"id": "game-1"}, "2026-12-12")

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], "42")
        self.assertEqual(rows[0]["teamAbbr"], "BOS")
        self.assertEqual(rows[0]["fga"], 15)
        self.assertEqual(rows[0]["fta"], 5)

    def test_build_period_averages_and_weights_true_shooting(self):
        games = [
            {"min": 30, "pts": 20, "reb": 5, "ast": 3, "fga": 15, "fta": 5},
            {"min": 20, "pts": 15, "reb": 3, "ast": 7, "fga": 12, "fta": 3},
        ]

        result = build_period(games)

        self.assertEqual(result["gp"], 2)
        self.assertEqual(result["min"], 25)
        self.assertEqual(result["pts"], 17.5)
        self.assertEqual(result["reb"], 4)
        self.assertEqual(result["ast"], 5)
        self.assertEqual(result["ts"], 0.573)

    def test_empty_period_uses_null_averages(self):
        result = empty_period()
        self.assertEqual(result["gp"], 0)
        self.assertIsNone(result["pts"])
        self.assertIsNone(result["ts"])


if __name__ == "__main__":
    unittest.main()
