"""Offline checks for display settings. CSV values are always in mA, V, mW."""
import unittest
from b2962b_axes import SCALES, parse_seconds, time_tick


class DisplaySettingsTests(unittest.TestCase):
    def test_units(self):
        self.assertEqual(0.001 * SCALES['Current']['μA'], 1.)
        self.assertEqual(0.001 * SCALES['Current']['nA'], 1000.)
        self.assertEqual(-1 * SCALES['Current']['pA'], -1e9)
        self.assertEqual(SCALES['Voltage']['mV'], 1000.)
        self.assertEqual(SCALES['Power']['μW'], 1000.)

    def test_time_input(self):
        for value in (0.05, 0.125, 1.25, 17., 1800.5, 86400.):
            self.assertEqual(parse_seconds(str(value)), value)
        for text in ('0', '-0.1', '', 'NaN', 'inf', '1e309', 'abc'):
            with self.assertRaises(ValueError):
                parse_seconds(text)

    def test_fractional_ticks(self):
        for span in (.002, .1, .25, 1., 5., 60., 1000.):
            ticks = [time_tick(100 + span * i / 10, span, 10) for i in range(11)]
            self.assertEqual(len(set(ticks)), 11)
