# -*- coding: utf-8 -*-
"""Unit tests for jetbot_core.vn_normalizer (no hardware, stdlib unittest)."""
from __future__ import print_function

import unittest

from jetbot_core.vn_normalizer import analyze_utterance


class TestAnalyzeUtterance(unittest.TestCase):
    def test_number_words_become_digits(self):
        r = analyze_utterance(u'tiến lên ba giây')
        self.assertEqual(r['normalized'], u'tiến lên 3 giây')
        self.assertEqual(r['offline_steps'], [{'act': 'forward', 'duration': 3.0}])

    def test_half_second_phrases(self):
        r = analyze_utterance(u'đi thẳng nửa giây')
        self.assertEqual(r['offline_steps'], [{'act': 'forward', 'duration': 0.5}])

    def test_multi_clause_split(self):
        r = analyze_utterance(u'đi thẳng 2 giây rồi quay trái')
        self.assertEqual(r['clauses'], [u'đi thẳng 2 giây', u'quay trái'])
        self.assertEqual([s['act'] for s in r['offline_steps']], ['forward', 'left'])
        self.assertTrue(r['offline_complete'])

    def test_stop_is_emergency(self):
        r = analyze_utterance(u'dừng lại')
        self.assertTrue(r['is_emergency_stop'])
        self.assertEqual(r['offline_steps'], [{'act': 'stop'}])

    def test_polite_stop_is_emergency(self):
        self.assertTrue(analyze_utterance(u'làm ơn dừng lại nhé')['is_emergency_stop'])

    def test_negated_move_is_emergency_but_has_no_steps(self):
        r = analyze_utterance(u'đừng đi nữa')
        self.assertTrue(r['is_emergency_stop'])
        self.assertTrue(r['has_negation'])
        self.assertEqual(r['offline_steps'], [])
        self.assertFalse(r['offline_complete'])

    def test_plain_move_is_not_emergency(self):
        r = analyze_utterance(u'tiến lên 3 giây')
        self.assertFalse(r['is_emergency_stop'])
        self.assertFalse(r['has_negation'])

    def test_empty_and_none_input(self):
        for text in (u'', None):
            r = analyze_utterance(text)
            self.assertFalse(r['is_emergency_stop'])
            self.assertEqual(r['offline_steps'], [])


if __name__ == '__main__':
    unittest.main()
