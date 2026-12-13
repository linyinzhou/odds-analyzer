import unittest

from odds_analyzer.sources.recent_schedule import attach_schedules, schedule_text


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
        self.assertEqual([g["gap_days"] for g in schedule["home"]], [5, 2, 1, 1, 2])
        self.assertIn("Cup X 0-2 Roma", schedule_text(schedule))
        self.assertIn("距本场 5 天，完整休息日 4 天", schedule_text(schedule))
        self.assertIn("5 days since last match, 4 full rest days", schedule_text(schedule, english=True))
        schedule["home"][0]["gap_days"] = 1
        self.assertIn("距本场 1 天，完整休息日 0 天", schedule_text(schedule))

    def test_ambiguous_or_unavailable(self):
        def offline(path):
            raise TimeoutError()
        attach_schedules([self.match], str.lower, offline)
        self.assertNotIn("recent_schedule", self.match)
        self.match["home_team"] = "Other"
        attach_schedules([self.match], str.lower, self.load)
        self.assertNotIn("recent_schedule", self.match)
