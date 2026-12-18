import unittest
from unittest.mock import patch

import pygame

from Config import (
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
    flagdown_pick_control_rects,
)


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


if __name__ == "__main__":
    unittest.main()