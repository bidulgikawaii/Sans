import unittest

from NetworkValues import parse_network_float, parse_network_int


class NetworkValueTests(unittest.TestCase):
    def test_integer_parser_uses_default_for_invalid_network_values(self):
        self.assertEqual(parse_network_int("12", 0, "counter"), 12)
        self.assertEqual(parse_network_int(None, 7, "counter"), 7)
        self.assertEqual(parse_network_int(float("inf"), 7, "counter"), 7)

    def test_float_parser_rejects_non_finite_network_values(self):
        self.assertEqual(parse_network_float("2.5", 0.0, "position"), 2.5)
        self.assertEqual(parse_network_float(float("nan"), 9.0, "position"), 9.0)
        self.assertEqual(parse_network_float(None, 9.0, "position"), 9.0)


if __name__ == "__main__":
    unittest.main()
