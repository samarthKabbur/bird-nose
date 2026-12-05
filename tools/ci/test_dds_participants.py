#!/usr/bin/env python3
"""
Unit tests for dds_participants.py, fed captured socket listings.

Run with: python3 -m unittest discover -s tools/ci -p 'test_*.py'
Needs no ROS. The captures in testdata/ were taken on hero with ROS domain
42, with lines bound to the computer's own network addresses removed.
"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dds_participants as dp  # noqa: E402

DATA = Path(__file__).resolve().parent / 'testdata'


def capture(name):
    return (DATA / name).read_text(encoding='utf-8')


class PortFormula(unittest.TestCase):

    def test_metatraffic_ports_map_to_ids(self):
        # 7400 + 250 * 42 + 10 = 17910 is participant 0; each ID adds 2.
        self.assertEqual(dp.participant_ids([17910, 17912, 17972, 17974], 42), [0, 1, 31, 32])

    def test_user_data_ports_are_not_counted(self):
        # 17911, 17913: each participant's user-data unicast port (offset 11).
        self.assertEqual(dp.participant_ids([17911, 17913], 42), [])

    def test_other_domains_and_multicast_ports_are_ignored(self):
        # 17900 is domain 42's discovery multicast port, 18160 is domain 43's participant 0.
        self.assertEqual(dp.participant_ids([17900, 17901, 18160, 7410], 42), [])
        self.assertEqual(dp.participant_ids([18160], 43), [0])


class CapturedListings(unittest.TestCase):

    def test_ss_output_with_three_participants(self):
        ports = dp.parse_ports(capture('ss_uln_three_participants.txt'))
        self.assertEqual(dp.participant_ids(ports, 42), [0, 1, 2])

    def test_proc_net_udp_with_three_participants(self):
        ports = dp.parse_ports(capture('proc_net_udp_three_participants.txt'))
        self.assertEqual(dp.participant_ids(ports, 42), [0, 1, 2])

    def test_both_formats_agree_on_other_domains(self):
        for name in ('ss_uln_three_participants.txt', 'proc_net_udp_three_participants.txt'):
            self.assertEqual(dp.participant_ids(dp.parse_ports(capture(name)), 43), [], name)

    def test_ss_output_past_the_limit(self):
        # Taken during a scenario run on main, before Nav2 was composed.
        ids = dp.participant_ids(dp.parse_ports(capture('ss_uln_scenario_main.txt')), 42)
        self.assertEqual(ids, list(range(len(ids))))  # Fast DDS fills the lowest free IDs
        self.assertGreaterEqual(ids[-1], dp.MAX_INITIAL_PEERS)

    def test_ss_output_without_header(self):
        lines = capture('ss_uln_three_participants.txt').splitlines()[1:]
        self.assertEqual(dp.participant_ids(dp.parse_ports('\n'.join(lines)), 42), [0, 1, 2])

    def test_connected_sockets_in_proc_are_ignored(self):
        text = capture('proc_net_udp_three_participants.txt').replace(
            '00000000:45FA 00000000:0000 07', '00000000:45FA 0100007F:1234 01')
        self.assertEqual(dp.participant_ids(dp.parse_ports(text), 42), [0, 1])

    def test_empty_listing(self):
        self.assertEqual(dp.participant_ids(dp.parse_ports(''), 42), [])


class WatchFile(unittest.TestCase):

    def test_peak_over_samples(self):
        lines = ['# time_s\tpeak_id\tparticipants\tids',
                 '1.0\t-1\t0\t',
                 '3.0\t33\t30\t0,1,2,33',
                 '5.0\t20\t31\t0,1,20']
        self.assertEqual(dp.peak_of(lines), (33, 31))

    def test_no_samples(self):
        self.assertEqual(dp.peak_of([]), (-1, 0))

    def test_warning_points_to_the_docs(self):
        text = dp.warning_text(33)
        self.assertIn('33', text)
        self.assertIn('docs/ci.md', text)


if __name__ == '__main__':
    unittest.main()
