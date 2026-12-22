import unittest
from unittest.mock import patch

import pygame

from Config import (
    FLAGDOWN_PICK_DURATION_MS,
    FLAGDOWN_SKILL_NAMES,
    REVERSE_SKILL_NAME,
    INVENTORY_SIZE,
    INVENTORY_X,
    INVENTORY_Y,
    QUICK_SLOT_GAP_X,
    QUICK_SLOT_SIZE,
    QUICK_SLOT_START_X,
    QUICK_SLOT_Y,
    SCREEN_HEIGHT,
    SCREEN_WIDTH,
)
from SkillAndSlot import (
    QuickSlot,
    SkillWindowItem,
    _ui_state,
    complete_flagdown_loadout,
    flagdown_pick_control_rects,
    flagdown_pick_remaining_ms,
    flagdown_weapon_button_rects,
    flagdown_skill_card_rects,
    flagdown_skill_scroll_limits,
    flagdown_skill_viewport_rect,
    clamp_flagdown_skill_scroll,
)
from Weapon import PRIMARY_WEAPON_IDS


class FlagdownPickUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pygame.init()

    def test_pick_controls_do_not_overlap_inventory_or_quick_slots(self):
        hint_rect, ready_rect = flagdown_pick_control_rects(
            SCREEN_WIDTH, SCREEN_HEIGHT
        )
        inventory_rect = pygame.Rect(INVENTORY_X, INVENTORY_Y, *INVENTORY_SIZE)
        slot_rects = [
            pygame.Rect(
                QUICK_SLOT_START_X + index * (QUICK_SLOT_SIZE + QUICK_SLOT_GAP_X),
                QUICK_SLOT_Y,
                QUICK_SLOT_SIZE,
                QUICK_SLOT_SIZE,
            )
            for index in range(3)
        ]

        self.assertFalse(hint_rect.colliderect(inventory_rect))
        self.assertFalse(ready_rect.colliderect(hint_rect))
        self.assertTrue(all(not ready_rect.colliderect(rect) for rect in slot_rects))

    def test_skill_and_slot_hover_intensity_eases_in_and_out(self):
        skill_item = SkillWindowItem(0, 0, "와드", is_owned=True)
        quick_slot = QuickSlot(0, 0, "Q")
        skill_item._hover_updated_at = 100
        quick_slot._hover_updated_at = 100

        with patch("SkillAndSlot.pygame.time.get_ticks", return_value=145):
            skill_item.update(skill_item.rect.center)
            quick_slot.update(quick_slot.rect.center)

        self.assertGreater(skill_item._hover_progress, 0)
        self.assertLess(skill_item._hover_progress, 1)
        self.assertGreater(quick_slot._hover_progress, 0)
        self.assertLess(quick_slot._hover_progress, 1)

        previous_skill_progress = skill_item._hover_progress
        previous_slot_progress = quick_slot._hover_progress
        with patch("SkillAndSlot.pygame.time.get_ticks", return_value=190):
            skill_item.update((-1, -1))
            quick_slot.update((-1, -1))

        self.assertLess(skill_item._hover_progress, previous_skill_progress)
        self.assertGreater(skill_item._hover_progress, 0)
        self.assertLess(quick_slot._hover_progress, previous_slot_progress)
        self.assertGreater(quick_slot._hover_progress, 0)

    def test_selected_skill_icon_eases_into_highlighted_scale(self):
        item = SkillWindowItem(10, 10, "와드", is_owned=True)
        previous_selection = _ui_state.selected_skill
        _ui_state.selected_skill = "와드"
        item._hover_updated_at = 100

        try:
            with patch("SkillAndSlot.pygame.time.get_ticks", return_value=145):
                item.update((-1, -1))
                item.draw(pygame.Surface((120, 120), pygame.SRCALPHA))
        finally:
            _ui_state.selected_skill = previous_selection

        self.assertGreater(item._selection_progress, 0)
        self.assertLess(item._selection_progress, 1)

    def test_flagdown_picker_has_three_columns_of_non_overlapping_cards(self):
        card_rects = flagdown_skill_card_rects(
            SCREEN_WIDTH, SCREEN_HEIGHT, FLAGDOWN_SKILL_NAMES
        )

        self.assertEqual(len(card_rects), len(FLAGDOWN_SKILL_NAMES))
        self.assertTrue(
            all(
                not first.colliderect(second)
                for index, first in enumerate(card_rects.values())
                for second in list(card_rects.values())[index + 1:]
            )
        )

    def test_flagdown_weapon_buttons_fit_in_one_row(self):
        button_rects = flagdown_weapon_button_rects(
            SCREEN_WIDTH,
            PRIMARY_WEAPON_IDS,
        )
        rects = list(button_rects.values())

        self.assertEqual(tuple(button_rects), PRIMARY_WEAPON_IDS)
        self.assertTrue(
            all(rect.left >= 0 and rect.right <= SCREEN_WIDTH for rect in rects)
        )
        self.assertTrue(all(rect.top == 158 and rect.bottom == 214 for rect in rects))
        self.assertTrue(
            all(
                not first.colliderect(second)
                for index, first in enumerate(rects)
                for second in rects[index + 1:]
            )
        )

    def test_flagdown_picker_scrolls_all_registered_skills(self):
        viewport = flagdown_skill_viewport_rect(SCREEN_WIDTH, SCREEN_HEIGHT)
        scroll_limit = flagdown_skill_scroll_limits(
            len(FLAGDOWN_SKILL_NAMES),
            viewport.height,
        )

        self.assertGreater(scroll_limit, 0)
        self.assertEqual(
            clamp_flagdown_skill_scroll(-100, len(FLAGDOWN_SKILL_NAMES), viewport.height),
            0,
        )
        self.assertEqual(
            clamp_flagdown_skill_scroll(
                scroll_limit + 100,
                len(FLAGDOWN_SKILL_NAMES),
                viewport.height,
            ),
            scroll_limit,
        )

    def test_reverse_shot_is_in_flagdown_registered_skills(self):
        self.assertIn(REVERSE_SKILL_NAME, FLAGDOWN_SKILL_NAMES)

    def test_flagdown_pick_countdown_expires_after_fifteen_seconds(self):
        self.assertEqual(FLAGDOWN_PICK_DURATION_MS, 15_000)
        self.assertEqual(flagdown_pick_remaining_ms(1000, 1000), 15_000)
        self.assertEqual(flagdown_pick_remaining_ms(1000, 15_999), 1)
        self.assertEqual(flagdown_pick_remaining_ms(1000, 16_000), 0)

    def test_timeout_fills_empty_slots_without_replacing_valid_picks(self):
        loadout = {"Q": "와드"}

        completed = complete_flagdown_loadout(loadout, {"보호막"})

        self.assertEqual(completed["Q"], "와드")
        self.assertEqual(len(completed), 3)
        self.assertNotIn("보호막", completed.values())
        self.assertEqual(len(set(completed.values())), 3)


if __name__ == "__main__":
    unittest.main()