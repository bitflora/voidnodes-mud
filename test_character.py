"""The Character model's own rules, in isolation.

Combat (commands/combat.py) and the aspect and social compels (engine/aspects.py,
engine/social.py) all lean on Character for the parts of the FATE loop that decide
whether you keep going or get taken out: stress boxes, consequences, apply_damage,
fate points, what you're carrying and wearing. Today those methods are only poked
indirectly (a stray take_stress(2) in a few integration tests), so a regression in
the absorption or consequence logic could ship with no red light.

This file builds a Character from a plain data dict and checks each method against
values worked out from the FATE Core rules the README names, not from the
implementation's arithmetic:

* stress box i absorbs exactly i+1 shifts; a hit that fits checks the lowest box
  that holds it and leaves the bigger boxes for later;
* a consequence is the mildest tier that covers the shifts: mild -2, moderate -4,
  severe -6;
* apply_damage spends stress first, then a consequence, and only takes you out when
  the damage still will not fit;
* fate points, inventory and worn items behave as their docstrings say.

One path is left out on purpose: a single hit bigger than every stress box. Testing
it against the code's real behaviour would mean asserting a bug (it spends the
smallest box and forces a harsher consequence, where FATE spends the largest box), so
that case is reported separately with a reproduction. No production code changes.
"""
import unittest

from models.character import Character


def make_char(
    name="Miria",
    skills=None,
    stress=None,
    consequences=None,
    fate_points=3,
    refresh=3,
    inventory=None,
    worn=None,
    other_aspects=None,
):
    """Build a Character from a minimal data dict.

    Stresses default to a fresh three-box track; consequences default to empty.
    """
    return Character({
        "name": name,
        "aspects": {
            "high_concept": "Keeper of the Skerry",
            "trouble": "Too Much to Hold",
            "other": list(other_aspects or []),
        },
        "skills": dict(skills or {"Tend": 2, "Fight": 1}),
        "stress": list(stress) if stress is not None else [False, False, False],
        "consequences": dict(consequences or {"mild": None, "moderate": None, "severe": None}),
        "fate_points": fate_points,
        "refresh": refresh,
        "inventory": list(inventory or []),
        "worn": dict(worn or {}),
    })


class SkillLookupTests(unittest.TestCase):
    """get_skill and get_skill_name match a skill regardless of case."""

    def test_get_skill_finds_a_matching_skill(self):
        self.assertEqual(make_char(skills={"Fight": 3}).get_skill("Fight"), 3)

    def test_get_skill_is_case_insensitive(self):
        self.assertEqual(make_char(skills={"Notice": 2}).get_skill("notice"), 2)
        self.assertEqual(make_char(skills={"Notice": 2}).get_skill("NOTICE"), 2)

    def test_get_skill_defaults_to_zero_when_absent(self):
        self.assertEqual(make_char(skills={"Fight": 1}).get_skill("Ghost"), 0)

    def test_get_skill_name_returns_the_canonical_spelling(self):
        self.assertEqual(make_char(skills={"Fight": 1}).get_skill_name("fight"), "Fight")

    def test_get_skill_name_is_none_when_absent(self):
        self.assertIsNone(make_char(skills={"Fight": 1}).get_skill_name("ghost"))


class TakeStressTests(unittest.TestCase):
    """A hit that fits checks the lowest stress box that holds it.

    Box 0 absorbs 1, box 1 absorbs 2, box 2 absorbs 3. Expected boxes are worked
    out from that ladder, not from the code.
    """

    def test_one_shift_checks_the_first_box(self):
        c = make_char()
        self.assertEqual(c.take_stress(1), 0)
        self.assertEqual(c.stress, [True, False, False])

    def test_two_shifts_checks_the_second_box_not_the_first(self):
        c = make_char()
        self.assertEqual(c.take_stress(2), 0)
        self.assertEqual(c.stress, [False, True, False])

    def test_three_shifts_checks_the_third_box(self):
        c = make_char()
        self.assertEqual(c.take_stress(3), 0)
        self.assertEqual(c.stress, [False, False, True])

    def test_zero_shifts_changes_nothing(self):
        c = make_char()
        self.assertEqual(c.take_stress(0), 0)
        self.assertEqual(c.stress, [False, False, False])

    def test_negative_shifts_are_ignored(self):
        c = make_char()
        self.assertEqual(c.take_stress(-2), 0)
        self.assertEqual(c.stress, [False, False, False])

    def test_a_hit_skips_boxes_already_checked(self):
        c = make_char(stress=[True, False, False])
        self.assertEqual(c.take_stress(1), 0)
        self.assertEqual(c.stress, [True, True, False])

    def test_a_hit_uses_the_last_free_box_when_lower_ones_are_full(self):
        c = make_char(stress=[True, True, False])
        self.assertEqual(c.take_stress(3), 0)
        self.assertEqual(c.stress, [True, True, True])


class TakeConsequenceTests(unittest.TestCase):
    """A consequence is the mildest tier that covers the shifts: mild -2, moderate -4, severe -6."""

    def test_one_shift_is_a_mild_consequence(self):
        c = make_char()
        remaining, severity = c.take_consequence(1)
        self.assertEqual((remaining, severity), (0, "mild"))
        self.assertEqual(len(c.consequences["mild"]), 1)
        self.assertEqual(c.consequences["mild"][0]["text"], "Pending")

    def test_two_shifts_is_still_mild(self):
        c = make_char()
        remaining, severity = c.take_consequence(2)
        self.assertEqual((remaining, severity), (0, "mild"))

    def test_three_shifts_steps_up_to_moderate(self):
        c = make_char()
        remaining, severity = c.take_consequence(3)
        self.assertEqual((remaining, severity), (0, "moderate"))

    def test_four_shifts_is_moderate(self):
        c = make_char()
        remaining, severity = c.take_consequence(4)
        self.assertEqual((remaining, severity), (0, "moderate"))

    def test_five_shifts_steps_up_to_severe(self):
        c = make_char()
        remaining, severity = c.take_consequence(5)
        self.assertEqual((remaining, severity), (0, "severe"))

    def test_six_shifts_is_a_full_severe_consequence(self):
        c = make_char()
        remaining, severity = c.take_consequence(6)
        self.assertEqual((remaining, severity), (0, "severe"))

    def test_more_than_six_shifts_leaves_a_remainder_after_severe(self):
        c = make_char()
        remaining, severity = c.take_consequence(9)
        self.assertEqual((remaining, severity), (3, "severe"))


class ApplyDamageTests(unittest.TestCase):
    """apply_damage spends stress first, then a consequence."""

    def test_a_hit_within_a_box_takes_no_consequence(self):
        c = make_char()
        taken_out, severity = c.apply_damage(2)
        self.assertFalse(taken_out)
        self.assertIsNone(severity)
        self.assertEqual(c.stress, [False, True, False])
        self.assertEqual(len(c.consequences["mild"]), 0)

    def test_a_hit_that_uses_several_boxes_leaves_no_consequence(self):
        c = make_char()
        taken_out, severity = c.apply_damage(3)
        self.assertFalse(taken_out)
        self.assertIsNone(severity)
        self.assertEqual(c.stress, [False, False, True])

    def test_with_every_box_full_the_damage_becomes_a_consequence(self):
        c = make_char(stress=[True, True, True])
        taken_out, severity = c.apply_damage(2)
        self.assertFalse(taken_out)          # a mild consequence absorbs it
        self.assertEqual(severity, "mild")
        self.assertEqual(len(c.consequences["mild"]), 1)

    def test_zero_damage_changes_nothing(self):
        c = make_char()
        taken_out, severity = c.apply_damage(0)
        self.assertFalse(taken_out)
        self.assertIsNone(severity)
        self.assertEqual(c.stress, [False, False, False])


class TakenOutAndRecoveryTests(unittest.TestCase):
    """Taken-out is 'every stress box full'; stress clears and consequences heal."""

    def test_is_taken_out_only_when_every_box_is_full(self):
        self.assertFalse(make_char(stress=[True, False, False]).is_taken_out())
        self.assertTrue(make_char(stress=[True, True, True]).is_taken_out())

    def test_clear_stress_empties_every_box(self):
        c = make_char(stress=[True, False, True])
        c.clear_stress()
        self.assertEqual(c.stress, [False, False, False])

    def test_heal_consequence_removes_the_newest_entry(self):
        c = make_char(consequences={"mild": [{"text": "Bruised", "greyed": False}], "moderate": None, "severe": None})
        c.heal_consequence("mild")
        self.assertEqual(c.consequences["mild"], [])


class FatePointTests(unittest.TestCase):
    """Spending, gaining and refreshing fate points."""

    def test_spend_fate_point_decrements_when_possible(self):
        c = make_char(fate_points=2)
        self.assertTrue(c.spend_fate_point())
        self.assertEqual(c.fate_points, 1)

    def test_spend_fate_point_fails_at_zero(self):
        c = make_char(fate_points=0)
        self.assertFalse(c.spend_fate_point())
        self.assertEqual(c.fate_points, 0)

    def test_gain_fate_point_increments(self):
        c = make_char(fate_points=1)
        c.gain_fate_point()
        self.assertEqual(c.fate_points, 2)

    def test_refresh_only_raises_a_low_total_up_to_refresh(self):
        c = make_char(fate_points=0, refresh=3)
        c.refresh_fate_points()
        self.assertEqual(c.fate_points, 3)

    def test_refresh_leaves_a_high_total_untouched(self):
        c = make_char(fate_points=5, refresh=3)
        c.refresh_fate_points()
        self.assertEqual(c.fate_points, 5)


class InventoryTests(unittest.TestCase):
    """Adding, removing and checking inventory items."""

    def test_add_then_has_item(self):
        c = make_char()
        c.add_to_inventory("torch")
        self.assertTrue(c.has_item("torch"))

    def test_remove_returns_true_and_clears_the_item(self):
        c = make_char(inventory=["torch"])
        self.assertTrue(c.remove_from_inventory("torch"))
        self.assertFalse(c.has_item("torch"))

    def test_remove_of_a_missing_item_returns_false(self):
        c = make_char()
        self.assertFalse(c.remove_from_inventory("torch"))


class WornItemTests(unittest.TestCase):
    """Equipping to a body slot, and the rules that refuse or return it."""

    def test_wear_moves_the_item_from_inventory_to_the_slot(self):
        c = make_char(inventory=["feather"])
        self.assertTrue(c.wear_item("feather", "hands"))
        self.assertFalse(c.has_item("feather"))
        self.assertEqual(c.get_worn_item("hands"), "feather")

    def test_wear_is_refused_when_the_slot_is_occupied(self):
        c = make_char(inventory=["feather"], worn={"hands": "glove"})
        self.assertFalse(c.wear_item("feather", "hands"))
        self.assertEqual(c.get_worn_item("hands"), "glove")
        self.assertTrue(c.has_item("feather"))

    def test_wear_is_refused_when_the_item_is_not_held(self):
        c = make_char(inventory=[])
        self.assertFalse(c.wear_item("feather", "hands"))

    def test_remove_worn_returns_the_item_to_inventory(self):
        c = make_char(inventory=[], worn={"hands": "feather"})
        returned = c.remove_worn("hands")
        self.assertEqual(returned, "feather")
        self.assertIsNone(c.get_worn_item("hands"))
        self.assertTrue(c.has_item("feather"))

    def test_get_all_worn_lists_only_occupied_slots(self):
        c = make_char(worn={"hands": "feather", "torso": None, "head": "hood"})
        self.assertEqual(c.get_all_worn(), {"hands": "feather", "head": "hood"})

    def test_find_worn_by_item_locates_the_slot(self):
        c = make_char(worn={"hands": "feather"})
        self.assertEqual(c.find_worn_by_item("feather"), "hands")

    def test_find_worn_by_item_is_none_for_an_unworn_item(self):
        c = make_char(worn={"hands": "feather"})
        self.assertIsNone(c.find_worn_by_item("torch"))


class AllAspectsTests(unittest.TestCase):
    """get_all_aspects flattens the aspect slots and lists greyed wounds."""

    def test_all_aspects_include_consequence_wounds(self):
        c = make_char(
            other_aspects=["Salt-Touched"],
            consequences={"mild": [{"text": "Sore from the Void", "greyed": False}], "moderate": None, "severe": None},
        )
        aspects = c.get_all_aspects()
        self.assertIn("Keeper of the Skerry", aspects)
        self.assertIn("Too Much to Hold", aspects)
        self.assertIn("Salt-Touched", aspects)
        self.assertIn("Sore from the Void (mild)", aspects)

    def test_all_aspects_omit_consequences_when_none_are_taken(self):
        aspects = make_char().get_all_aspects()
        self.assertEqual(aspects, ["Keeper of the Skerry", "Too Much to Hold"])


if __name__ == "__main__":
    unittest.main()