"""The WorldSeed model's own rules, in isolation.

The seed's motes are the game's central resource: feeding it drives five growth
stages that unlock beacons, extraction and stage abilities, and spending motes can
run it dead. Yet `models/world_seed.py` has no unit tests — its arithmetic is only
exercised through play, and beacon/extraction costs have regressed before.

This file builds a WorldSeed and checks each method against values worked out by
hand, not from the code:

* feed adds to both the mote pool and the cumulative total, and advances a stage
  only when the cumulative total reaches the next threshold (default
  0, 30, 75, 150, 300);
* spend_motes can run the seed dead at zero but never spends what it does not have;
* extraction_cost grows by two per prior extraction off a base of five;
* max_beacons equals the growth stage;
* clear_stress_box empties the most recently filled box.

Tests only — no production code changes.
"""
import unittest

from models.world_seed import WorldSeed


def make_seed(motes=15, stage=0, total=0, stress=None, alive=True):
    """Build a WorldSeed with explicit starting values."""
    return WorldSeed({
        "motes": motes,
        "growth_stage": stage,
        "total_motes_fed": total,
        "stress": list(stress) if stress is not None else [False, False],
        "alive": alive,
    })


class ConstructionTests(unittest.TestCase):
    """A fresh seed starts small: 15 motes, stage 0, two stress boxes, alive."""

    def test_defaults(self):
        s = WorldSeed({})
        self.assertEqual(s.motes, 15)
        self.assertEqual(s.growth_stage, 0)
        self.assertEqual(s.total_motes_fed, 0)
        self.assertEqual(s.stress, [False, False])
        self.assertTrue(s.alive)


class FeedTests(unittest.TestCase):
    """Feeding raises both the pool and the cumulative total and advances stages."""

    def test_a_feed_below_the_first_threshold_does_not_advance(self):
        s = make_seed()
        motes, changed = s.feed(29)
        self.assertEqual(motes, 44)
        self.assertEqual(s.total_motes_fed, 29)
        self.assertEqual(s.growth_stage, 0)
        self.assertFalse(changed)

    def test_reaching_the_first_threshold_advances_one_stage(self):
        s = make_seed()
        motes, changed = s.feed(30)
        self.assertEqual(motes, 45)
        self.assertEqual(s.growth_stage, 1)
        self.assertTrue(changed)

    def test_a_single_large_feed_walks_through_every_stage(self):
        s = make_seed()
        motes, changed = s.feed(300)
        self.assertEqual(motes, 315)
        self.assertEqual(s.growth_stage, 4)
        self.assertTrue(changed)

    def test_feeding_in_steps_reaches_the_same_stage_as_one_feed(self):
        s = make_seed()
        s.feed(15)
        s.feed(15)
        self.assertEqual(s.growth_stage, 1)
        self.assertEqual(s.total_motes_fed, 30)

    def test_stage_one_gains_a_third_stress_box(self):
        s = make_seed()
        s.feed(30)
        self.assertEqual(s.stress, [False, False, False])
        self.assertEqual(s.aspects[0], "Putting Down Roots Whether You Like It or Not")

    def test_reaching_stage_four_sets_its_aspects(self):
        s = make_seed()
        s.feed(300)
        self.assertEqual(s.growth_stage, 4)
        self.assertEqual(s.aspects[0], "Reality Plays By Its Rules Here")

    def test_a_feed_that_lands_between_thresholds_advances_but_stops(self):
        s = make_seed()
        motes, changed = s.feed(100)
        self.assertEqual(motes, 115)
        self.assertEqual(s.growth_stage, 2)   # past 30 and 75, not yet 150
        self.assertTrue(changed)


class SpendMotesTests(unittest.TestCase):
    """Spending can run the seed dead, but never spends what it does not have."""

    def test_spending_within_balance_keeps_the_seed_alive(self):
        s = make_seed(motes=15)
        self.assertTrue(s.spend_motes(10))
        self.assertEqual(s.motes, 5)
        self.assertTrue(s.alive)

    def test_spending_the_last_mote_runs_the_seed_dead(self):
        s = make_seed(motes=15)
        self.assertTrue(s.spend_motes(15))
        self.assertEqual(s.motes, 0)
        self.assertFalse(s.alive)

    def test_spending_more_than_the_balance_changes_nothing(self):
        s = make_seed(motes=15)
        self.assertFalse(s.spend_motes(20))
        self.assertEqual(s.motes, 15)
        self.assertTrue(s.alive)

    def test_spending_from_an_empty_seed_returns_false(self):
        s = make_seed(motes=0, alive=False)
        self.assertFalse(s.spend_motes(1))
        self.assertEqual(s.motes, 0)


class ExtractionCostTests(unittest.TestCase):
    """extraction_cost is 5 base plus 2 per prior extraction."""

    def test_costs_increase_by_two(self):
        s = make_seed()
        self.assertEqual(s.extraction_cost(0), 5)
        self.assertEqual(s.extraction_cost(1), 7)
        self.assertEqual(s.extraction_cost(2), 9)
        self.assertEqual(s.extraction_cost(3), 11)


class MaxBeaconsTests(unittest.TestCase):
    """max_beacons equals the growth stage."""

    def test_no_beacons_before_growth(self):
        self.assertEqual(make_seed(stage=0).max_beacons, 0)

    def test_beacon_cap_grows_with_the_stage(self):
        self.assertEqual(make_seed(stage=2).max_beacons, 2)
        self.assertEqual(make_seed(stage=4).max_beacons, 4)


class ClearStressBoxTests(unittest.TestCase):
    """clear_stress_box empties the most recently filled box."""

    def test_returns_false_with_nothing_to_clear(self):
        s = make_seed(stress=[False, False])
        self.assertFalse(s.clear_stress_box())
        self.assertEqual(s.stress, [False, False])

    def test_clears_the_last_filled_box(self):
        s = make_seed(stress=[False, True, True])
        self.assertTrue(s.clear_stress_box())
        self.assertEqual(s.stress, [False, True, False])

    def test_clears_from_a_full_track(self):
        s = make_seed(stress=[True, True, True])
        self.assertTrue(s.clear_stress_box())
        self.assertEqual(s.stress, [True, True, False])


class SerializationTests(unittest.TestCase):
    """to_dict round-trips back into an equivalent seed."""

    def test_to_dict_round_trips(self):
        s = make_seed(motes=42, stage=3, total=160, stress=[True, False, False])
        again = WorldSeed(s.to_dict())
        self.assertEqual(again.motes, 42)
        self.assertEqual(again.growth_stage, 3)
        self.assertEqual(again.total_motes_fed, 160)
        self.assertEqual(again.stress, [True, False, False])


if __name__ == "__main__":
    unittest.main()