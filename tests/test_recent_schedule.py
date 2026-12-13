import unittest
from datetime import date, timedelta

from odds_analyzer.sources.recent_schedule import _pressure, attach_schedules, schedule_text


class RecentScheduleTests(unittest.TestCase):
    def setUp(self):
        self.match = {"home_team": "Lazio", "away_team": "Roma",
                      "football_data_snapshot": {"utc_date": "2026-12-13T19:45:00Z"}}
        self.day = ('<a class="game" href="/match/test-123"><span class="time">19:45</span>'
                    '<span class="home"><span>Lazio</span></span><span class="away"><span>Roma</span></span></a>')

    def load(self, path):
        if path == "/matches/date-2026-12-13":
            return self.day
        self.assertEqual(path, "/match/test-123")
        def section(team):
            rows = "".join(
                f"<tr><td>{day:02}.12.2026</td><td>{cup}</td><td>X</td><td>0 - 2</td><td>{team}</td></tr>"
                for day, cup in [(14, "League"), (13, "League"), (11, "Club Friendly"),
                                 (6, "League"), (8, "Cup"), (8, "Cup"), (5, "League"),
                                 (4, "League"), (2, "League"), (1, "League")]
            )
            return f'<h2>{team} - Last Matches</h2></div><table class="games-stat">{rows}</table>'
        return '<div itemprop="startDate" content="2026-12-13T19:45">' + section("Lazio") + section("Roma")

    def test_pre_match_only(self):
        attach_schedules([self.match], str.lower, self.load)
        schedule = self.match["recent_schedule"]
        self.assertEqual(schedule["away_week_count"], 2)
        self.assertNotIn("matches_14d", schedule["away_pressure"])
        self.assertIn("记录不足", schedule_text(schedule))
        self.match["football_data_snapshot"]["utc_date"] = "2026-12-15T19:45:00Z"
        attach_schedules([self.match], str.lower, lambda path: self.load(
            "/matches/date-2026-12-13" if path.startswith("/matches/") else path
        ).replace("2026-12-13T", "2026-12-15T"))
        full = self.match["recent_schedule"]
        self.assertEqual(len(full["home"]), 5)
        self.assertEqual(full["home_pressure"]["matches_14d"], 8)
        self.assertEqual([g["gap_days"] for g in schedule["home"]], [5, 2, 1, 1, 2])
        self.assertIn("Cup X 0-2 Roma", schedule_text(schedule))
        self.assertIn("距本场 5 天，完整休息日 4 天", schedule_text(schedule))
        self.assertIn("5 days since last match, 4 full rest days", schedule_text(schedule, english=True))
        schedule["home"][0]["gap_days"] = 1
        self.assertIn("距本场 1 天，完整休息日 0 天", schedule_text(schedule))

    def test_pressure_window(self):
        target = date(2026, 12, 13)

        def pressure(*offsets):
            games = [{"date": (target - timedelta(days=n)).isoformat(), "gap_days": n}
                     for n in offsets]
            return _pressure(games, target)

        self.assertEqual(pressure(5, 7, 9, 11, 14, 15)["matches_14d"], 5)
        self.assertEqual(pressure(5, 7, 9, 11, 14, 15)["cumulative"], "high")
        self.assertEqual(pressure(3, 10, 15)["cumulative"], "normal")
        self.assertEqual(pressure(3, 10, 15)["recovery"], "high")
        self.assertEqual(pressure(5, 10, 15)["recovery"], "normal")
        self.assertEqual(pressure(4, 10, 15)["recovery"], "elevated")
        self.assertEqual(pressure(7, 15)["recovery"], "low")
        self.assertEqual(pressure(15)["cumulative"], "low")
        self.assertEqual(pressure(3, 6, 12, 15)["cumulative"], "normal")
        self.assertEqual(pressure(3, 6, 9, 15)["cumulative"], "high")
        self.assertEqual(pressure(7, 15, 22, 35, 42)["cumulative"], "low")  # Lazio
        self.assertEqual(pressure(5, 9, 14, 18, 22)["cumulative"], "elevated")  # Roma
        self.assertEqual(pressure(5, 10, 15, 20)["cumulative"], "elevated")
        self.assertEqual(pressure(5, 10, 16, 21, 26)["cumulative"], "normal")
        self.assertEqual(pressure(4, 8, 12, 18)["cumulative"], "high")
        self.assertEqual(pressure(6, 10, 14, 18)["cumulative"], "high")
        self.assertEqual(pressure(2, 5, 10, 14, 19)["cumulative"], "elevated")
        self.assertNotIn("cumulative", pressure(4, 8))

    def test_manual_kickoff_and_saved_pressure(self):
        from odds_analyzer.jobs.refresh_evening_slate import _attach_bilingual_reports

        del self.match["football_data_snapshot"]
        self.match["kickoff_time"] = "2026-12-14 03:45"
        attach_schedules([self.match], str.lower, self.load)
        schedule = self.match["recent_schedule"]
        schedule["home_pressure"].update(matches_14d=3, cumulative="normal")
        for game, gap in zip(schedule["home"], [5, 4, 5, 4, 4]):
            game["gap_days"] = gap
        report = _attach_bilingual_reports([self.match])[0]
        self.assertEqual(report["recent_schedule"]["home_pressure"]["cumulative"], "elevated")
        self.assertIn("累积赛程压力较高", report["report_zh"])
        self.assertEqual(schedule["home_pressure"]["cumulative"], "normal")

    def test_ambiguous_or_unavailable(self):
        def offline(path):
            raise TimeoutError()
        attach_schedules([self.match], str.lower, offline)
        self.assertNotIn("recent_schedule", self.match)
        self.match["home_team"] = "Other"
        attach_schedules([self.match], str.lower, self.load)
        self.assertNotIn("recent_schedule", self.match)
