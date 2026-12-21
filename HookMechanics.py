import math

import pygame

from Config import (
    GRAB_COLLISION_RADIUS,
    GRAB_COLLISION_STEP,
    GRAB_MAX_PULL_DURATION_MS,
    GRAB_MAX_RANGE,
    GRAB_PROJECTILE_SPEED,
    GRAB_PULL_SPEED,
    GRAB_RETRACT_SPEED,
    GRAB_STOP_DISTANCE,
)


def segment_rect_entry(start, end, rect):
    """Return the first fraction where a segment enters a rectangle."""
    start_x, start_y = start
    delta_x = end[0] - start_x
    delta_y = end[1] - start_y
    minimum = 0.0
    maximum = 1.0

    for origin, delta, lower, upper in (
        (start_x, delta_x, rect.left, rect.right),
        (start_y, delta_y, rect.top, rect.bottom),
    ):
        if abs(delta) < 1e-9:
            if origin < lower or origin > upper:
                return None
            continue
        first = (lower - origin) / delta
        second = (upper - origin) / delta
        if first > second:
            first, second = second, first
        minimum = max(minimum, first)
        maximum = min(maximum, second)
        if minimum > maximum:
            return None

    return minimum


def draw_mana_drain_beam(surface, start, end, frames, now_ms, zoom=1.0):
    """Draw the animated mana-drain beam from the owner to the hook head."""
    if not frames:
        return False
    start_x, start_y = start
    end_x, end_y = end
    delta_x = end_x - start_x
    delta_y = end_y - start_y
    length = math.hypot(delta_x, delta_y)
    if length <= 1:
        return False

    frame = frames[(int(now_ms or 0) // 55) % len(frames)]
    beam_height = max(12, round(36 * zoom))
    beam = pygame.transform.smoothscale(
        frame, (max(1, round(length)), beam_height)
    )
    beam = pygame.transform.rotate(beam, -math.degrees(math.atan2(delta_y, delta_x)))
    center = (round((start_x + end_x) / 2), round((start_y + end_y) / 2))
    surface.blit(beam, beam.get_rect(center=center))
    return True


class GrabHook:
    """Time-based hook projectile, target pull, and return animation."""

    def __init__(self):
        self.state = "idle"
        self.owner = None
        self.x = 0.0
        self.y = 0.0
        self.direction_x = 0.0
        self.direction_y = 0.0
        self.travelled = 0.0
        self.target_id = None
        self.target_x = 0.0
        self.target_y = 0.0
        self.pull_elapsed = 0.0
        self.hook_id = None

    @property
    def is_active(self):
        return self.state not in ("idle", "ended")

    def launch(self, owner, start, direction, hook_id=None):
        direction_x, direction_y = direction
        length = math.hypot(direction_x, direction_y)
        if length <= 1e-9:
            return False
        self.owner = owner
        self.x, self.y = start
        self.direction_x = direction_x / length
        self.direction_y = direction_y / length
        self.travelled = 0.0
        self.target_id = None
        self.target_x = self.x
        self.target_y = self.y
        self.pull_elapsed = 0.0
        self.hook_id = hook_id
        self.state = "outbound"
        return True

    @staticmethod
    def _owner_center(owner):
        return owner.rect.centerx, owner.rect.centery

    def _begin_return(self):
        self.state = "retracting"
        self.target_id = None

    def update(self, delta_seconds, targets, wall_collision):
        """Advance one frame; targets are (id, rect, target_object) tuples."""
        if not self.is_active or self.owner is None:
            return None
        delta_seconds = max(0.0, min(float(delta_seconds), 0.1))
        if delta_seconds <= 0.0:
            return None
        owner_x, owner_y = self._owner_center(self.owner)

        if self.state == "hit":
            self.state = "pulling"

        if self.state == "outbound":
            remaining = max(0.0, GRAB_MAX_RANGE - self.travelled)
            distance = min(GRAB_PROJECTILE_SPEED * delta_seconds, remaining)
            steps = max(1, math.ceil(distance / max(1.0, GRAB_COLLISION_STEP)))
            step_x = self.direction_x * distance / steps
            step_y = self.direction_y * distance / steps

            for _ in range(steps):
                next_x = self.x + step_x
                next_y = self.y + step_y
                if wall_collision and wall_collision(
                    self.x, self.y, next_x, next_y,
                    math.ceil(GRAB_COLLISION_RADIUS),
                ):
                    self._begin_return()
                    break

                hits = []
                for target_id, rect, target_object in targets:
                    expanded = rect.inflate(
                        round(GRAB_COLLISION_RADIUS * 2),
                        round(GRAB_COLLISION_RADIUS * 2),
                    )
                    entry = segment_rect_entry(
                        (self.x, self.y), (next_x, next_y), expanded
                    )
                    if entry is not None:
                        hits.append((entry, target_id, rect, target_object))
                if hits:
                    entry, self.target_id, rect, target_object = min(
                        hits, key=lambda hit: hit[0]
                    )
                    self.x += step_x * entry
                    self.y += step_y * entry
                    self.target_x, self.target_y = rect.center
                    self.state = "hit"
                    return self.target_id

                self.x = next_x
                self.y = next_y
                self.travelled += math.hypot(step_x, step_y)

            if self.state == "outbound" and (
                distance <= 0.0 or self.travelled >= GRAB_MAX_RANGE
            ):
                self._begin_return()

        if self.state == "pulling":
            target = next(
                (entry for entry in targets if entry[0] == self.target_id),
                None,
            )
            if target is None:
                self._begin_return()
            else:
                _, rect, target_object = target
                if (
                    getattr(target_object, "Hp", 1) <= 0
                    or (
                        isinstance(target_object, dict)
                        and target_object.get("hp", 1) <= 0
                    )
                ):
                    self._begin_return()
                else:
                    target_x, target_y = rect.center
                    delta_x = owner_x - target_x
                    delta_y = owner_y - target_y
                    distance = math.hypot(delta_x, delta_y)
                    self.target_x, self.target_y = target_x, target_y
                    if distance <= GRAB_STOP_DISTANCE:
                        self._begin_return()
                    elif hasattr(target_object, "Move"):
                        move_distance = min(
                            GRAB_PULL_SPEED * delta_seconds,
                            distance - GRAB_STOP_DISTANCE,
                        )
                        target_object.Move(
                            delta_x / distance * move_distance,
                            delta_y / distance * move_distance,
                        )
                        self.target_x, self.target_y = rect.center
                        distance = math.hypot(
                            owner_x - self.target_x, owner_y - self.target_y
                        )
                        if distance <= GRAB_STOP_DISTANCE:
                            self._begin_return()
                    self.x, self.y = self.target_x, self.target_y
                    self.pull_elapsed += delta_seconds
                    if self.pull_elapsed * 1000 >= GRAB_MAX_PULL_DURATION_MS:
                        self._begin_return()

        if self.state == "retracting":
            owner_x, owner_y = self._owner_center(self.owner)
            delta_x = owner_x - self.x
            delta_y = owner_y - self.y
            distance = math.hypot(delta_x, delta_y)
            step = GRAB_RETRACT_SPEED * delta_seconds
            if distance <= step or distance <= 1.0:
                self.x, self.y = owner_x, owner_y
                self.state = "ended"
            elif distance > 0:
                self.x += delta_x / distance * step
                self.y += delta_y / distance * step

        return None

    def draw(self, surface, camera_x=0, camera_y=0, zoom=1.0, effect_frames=None, now_ms=None):
        if not self.is_active or self.owner is None:
            return
        start_x, start_y = self._owner_center(self.owner)
        if self.state in ("pulling", "hit"):
            end_x, end_y = self.target_x, self.target_y
        else:
            end_x, end_y = self.x, self.y
        start = (
            round((start_x - camera_x) * zoom),
            round((start_y - camera_y) * zoom),
        )
        end = (
            round((end_x - camera_x) * zoom),
            round((end_y - camera_y) * zoom),
        )
        mana_beam_drawn = draw_mana_drain_beam(
            surface, start, end, effect_frames, now_ms, zoom
        )
        if not mana_beam_drawn:
            line_width = max(2, round(5 * zoom))
            pygame.draw.line(surface, (45, 37, 32), start, end, line_width + 3)
            pygame.draw.line(surface, (221, 177, 101), start, end, line_width)
            distance = math.dist(start, end)
            link_count = min(60, int(distance // max(12, 16 * zoom)))
            for index in range(1, link_count):
                ratio = index / link_count
                point = (
                    round(start[0] + (end[0] - start[0]) * ratio),
                    round(start[1] + (end[1] - start[1]) * ratio),
                )
                pygame.draw.circle(
                    surface, (255, 222, 155), point, max(1, round(2 * zoom))
                )
            projectile_radius = max(3, round(GRAB_COLLISION_RADIUS * zoom))
            pygame.draw.circle(surface, (65, 50, 36), end, projectile_radius)
            pygame.draw.circle(
                surface, (255, 190, 85), end, max(2, round(projectile_radius * 0.65))
            )
