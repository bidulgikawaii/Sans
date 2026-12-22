from Config import SPIRIT_TRIAL_LINKED_DAMAGE_RATIO


def plasma_beam_intersects_rect(
    x1,
    y1,
    x2,
    y2,
    direction_x,
    direction_y,
    rect,
    padding,
    start_offset,
):
    """Test a narrow beam segment, excluding the area just behind its source."""
    hitbox = rect.inflate(padding * 2, padding * 2)
    start = (
        x1 + direction_x * start_offset,
        y1 + direction_y * start_offset,
    )
    return bool(hitbox.clipline(start, (x2, y2))) or hitbox.collidepoint(start)


def apply_shield_activation(
    current_token,
    current_shield_hp,
    reported_token,
    player_hp,
    shield_hp,
):
    """Apply only newer shield activations; delayed packets cannot remove a shield."""
    if reported_token <= current_token or player_hp <= 0:
        return current_token, current_shield_hp
    return reported_token, shield_hp


def expire_shield(current_shield_hp, expires_at, now):
    if current_shield_hp <= 0 or expires_at <= now:
        return 0, 0.0
    return current_shield_hp, expires_at


def is_suicide_hit(attacker_id, target_id, skill_source):
    return attacker_id == target_id and skill_source == "자폭"


def resolve_hit_weapon_id(
    reported_weapon_id,
    verified_weapon_id,
    equipped_weapon_id,
    weapon_configs,
    default_weapon_id,
):
    """Prefer a verified projectile's weapon over client-reported attribution."""
    for weapon_id in (
        verified_weapon_id,
        reported_weapon_id,
        equipped_weapon_id,
    ):
        if isinstance(weapon_id, str) and weapon_id in weapon_configs:
            return weapon_id
    return default_weapon_id


def spirit_linked_body_damage(clone_damage, remainder=0):
    """Transfer 30% of clone damage to its linked player's body."""
    precision = 1000
    ratio_units = round(SPIRIT_TRIAL_LINKED_DAMAGE_RATIO * precision)
    accumulated_damage = max(0, int(clone_damage)) * ratio_units + int(remainder)
    return divmod(accumulated_damage, precision)
