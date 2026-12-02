from __future__ import annotations

import json
import unittest

from badgecord.games import Game, find_games, parse_games


PAYLOAD = [
    {
        "id": "1",
        "name": "Good Game",
        "executables": [
            {"os": "win32", "name": "launcher.exe", "is_launcher": True},
            {"os": "win32", "name": "folder/good.exe", "is_launcher": False},
        ],
    },
    {
        "id": "2",
        "name": "Console Only",
        "executables": [{"os": "darwin", "name": "console.app"}],
    },
    {"id": "3", "name": "No Executable", "executables": []},
    {
        "id": "4",
        "name": "Duplicate",
        "executables": [{"os": "win32", "name": "dupe.exe"}],
    },
    {
        "id": "4",
        "name": "Duplicate again",
        "executables": [{"os": "win32", "name": "dupe2.exe"}],
    },
    {"id": "not-numeric", "name": "Weird", "executables": [{"os": "win32", "name": "x.exe"}]},
]


class GamesTest(unittest.TestCase):
    def test_filters_and_picks_non_launcher_basename(self) -> None:
        games = parse_games(json.dumps(PAYLOAD))
        self.assertEqual([game.name for game in games], ["Duplicate", "Good Game"])
        self.assertEqual(games[1].exe, "good.exe")
        self.assertEqual(games[0].name, "Duplicate")

    def test_rejects_non_array(self) -> None:
        with self.assertRaises(ValueError):
            parse_games(json.dumps({"id": "1"}))

    def test_find_games_prefers_exact_name(self) -> None:
        games = [
            Game("1", "Fallout 4 New Vegas", "falloutnv.exe"),
            Game("2", "Fallout 4", "fallout4.exe"),
        ]
        self.assertEqual(find_games(games, "fallout 4")[0].name, "Fallout 4")
        self.assertEqual(find_games(games, "NEW VEGAS")[0].name, "Fallout 4 New Vegas")
        self.assertEqual(find_games(games, "  "), [])


if __name__ == "__main__":
    unittest.main()
