from __future__ import annotations

import unittest

from badgecord.config import Config
from badgecord.games import Game
from badgecord.science import (
    GAME_TIME_EPOCH_MS,
    HEARTBEAT_INTERVAL_MS,
    ClientSession,
    DiscordAPI,
    count_session_events,
    max_backdate_hours,
)


GAME = Game(id="356875221078245376", name="Overwatch", exe="overwatch.exe")


def make_api(fingerprint: str = "") -> DiscordAPI:
    config = Config(token="test", fingerprint=fingerprint)
    session = ClientSession("heartbeat", "launch", "super-props")
    return DiscordAPI(config, session=session)


class SessionEventsTest(unittest.TestCase):
    def test_one_hour_has_native_five_minute_slices(self) -> None:
        api = make_api()
        start = 1_800_000_000_000
        events = list(api.iter_session_events(GAME, 3_600_000, start))

        self.assertEqual(len(events), 14)  # launch + initial + 12 slices
        self.assertEqual(events[0]["type"], "launch_game")
        self.assertEqual(events[1]["type"], "running_game_heartbeat")
        self.assertTrue(events[1]["properties"]["initial_heartbeat"])
        self.assertFalse(events[1]["properties"]["final_heartbeat"])

        heartbeats = [event for event in events if event["type"] == "running_game_heartbeat"]
        self.assertEqual(sum(h["properties"]["duration_tracked_ms"] for h in heartbeats), 3_600_000)
        self.assertEqual(heartbeats[-1]["properties"]["duration_tracked_ms"], HEARTBEAT_INTERVAL_MS)
        self.assertTrue(heartbeats[-1]["properties"]["final_heartbeat"])

    def test_timestamps_are_monotonic_and_sequences_increase(self) -> None:
        api = make_api()
        start = 1_800_000_000_000
        events = list(api.iter_session_events(GAME, 900_000, start))
        timestamps = [event["properties"]["client_send_timestamp"] for event in events]
        sequences = [event["properties"]["event_sequence_number"] for event in events]

        self.assertEqual(timestamps, sorted(timestamps))
        self.assertEqual(sequences, list(range(1, len(events) + 1)))

    def test_zero_duration_still_closes_session(self) -> None:
        api = make_api()
        events = list(api.iter_session_events(GAME, 0, 1_800_000_000_000))
        self.assertEqual(len(events), 3)
        self.assertTrue(events[-1]["properties"]["final_heartbeat"])
        self.assertEqual(events[-1]["properties"]["duration_tracked_ms"], 0)

    def test_fingerprint_is_only_added_when_set(self) -> None:
        plain = make_api().build_launch(GAME, 1_800_000_000_000)
        signed = make_api("abc123").build_launch(GAME, 1_800_000_000_000)
        self.assertNotIn("executable_fingerprint", plain["properties"])
        self.assertEqual(signed["properties"]["executable_fingerprint"], "abc123")

    def test_event_counter(self) -> None:
        self.assertEqual(count_session_events(3_600_000), 14)
        self.assertEqual(count_session_events(0), 3)

    def test_backdate_window_starts_in_2025(self) -> None:
        self.assertEqual(GAME_TIME_EPOCH_MS, 1765152000000)
        self.assertGreater(max_backdate_hours(1_800_000_000_000), 0)


if __name__ == "__main__":
    unittest.main()
