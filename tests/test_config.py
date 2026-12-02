from __future__ import annotations

import unittest

from badgecord.config import Config


class ConfigTest(unittest.TestCase):
    def test_normalise(self) -> None:
        config = Config(
            token="  Bearer abc.def.ghi  ",
            cookie="  cf_clearance=xyz ",
            locale="  ",
            timezone=" ",
            batch_size=999,
            batch_delay=-4,
        )
        config.normalise()
        self.assertEqual(config.token, "abc.def.ghi")
        self.assertEqual(config.cookie, "cf_clearance=xyz")
        self.assertEqual(config.locale, "en-US")
        self.assertEqual(config.timezone, "UTC")
        self.assertEqual(config.batch_size, 200)
        self.assertEqual(config.batch_delay, 0.0)


if __name__ == "__main__":
    unittest.main()
