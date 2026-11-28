from __future__ import print_function
import unittest
from jetbot_core.vn_normalizer import analyze_utterance as analyze

class TestVnNormalizer(unittest.TestCase):
    def test_emergency(self):
        for t in ['khoan dừng lại', 'đứng im', 'đừng đi nữa', 'stop']:
            self.assertTrue(analyze(t)['is_emergency_stop'])
    def test_sequence_stop(self):
        a = analyze('tiến lên hai giây rồi dừng lại')
        self.assertFalse(a['is_emergency_stop'])
        self.assertEqual(a['offline_steps'], [{'act':'forward','duration':2.0}, {'act':'stop'}])
    def test_three(self):
        self.assertEqual([s['act'] for s in analyze('đi thẳng một giây rưỡi rồi rẽ trái sau đó quét phòng')['offline_steps']], ['forward','left','scan'])
    def test_half(self): self.assertEqual(analyze('đi nửa giây')['offline_steps'][0]['duration'], .5)
    def test_decimal_words(self): self.assertFalse(analyze('đi không phẩy năm giây')['has_negation'])
    def test_suffix(self): self.assertEqual(analyze('rẽ trái đi')['offline_steps'], [{'act':'left','duration':.6}])
    def test_negation(self): self.assertEqual(analyze('đừng rẽ trái')['offline_steps'], [])
    def test_correction(self): self.assertTrue(analyze('đi thẳng à không rẽ phải đi')['has_negation'])
    def test_unknown_tail(self): self.assertFalse(analyze('đi tới chỗ ghế')['offline_complete'])
    def test_angle(self): self.assertAlmostEqual(analyze('rẽ trái chín mươi độ')['offline_steps'][0]['duration'], .65)
    def test_unicode(self):
        import unicodedata
        self.assertTrue(analyze(unicodedata.normalize('NFD','rẽ trái'))['offline_complete'])
    def test_clamp(self): self.assertEqual(analyze('đi 99 giây')['offline_steps'][0]['duration'], 4)

if __name__ == '__main__': unittest.main()

class TestPlannerCompletion(unittest.TestCase):
    def test_planner_emits_step_completed(self):
        from jetbot_core.navigation import LocalPlanner
        from jetbot_core.events import EventBus, EventType
        from jetbot_core.world import WorldState
        import time
        bus = EventBus()
        world = WorldState()
        planner = LocalPlanner({}, world, None, bus)
        events = []
        bus.subscribe(EventType.STEP_COMPLETED, events.append)
        planner.set_mode('left', .001, step_id='test')
        time.sleep(.003)
        planner._compute()
        self.assertEqual(events[0].payload['step_id'], 'test')
        planner._compute()
        self.assertEqual(len(events), 1)
