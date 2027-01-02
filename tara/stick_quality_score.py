"""Generic quality scoring for stick-figure videos.

One rubric for every stick story (bench, race, or anything else): the
caller supplies *evidence* gathered from the rendered frames/audio --
outcome observed, anatomy measurements, caption cues, loudness, poster
facts -- and this module turns it into per-category scores on a 0-10
scale, a weighted overall, and a pass/reject verdict.

Evidence is deliberately flexible.  Keys may be flat or nested under a
section (``anatomy`` / ``anatomy_profile``, ``gait``, ``continuity``,
``props``, ``camera``, ``captions``, ``audio``, ``poster``, ``story``),
and values may be booleans, fractions, counts, measurements or short
strings, whichever the measuring code naturally produces.  Nothing here
is specific to a story, character or prop.

Fail-closed rule: missing evidence is *unverified*, never a pass.  An
unverified check earns only ``UNVERIFIED_CREDIT`` (40%) of its weight,
so a category with no evidence at all scores 4.0 -- below the 5.0
category floor -- and a half-verified category is capped at 7.0 no
matter how good the verified half is.

Verdict is ``reject`` when any of these hold:

* weighted overall < 7.0, or
* any category < 5.0, or
* a critical check fails: story outcome wrong, hands/shoulders on the
  same side, weird/segmented character or oversized accessory,
  wrong overlap depth, an anchored object moved, or captions misaligned (a
  critical failure also caps its category below the 5.0 floor).

History helpers (JSON-lines file) plus baseline comparison and a
markdown trend report make quality regressions across renders visible
instead of anecdotal.
"""
from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path

CATEGORY_WEIGHTS = {
    "story_outcome": 0.20,
    "anatomy_profile": 0.15,
    "gait_pose": 0.13,
    "continuity_anchored": 0.12,
    "props_layering": 0.10,
    "camera": 0.07,
    "captions_hud": 0.10,
    "audio_music": 0.08,
    "poster": 0.05,
}
CATEGORIES = tuple(CATEGORY_WEIGHTS)

OVERALL_FLOOR = 7.0
CATEGORY_FLOOR = 5.0
UNVERIFIED_CREDIT = 0.4
REGRESSION_OVERALL_DROP = 0.3
REGRESSION_CATEGORY_DROP = 1.0

# Nested evidence section aliases per category (flat keys always work).
_SECTIONS = {
    "story_outcome": ("story_outcome", "story", "outcome"),
    "anatomy_profile": ("anatomy_profile", "anatomy"),
    "gait_pose": ("gait_pose", "gait", "pose"),
    "continuity_anchored": ("continuity_anchored", "continuity"),
    "props_layering": ("props_layering", "props", "layering"),
    "camera": ("camera",),
    "captions_hud": ("captions_hud", "captions", "caption", "hud"),
    "audio_music": ("audio_music", "audio", "music"),
    "poster": ("poster",),
}

_MISSING = object()


# --------------------------------------------------------------------------
# Evidence lookup helpers
# --------------------------------------------------------------------------

def _lookup(evidence: dict, category: str, *keys: str):
    """First present value among ``keys`` in the category section(s),
    then at the top level.  Returns ``_MISSING`` when absent/None."""
    for section_name in _SECTIONS.get(category, (category,)):
        section = evidence.get(section_name)
        if isinstance(section, dict):
            for key in keys:
                value = section.get(key, _MISSING)
                if value is not _MISSING and value is not None:
                    return value
    for key in keys:
        value = evidence.get(key, _MISSING)
        if value is not _MISSING and value is not None:
            return value
    return _MISSING


def _is_number(value) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(float(value)))


def _as_bool(value):
    """Interpret bool / fraction / count / common strings; None if unclear.

    Fractions (0..1 floats) pass at >= 0.75; counts pass when >= 1 for a
    plain presence value.  Callers needing a stricter count handle it
    themselves before falling back to this.
    """
    if isinstance(value, bool):
        return value
    if _is_number(value):
        number = float(value)
        if 0.0 <= number <= 1.0 and isinstance(value, float):
            return number >= 0.75
        return number >= 1
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "yes", "pass", "passed", "ok", "present",
                       "visible", "clear", "aligned", "stable"}:
            return True
        if lowered in {"false", "no", "fail", "failed", "missing",
                       "absent", "hidden", "misaligned", "moved"}:
            return False
    return None


def _bool_check(evidence, category, name, keys, *, invert=False,
                critical=False, detail_pass="", detail_fail=""):
    value = _lookup(evidence, category, *keys)
    if value is _MISSING:
        return _check(name, None, "unverified: no evidence supplied",
                      critical=critical)
    # A list/tuple of offending items (e.g. moved objects, clipping
    # events): non-empty means the bad thing happened.
    if isinstance(value, (list, tuple, set)):
        happened = len(value) > 0
        passed = not happened if invert else happened
        detail = (f"{name}: {len(value)} item(s) reported"
                  + (f" ({', '.join(str(v) for v in list(value)[:4])})"
                     if happened else ""))
        return _check(name, passed, detail, critical=critical)
    parsed = _as_bool(value)
    if parsed is None:
        return _check(name, None,
                      f"unverified: unrecognised evidence {value!r}",
                      critical=critical)
    passed = not parsed if invert else parsed
    detail = (detail_pass if passed else detail_fail) or f"{name}={value!r}"
    return _check(name, passed, detail, critical=critical)


def _check(name, passed, detail, *, critical=False, weight=1.0):
    return {"name": name, "pass": passed, "detail": detail,
            "critical": bool(critical), "weight": float(weight)}


def _norm_text(value) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")


# --------------------------------------------------------------------------
# Category scorers: evidence -> list of checks
# --------------------------------------------------------------------------

def _story_checks(evidence):
    checks = []
    explicit = _lookup(evidence, "story_outcome",
                       "outcome_correct", "outcome_matches", "outcome_ok")
    expected = _lookup(evidence, "story_outcome",
                       "outcome_expected", "expected_outcome", "expected")
    observed = _lookup(evidence, "story_outcome",
                       "outcome_observed", "observed_outcome", "observed")
    if explicit is not _MISSING and _as_bool(explicit) is not None:
        passed = _as_bool(explicit)
        checks.append(_check(
            "outcome_matches", passed,
            f"outcome {'matches' if passed else 'does not match'} the brief",
            critical=True, weight=2.0))
    elif expected is not _MISSING and observed is not _MISSING:
        exp, obs = _norm_text(expected), _norm_text(observed)
        exp_tokens, obs_tokens = set(exp.split("_")), set(obs.split("_"))
        passed = bool(exp) and (exp == obs or exp_tokens <= obs_tokens)
        checks.append(_check(
            "outcome_matches", passed,
            f"expected outcome {expected!r}, observed {observed!r}",
            critical=True, weight=2.0))
    else:
        checks.append(_check(
            "outcome_matches", None,
            "unverified: outcome_expected/outcome_observed not supplied",
            critical=True, weight=2.0))

    checks.append(_bool_check(
        evidence, "story_outcome", "payoff_visible",
        ("payoff_visible", "outcome_visible", "ending_clear",
         "payoff_clear"),
        detail_pass="payoff/ending is visible on screen",
        detail_fail="payoff/ending is not visible on screen"))

    progression = _lookup(evidence, "story_outcome",
                          "progression_visible", "catch_up_visible",
                          "state_progression", "before_after_clear",
                          "progression_clear")
    if progression is not _MISSING and _as_bool(progression) is not None:
        checks.append(_check(
            "progression_visible", _as_bool(progression),
            f"progression_visible={progression!r}"))
    else:
        # Caption cues carrying a story state over time are evidence the
        # story visibly progresses (e.g. behind -> level -> ahead).
        cues = _caption_cues(evidence)
        states = [_norm_text(cue["state"]) for cue in cues
                  if isinstance(cue, dict) and cue.get("state")]
        distinct = list(dict.fromkeys(states))
        if len(distinct) >= 2:
            checks.append(_check(
                "progression_visible", True,
                "caption cue states progress: " + " -> ".join(distinct)))
        elif states:
            checks.append(_check(
                "progression_visible", False,
                f"only one story state seen in cues: {distinct[0]!r}"))
        else:
            checks.append(_check(
                "progression_visible", None,
                "unverified: no progression evidence or state cues"))
    return checks


def _anatomy_checks(evidence):
    checks = []
    gap = _lookup(evidence, "anatomy_profile",
                  "neck_gap_ratio", "neck_gap", "head_gap_ratio")
    attached = _lookup(evidence, "anatomy_profile",
                       "head_attached", "neck_connected", "head_connected")
    if _is_number(gap):
        passed = float(gap) <= 0.18
        checks.append(_check(
            "neck_gap_ratio", passed,
            f"neck_gap_ratio={float(gap):.3f} (limit 0.18)"))
    elif attached is not _MISSING and _as_bool(attached) is not None:
        checks.append(_check(
            "neck_gap_ratio", _as_bool(attached),
            f"head_attached={attached!r}"))
    else:
        checks.append(_check("neck_gap_ratio", None,
                             "unverified: no neck_gap_ratio evidence"))

    # Critical: both hands/shoulders drawn on the same side of the torso.
    same_side = _lookup(evidence, "anatomy_profile",
                        "hands_same_side", "shoulders_same_side",
                        "hands_on_same_side")
    if same_side is not _MISSING and _as_bool(same_side) is not None:
        checks.append(_check(
            "shoulder_sides_opposite", not _as_bool(same_side),
            "hands/shoulders on the same side of the torso"
            if _as_bool(same_side) else
            "hands/shoulders on opposite sides",
            critical=True, weight=2.0))
    else:
        checks.append(_bool_check(
            evidence, "anatomy_profile", "shoulder_sides_opposite",
            ("shoulder_sides_opposite", "hands_opposite_sides",
             "hands_on_opposite_sides", "shoulder_hands_opposite",
             "hands_opposite"),
            critical=True,
            detail_pass="hands/shoulders on opposite sides",
            detail_fail="hands/shoulders on the same side of the torso"))
        checks[-1]["weight"] = 2.0

    hands = _lookup(evidence, "anatomy_profile",
                    "hands_visible", "hands_seen", "hand_visibility")
    if hands is _MISSING:
        checks.append(_check("hands_visible", None,
                             "unverified: no hands_visible evidence"))
    elif isinstance(hands, int) and not isinstance(hands, bool):
        checks.append(_check(
            "hands_visible", hands >= 2,
            f"{hands} hand(s) visible (need both)"))
    else:
        parsed = _as_bool(hands)
        checks.append(_check(
            "hands_visible", parsed,
            f"hands_visible={hands!r}" if parsed is not None
            else f"unverified: unrecognised evidence {hands!r}"))

    # Critical hard gate: near arm/leg front layer every frame.
    checks.append(_bool_check(
        evidence, "anatomy_profile", "near_limb_visibility",
        ("near_limb_visibility", "near_arm_visible",
         "near_hand_visible", "near_limbs_visible"),
        critical=True,
        detail_pass="near shoulder/elbow/hand/knee/ankle visible "
                    "in front of torso every frame",
        detail_fail="near arm/hand or leg occluded behind torso"))
    checks[-1]["weight"] = 2.0
    checks.append(_bool_check(
        evidence, "anatomy_profile", "joints_within_limits",
        ("joints_within_limits", "joint_limits_ok", "joints_ok",
         "limb_folding_ok"),
        detail_pass="joints fold within anatomical limits",
        detail_fail="a joint folds beyond anatomical limits"))
    checks.append(_bool_check(
        evidence, "anatomy_profile", "proportions_ok",
        ("proportions_ok", "limb_proportions_ok", "proportions",
         "accessory_shape_ok", "clothing_ok"),
        detail_pass="limb/accessory proportions look right",
        detail_fail="limb/accessory proportions look wrong"))
    # Raj C11 rejection: technically shaded but weird characters /
    # accessories / overlaps must fail, however good other scores are.
    for name, keys, ok, bad in (
            ("character_not_weird",
             ("character_not_weird", "character_ok", "not_weird",
              "character_audit_ok"),
             "character reads as a clean stick figure",
             "character reads weird/segmented/mannequin-like"),
            ("accessory_proportion_ok",
             ("accessory_proportion_ok", "accessory_ok",
              "accessories_proportionate"),
             "accessory is proportionate and anchored to the body",
             "accessory is oversized, floating or misplaced"),
            ("overlap_depth_ok",
             ("overlap_depth_ok", "depth_order_ok", "occlusion_ok"),
             "near/far body and prop overlap depth is correct",
             "body/prop overlap depth is wrong")):
        checks.append(_bool_check(
            evidence, "anatomy_profile", name, keys, critical=True,
            detail_pass=ok, detail_fail=bad))
        checks[-1]["weight"] = 2.0
    return checks


def _gait_checks(evidence):
    checks = [
        _bool_check(evidence, "gait_pose", "knee_forward",
                    ("knee_forward", "knees_forward", "knee_bend_forward"),
                    detail_pass="knees bend forward",
                    detail_fail="knee bends backward / leg reads seated"),
        _bool_check(evidence, "gait_pose", "arm_opposite_phase",
                    ("arm_opposite_phase", "arms_opposite_phase",
                     "arm_swing_opposite", "arm_leg_opposite_phase"),
                    detail_pass="arms swing opposite to the legs",
                    detail_fail="arms swing in phase with the legs"),
        _bool_check(evidence, "gait_pose", "feet_contact",
                    ("feet_contact", "foot_contact", "feet_grounded",
                     "ground_contact_ok"),
                    detail_pass="feet make believable ground contact",
                    detail_fail="feet float or sink through the ground"),
    ]
    skating = _lookup(evidence, "gait_pose",
                      "skating", "foot_skating", "skating_ratio",
                      "foot_slide_ratio")
    if skating is _MISSING:
        no_skating = _lookup(evidence, "gait_pose",
                             "no_skating", "skating_absent")
        if no_skating is not _MISSING and _as_bool(no_skating) is not None:
            checks.append(_check("no_skating", _as_bool(no_skating),
                                 f"no_skating={no_skating!r}"))
        else:
            checks.append(_check("no_skating", None,
                                 "unverified: no skating evidence"))
    elif _is_number(skating) and isinstance(skating, float) \
            and 0.0 <= skating <= 1.0:
        checks.append(_check(
            "no_skating", skating <= 0.10,
            f"skating_ratio={skating:.3f} (limit 0.10)"))
    else:
        parsed = _as_bool(skating)
        checks.append(_check(
            "no_skating", None if parsed is None else not parsed,
            f"skating={skating!r}"))
    for name, keys, ok, bad in (
            ("hands_not_crossing",
             ("hands_not_crossing", "hands_opposite_directions",
              "hand_crossing_absent"),
             "hands swing opposite, never crossing the torso",
             "hands cross directions / cross the torso centreline"),
            ("no_moonwalk",
             ("no_moonwalk", "stance_foot_planted",
              "foot_ground_speed_ok"),
             "stance foot plants, body travel matches stride",
             "legs moonwalk: stance foot slides against travel"),
            ("hips_proportionate",
             ("hips_proportionate", "pelvis_proportion_ok",
              "hip_leg_attachment_ok"),
             "hips proportionate, legs attach below pelvis",
             "hips oversized or legs attach above pelvis line")):
        checks.append(_bool_check(
            evidence, "gait_pose", name, keys, critical=True,
            detail_pass=ok, detail_fail=bad))
        checks[-1]["weight"] = 2.0
    checks.append(_bool_check(
        evidence, "gait_pose", "pose_matches_action",
        ("pose_matches_action", "pose_ok", "sitting_pose_ok",
         "running_pose_ok", "action_pose_ok"),
        detail_pass="pose matches the narrated action",
        detail_fail="pose does not match the narrated action"))
    return checks


def _continuity_checks(evidence):
    checks = []
    moved = _lookup(evidence, "continuity_anchored",
                    "anchored_objects_moved", "anchored_moved",
                    "moved_anchored_objects")
    if moved is _MISSING:
        stable = _lookup(evidence, "continuity_anchored",
                         "anchored_objects_stable", "anchored_stable",
                         "anchored_objects_unmoved")
        if stable is not _MISSING and _as_bool(stable) is not None:
            checks.append(_check(
                "anchored_objects_unmoved", _as_bool(stable),
                f"anchored_objects_stable={stable!r}",
                critical=True, weight=2.0))
        else:
            checks.append(_check(
                "anchored_objects_unmoved", None,
                "unverified: no anchored-object evidence",
                critical=True, weight=2.0))
    elif isinstance(moved, (list, tuple, set)):
        checks.append(_check(
            "anchored_objects_unmoved", len(moved) == 0,
            "anchored object(s) moved: "
            + ", ".join(str(v) for v in list(moved)[:4])
            if moved else "no anchored object moved",
            critical=True, weight=2.0))
    elif _is_number(moved):
        checks.append(_check(
            "anchored_objects_unmoved", float(moved) == 0,
            f"{moved} anchored object(s) moved",
            critical=True, weight=2.0))
    else:
        parsed = _as_bool(moved)
        checks.append(_check(
            "anchored_objects_unmoved",
            None if parsed is None else not parsed,
            f"anchored_objects_moved={moved!r}",
            critical=True, weight=2.0))

    delta = _lookup(evidence, "continuity_anchored",
                    "ground_colour_delta", "ground_color_delta",
                    "ground_colour_change", "ground_color_change")
    if _is_number(delta):
        value = float(delta)
        limit = 0.08 if value <= 1.0 else 20.0  # ratio or 0-255 delta
        checks.append(_check(
            "ground_colour_stable", value <= limit,
            f"ground_colour_delta={value:g} (limit {limit:g})"))
    else:
        checks.append(_bool_check(
            evidence, "continuity_anchored", "ground_colour_stable",
            ("ground_colour_stable", "ground_color_stable",
             "ground_stable"),
            detail_pass="ground colour stays constant",
            detail_fail="ground colour shifts between scenes"))

    head_first = _lookup(evidence, "continuity_anchored",
                         "head_before_body", "head_enters_first")
    if head_first is not _MISSING and _as_bool(head_first) is not None:
        checks.append(_check(
            "entrance_whole_opaque", not _as_bool(head_first),
            "head enters before the body" if _as_bool(head_first)
            else "characters enter whole"))
    else:
        checks.append(_bool_check(
            evidence, "continuity_anchored", "entrance_whole_opaque",
            ("entrance_opaque", "entrance_whole",
             "characters_enter_whole", "enter_whole"),
            detail_pass="characters enter whole and opaque",
            detail_fail="character fades/slides in piecemeal"))

    checks.append(_bool_check(
        evidence, "continuity_anchored", "background_stable",
        ("background_stable", "scenery_stable", "world_anchored",
         "background_anchored"),
        detail_pass="background/scenery stays anchored",
        detail_fail="background/scenery drifts or jumps"))
    return checks


def _props_checks(evidence):
    checks = [
        _bool_check(
            evidence, "props_layering", "no_sudden_appear_disappear",
            ("sudden_appear_disappear", "sudden_events",
             "sudden_appearances", "objects_pop_in_out"),
            invert=True,
            detail_pass="no prop suddenly appears or disappears",
            detail_fail="a prop suddenly appears or disappears"),
        _bool_check(
            evidence, "props_layering", "no_overlap_clipping",
            ("overlap_clipping", "clipping_events", "prop_clipping",
             "overlap_errors"),
            invert=True,
            detail_pass="props layer without clipping through bodies",
            detail_fail="a prop clips through a body or another prop"),
    ]
    # A clipping *ratio* (small float) means "fraction of frames with
    # clipping", not a boolean; reinterpret that one shape.
    clipping = _lookup(evidence, "props_layering", "overlap_clipping")
    if isinstance(clipping, float) and 0.0 < clipping <= 1.0:
        checks[1] = _check(
            "no_overlap_clipping", clipping <= 0.05,
            f"overlap_clipping ratio={clipping:.3f} (limit 0.05)")

    expected = _lookup(evidence, "props_layering",
                       "prop_count_expected", "expected_prop_count")
    observed = _lookup(evidence, "props_layering",
                       "prop_count_observed", "observed_prop_count",
                       "prop_count")
    if _is_number(expected) and _is_number(observed):
        checks.append(_check(
            "prop_count_ok", float(expected) == float(observed),
            f"prop count expected {expected:g}, observed {observed:g}"))
    else:
        checks.append(_bool_check(
            evidence, "props_layering", "prop_count_ok",
            ("prop_count_ok", "prop_count_correct", "single_instance_props"),
            detail_pass="prop count is correct, no duplicates",
            detail_fail="prop count is wrong or a prop is duplicated"))
    checks.append(_bool_check(
        evidence, "props_layering", "prop_scale_ok",
        ("prop_scale_ok", "props_proportionate", "prop_proportions_ok"),
        detail_pass="props are proportionate to the characters",
        detail_fail="a prop is out of proportion"))
    return checks


def _camera_checks(evidence):
    checks = []
    jitter = _lookup(evidence, "camera",
                     "camera_jitter", "jitter_ratio", "camera_shake")
    if _is_number(jitter) and isinstance(jitter, float) and jitter <= 1.0:
        checks.append(_check(
            "movement_smooth", jitter <= 0.10,
            f"camera_jitter={jitter:.3f} (limit 0.10)"))
    else:
        checks.append(_bool_check(
            evidence, "camera", "movement_smooth",
            ("movement_smooth", "camera_smooth", "smooth_movement",
             "camera_movement_smooth"),
            detail_pass="camera movement is smooth",
            detail_fail="camera movement jerks or jumps"))

    fraction = _lookup(evidence, "camera",
                       "subject_fraction", "subject_height_fraction",
                       "subject_frame_fraction")
    if _is_number(fraction):
        value = float(fraction)
        if value > 1.0:
            value /= 100.0  # percentage
        checks.append(_check(
            "subject_fraction", 0.25 <= value <= 0.85,
            f"subject_fraction={value:.2f} (want 0.25-0.85 of frame)"))
    else:
        checks.append(_check("subject_fraction", None,
                             "unverified: no subject_fraction evidence"))

    checks.append(_bool_check(
        evidence, "camera", "framing_ok",
        ("framing_ok", "subject_in_frame", "horizon_stable",
         "composition_ok"),
        detail_pass="subject framed with headroom, horizon stable",
        detail_fail="subject cropped or horizon tilts/drifts"))
    return checks


def _caption_cues(evidence) -> list:
    cues = _lookup(evidence, "captions_hud",
                   "caption_cues", "cues", "caption_track")
    return list(cues) if isinstance(cues, (list, tuple)) else []


def _cue_time(cue, *keys):
    for key in keys:
        value = cue.get(key)
        if _is_number(value):
            return float(value)
    return None


def _caption_checks(evidence):
    checks = []
    cues = _caption_cues(evidence)

    whole = _lookup(evidence, "captions_hud",
                    "whole_cues", "cues_whole", "whole_phrase_cues")
    if whole is not _MISSING and _as_bool(whole) is not None:
        checks.append(_check(
            "whole_cues", _as_bool(whole),
            "captions show whole phrases" if _as_bool(whole)
            else "captions drip word-by-word / are truncated"))
    elif cues:
        good = 0
        for cue in cues:
            if not isinstance(cue, dict):
                continue
            text = str(cue.get("text") or cue.get("caption") or "").strip()
            start = _cue_time(cue, "start", "start_s", "t_start", "at")
            end = _cue_time(cue, "end", "end_s", "t_end")
            truncated = bool(cue.get("truncated"))
            duration = (end - start) if (start is not None
                                         and end is not None) else None
            words = len(text.split())
            if (text and not truncated and duration is not None
                    and duration > 0
                    and (words >= 2 or duration >= 1.0)):
                good += 1
        passed = good == len(cues)
        checks.append(_check(
            "whole_cues", passed,
            f"{good}/{len(cues)} caption cue(s) are whole phrases "
            "with valid times"))
    else:
        checks.append(_check(
            "whole_cues", None,
            "unverified: no whole_cues flag or caption_cues supplied"))

    # Alignment (critical): explicit flag, a measured offset, per-cue
    # expected times, or cue state vs expected state times.
    aligned = _lookup(evidence, "captions_hud",
                      "aligned", "captions_aligned", "caption_aligned",
                      "alignment_ok")
    offset = _lookup(evidence, "captions_hud",
                     "caption_alignment_offset_s", "alignment_offset_s",
                     "caption_offset_s", "alignment_error_s")
    if aligned is not _MISSING and _as_bool(aligned) is not None:
        passed = _as_bool(aligned)
        checks.append(_check(
            "captions_aligned", passed,
            "captions align with narration/story state" if passed
            else "captions are misaligned with narration/story state",
            critical=True, weight=2.0))
    elif _is_number(offset):
        value = abs(float(offset))
        checks.append(_check(
            "captions_aligned", value <= 0.35,
            f"caption alignment offset={value:.2f}s (limit 0.35s)",
            critical=True, weight=2.0))
    else:
        state_times = _lookup(evidence, "captions_hud",
                              "state_times", "expected_state_times",
                              "story_state_times")
        errors = []
        for cue in cues:
            if not isinstance(cue, dict):
                continue
            start = _cue_time(cue, "start", "start_s", "t_start", "at")
            expected = _cue_time(cue, "expected_start", "expected_at",
                                 "state_start")
            if expected is None and isinstance(state_times, dict) \
                    and cue.get("state") is not None:
                for key in (cue["state"], _norm_text(cue["state"])):
                    if _is_number(state_times.get(key)):
                        expected = float(state_times[key])
                        break
            if start is not None and expected is not None:
                errors.append(abs(start - expected))
            elif isinstance(cue.get("aligned"), bool):
                errors.append(0.0 if cue["aligned"] else 999.0)
        if errors:
            worst = max(errors)
            checks.append(_check(
                "captions_aligned", worst <= 0.35,
                f"worst caption/state offset={worst:.2f}s over "
                f"{len(errors)} cue(s) (limit 0.35s)",
                critical=True, weight=2.0))
        else:
            checks.append(_check(
                "captions_aligned", None,
                "unverified: no alignment flag, offset, or timed "
                "state cues supplied",
                critical=True, weight=2.0))

    checks.append(_bool_check(
        evidence, "captions_hud", "hud_gap_matches",
        ("hud_gap_matches", "hud_gap_ok", "caption_hud_gap_ok",
         "hud_matches_state"),
        detail_pass="HUD/caption gap matches the story state",
        detail_fail="HUD/caption gap contradicts the story state"))
    checks.append(_bool_check(
        evidence, "captions_hud", "captions_readable",
        ("captions_readable", "caption_readable", "captions_not_clipped",
         "hud_not_overlapping", "text_readable"),
        detail_pass="captions/HUD readable and not clipped",
        detail_fail="captions/HUD clipped, overlapping or unreadable"))
    return checks


def _audio_checks(evidence):
    checks = [
        _bool_check(evidence, "audio_music", "narration_present",
                    ("narration_present", "voice_present",
                     "narration_audible"),
                    detail_pass="narration is present",
                    detail_fail="narration is missing"),
    ]
    lufs = _lookup(evidence, "audio_music",
                   "lufs", "integrated_lufs", "loudness_lufs")
    if _is_number(lufs):
        value = float(lufs)
        checks.append(_check(
            "loudness_lufs", -20.0 <= value <= -12.0,
            f"integrated loudness {value:.1f} LUFS (want -20..-12)"))
    else:
        checks.append(_check("loudness_lufs", None,
                             "unverified: no LUFS measurement"))

    peak = _lookup(evidence, "audio_music",
                   "true_peak", "true_peak_dbtp", "peak_dbtp")
    if _is_number(peak):
        value = float(peak)
        checks.append(_check(
            "true_peak", value <= -1.0,
            f"true peak {value:.1f} dBTP (limit -1.0)"))
    else:
        checks.append(_check("true_peak", None,
                             "unverified: no true-peak measurement"))

    match = _lookup(evidence, "audio_music",
                    "music_activeness_match", "music_matches_activeness",
                    "music_energy_match", "music_theme_match")
    if _is_number(match) and isinstance(match, float) and match <= 1.0:
        # A float here is a match score (1 = perfect) when the key says
        # "match"; treat >= 0.75 as matching, like other fractions.
        checks.append(_check(
            "music_activeness_match", match >= 0.75,
            f"music_activeness_match={match:.2f} (want >= 0.75)"))
    elif match is not _MISSING and _as_bool(match) is not None:
        checks.append(_check(
            "music_activeness_match", _as_bool(match),
            "music energy matches scene activeness/theme"
            if _as_bool(match) else
            "music energy contradicts scene activeness/theme"))
    else:
        checks.append(_check(
            "music_activeness_match", None,
            "unverified: no music activeness/theme evidence"))

    bed = _lookup(evidence, "audio_music",
                  "narration_to_music_db", "voice_above_music_db",
                  "music_below_voice_db")
    if _is_number(bed):
        value = float(bed)
        checks.append(_check(
            "narration_clear_over_music", value >= 8.0,
            f"narration {value:.1f} dB above music bed (want >= 8)"))
    else:
        checks.append(_bool_check(
            evidence, "audio_music", "narration_clear_over_music",
            ("narration_clear", "music_below_voice", "voice_clear"),
            detail_pass="narration sits clearly above the music bed",
            detail_fail="music bed competes with the narration"))
    return checks


def _poster_size_ok(value):
    """(passed, detail) for poster size evidence, or (None, detail)."""
    width = height = None
    if isinstance(value, dict):
        width = value.get("width") or value.get("w")
        height = value.get("height") or value.get("h")
    elif isinstance(value, (list, tuple)) and len(value) >= 2:
        width, height = value[0], value[1]
    elif isinstance(value, str):
        found = re.findall(r"\d+", value)
        if len(found) >= 2:
            width, height = int(found[0]), int(found[1])
    elif _is_number(value):
        # A bare number is read as file size in bytes.
        return (float(value) >= 20_000,
                f"poster file size {value:g} bytes (want >= 20000)")
    elif isinstance(value, bool):
        return value, f"poster size_ok={value!r}"
    if _is_number(width) and _is_number(height) and float(height) > 0:
        w, h = float(width), float(height)
        aspect = w / h
        passed = w >= 720 and h >= 720 and 0.4 <= aspect <= 2.5
        return passed, (f"poster size {w:g}x{h:g} "
                        "(want >=720px sides, sane aspect)")
    return None, "unverified: poster size not supplied/recognised"


def _poster_checks(evidence):
    checks = []
    exists = _lookup(evidence, "poster",
                     "exists", "poster_exists", "present")
    path = _lookup(evidence, "poster", "path", "poster_path", "file")
    if exists is not _MISSING and _as_bool(exists) is not None:
        checks.append(_check(
            "poster_exists", _as_bool(exists),
            "poster/thumbnail exists" if _as_bool(exists)
            else "poster/thumbnail is missing"))
    elif isinstance(path, str) and path.strip():
        checks.append(_check("poster_exists", True,
                             f"poster at {path}"))
    else:
        checks.append(_check("poster_exists", None,
                             "unverified: no poster existence evidence"))

    size = _lookup(evidence, "poster",
                   "size", "dimensions", "resolution", "size_ok")
    if size is _MISSING:
        width = _lookup(evidence, "poster", "width")
        height = _lookup(evidence, "poster", "height")
        size = {"width": width, "height": height} \
            if width is not _MISSING and height is not _MISSING else _MISSING
    if size is _MISSING:
        checks.append(_check("poster_size", None,
                             "unverified: no poster size evidence"))
    else:
        passed, detail = _poster_size_ok(size)
        checks.append(_check("poster_size", passed, detail))

    checks.append(_bool_check(
        evidence, "poster", "payoff_visible",
        ("hero_ahead", "payoff_visible", "outcome_visible",
         "hero_winning_visible"),
        detail_pass="poster shows the payoff (hero ahead / outcome)",
        detail_fail="poster does not show the payoff"))
    checks.append(_bool_check(
        evidence, "poster", "poster_text_readable",
        ("text_readable", "poster_text_ok", "title_readable",
         "text_ok"),
        detail_pass="poster text is readable and unclipped",
        detail_fail="poster text is clipped or unreadable"))
    return checks


_CATEGORY_SCORERS = {
    "story_outcome": _story_checks,
    "anatomy_profile": _anatomy_checks,
    "gait_pose": _gait_checks,
    "continuity_anchored": _continuity_checks,
    "props_layering": _props_checks,
    "camera": _camera_checks,
    "captions_hud": _caption_checks,
    "audio_music": _audio_checks,
    "poster": _poster_checks,
}


def _score_checks(checks) -> float:
    total = sum(check["weight"] for check in checks) or 1.0
    earned = sum(
        check["weight"] * (1.0 if check["pass"] is True
                           else UNVERIFIED_CREDIT
                           if check["pass"] is None else 0.0)
        for check in checks)
    score = 10.0 * earned / total
    # A critical failure (wrong outcome, hands on one side, anchored
    # object moved, captions misaligned) rejects its whole category:
    # cap it below the category floor however good the rest looks.
    if any(check["critical"] and check["pass"] is False
           for check in checks):
        score = min(score, CATEGORY_FLOOR - 0.1)
    return round(score, 2)


def score_stick_video(evidence) -> dict:
    """Score one stick video from measured evidence.

    ``evidence`` is a dict (flat and/or nested; see module docstring).
    Returns ``{categories: {name: {score, weight, checks:[{name, pass,
    detail, critical, weight}]}}, overall, verdict, reasons,
    critical_failures, unverified_categories}`` where ``pass`` is
    True/False, or None for unverified (missing evidence, capped).
    """
    if not isinstance(evidence, dict):
        evidence = {}
    categories = {}
    reasons = []
    critical_failures = []
    unverified_categories = []
    overall = 0.0
    for name in CATEGORIES:
        checks = _CATEGORY_SCORERS[name](evidence)
        score = _score_checks(checks)
        categories[name] = {"score": score,
                            "weight": CATEGORY_WEIGHTS[name],
                            "checks": checks}
        overall += score * CATEGORY_WEIGHTS[name]
        if all(check["pass"] is None for check in checks):
            unverified_categories.append(name)
        for check in checks:
            if check["critical"] and check["pass"] is False:
                critical_failures.append(f"{name}.{check['name']}")
                reasons.append(
                    f"critical check failed: {name}.{check['name']} "
                    f"({check['detail']})")
        if score < CATEGORY_FLOOR:
            unverified = sum(1 for c in checks if c["pass"] is None)
            suffix = (f"; {unverified} check(s) unverified"
                      if unverified else "")
            reasons.append(
                f"category {name} scored {score:.2f} "
                f"(< {CATEGORY_FLOOR:.1f} floor){suffix}")
    overall = round(overall, 2)
    if overall < OVERALL_FLOOR:
        reasons.append(
            f"overall score {overall:.2f} (< {OVERALL_FLOOR:.1f} floor)")
    verdict = "reject" if reasons else "pass"
    if verdict == "pass":
        reasons = [f"overall {overall:.2f}, every category "
                   f">= {CATEGORY_FLOOR:.1f}, no critical failure"]
    return {
        "categories": categories,
        "overall": overall,
        "verdict": verdict,
        "reasons": reasons,
        "critical_failures": critical_failures,
        "unverified_categories": unverified_categories,
        "thresholds": {"overall_floor": OVERALL_FLOOR,
                       "category_floor": CATEGORY_FLOOR,
                       "unverified_credit": UNVERIFIED_CREDIT},
    }


# --------------------------------------------------------------------------
# History, baselines, trend
# --------------------------------------------------------------------------

def _record_scores(record) -> dict:
    """Normalise a score result / history record / baseline to
    ``{overall: float|None, categories: {name: float}}``."""
    if not isinstance(record, dict):
        return {"overall": None, "categories": {}}
    # A wrapped record: {"name": ..., "score": {...result...}}.
    inner = record.get("score") if isinstance(record.get("score"), dict) \
        else record.get("result") if isinstance(record.get("result"), dict) \
        else None
    source = inner if inner is not None else record
    categories = {}
    raw_categories = source.get("categories")
    if isinstance(raw_categories, dict):
        for name, value in raw_categories.items():
            if _is_number(value):
                categories[name] = float(value)
            elif isinstance(value, dict) and _is_number(value.get("score")):
                categories[name] = float(value["score"])
    raw_scores = source.get("scores")
    if isinstance(raw_scores, dict):
        for name, value in raw_scores.items():
            if _is_number(value) and name not in categories:
                categories[name] = float(value)
    overall = source.get("overall")
    if not _is_number(overall) and categories:
        weighted = sum(categories.get(name, 0.0) * weight
                       for name, weight in CATEGORY_WEIGHTS.items()
                       if name in categories)
        weight_sum = sum(weight for name, weight in CATEGORY_WEIGHTS.items()
                         if name in categories)
        overall = weighted / weight_sum if weight_sum else None
    return {"overall": float(overall) if _is_number(overall) else None,
            "categories": categories}


def baseline_record(name, scores=None, **kwargs) -> dict:
    """Build a named baseline record from a score result or raw scores.

    Accepts ``baseline_record("reference", score_result)``,
    ``baseline_record("reference", overall=8.7, categories={...})`` or
    per-category keywords: ``baseline_record("ref", story_outcome=9, ...)``
    (overall is then the weighted mean of the given categories).
    """
    record = {"name": str(name), "is_baseline": True,
              "recorded_at": time.time()}
    source = scores if isinstance(scores, dict) else {}
    merged = dict(source)
    category_kwargs = {key: kwargs.pop(key) for key in list(kwargs)
                       if key in CATEGORY_WEIGHTS}
    merged.update(kwargs)
    if category_kwargs:
        categories = dict(merged.get("categories") or {})
        categories.update(category_kwargs)
        merged["categories"] = categories
    normalised = _record_scores(merged)
    record["overall"] = (round(normalised["overall"], 2)
                         if normalised["overall"] is not None else None)
    record["categories"] = {key: round(value, 2) for key, value
                            in normalised["categories"].items()}
    verdict = merged.get("verdict")
    if verdict:
        record["verdict"] = str(verdict)
    return record


def append_score_history(path, record) -> dict:
    """Append one score record as a JSON line; returns the stored record.

    ``record`` may be a :func:`score_stick_video` result or any dict
    carrying ``overall``/``categories`` (e.g. from
    :func:`baseline_record`).  A ``recorded_at`` epoch stamp is added
    when absent.  Parent directories are created.
    """
    stored = dict(record) if isinstance(record, dict) else {"record": record}
    stored.setdefault("recorded_at", time.time())
    target = Path(path)
    if target.parent and str(target.parent) not in ("", "."):
        target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(stored, ensure_ascii=False) + "\n")
    return stored


def load_score_history(path) -> list:
    """Load history records (JSON-lines, or a JSON array).  Missing
    file -> ``[]``; malformed lines are skipped, never fatal."""
    target = Path(path)
    if not target.exists():
        return []
    text = target.read_text(encoding="utf-8").strip()
    if not text:
        return []
    if text.startswith("["):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return []
        return [item for item in parsed if isinstance(item, dict)] \
            if isinstance(parsed, list) else []
    records = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            records.append(parsed)
    return records


# Short alias matching the append/load pairing.
load_history = load_score_history


def compare_to_baseline(current, baseline) -> dict:
    """Delta of ``current`` against ``baseline`` with regression flag.

    Regression: overall drop > 0.3, or any shared category drop > 1.0.
    ``current``/``baseline`` may be score results or history/baseline
    records.
    """
    cur = _record_scores(current)
    base = _record_scores(baseline)
    overall_delta = None
    if cur["overall"] is not None and base["overall"] is not None:
        overall_delta = round(cur["overall"] - base["overall"], 2)
    category_deltas = {}
    regressed = []
    reasons = []
    for name in CATEGORIES:
        if name in cur["categories"] and name in base["categories"]:
            delta = round(cur["categories"][name]
                          - base["categories"][name], 2)
            category_deltas[name] = delta
            if delta < -REGRESSION_CATEGORY_DROP:
                regressed.append(name)
                reasons.append(
                    f"category {name} dropped {abs(delta):.2f} "
                    f"(> {REGRESSION_CATEGORY_DROP:.1f}) vs baseline")
    if overall_delta is not None \
            and overall_delta < -REGRESSION_OVERALL_DROP:
        reasons.append(
            f"overall dropped {abs(overall_delta):.2f} "
            f"(> {REGRESSION_OVERALL_DROP:.1f}) vs baseline")
    return {
        "overall_delta": overall_delta,
        "category_deltas": category_deltas,
        "regression": bool(reasons),
        "regressed_categories": regressed,
        "reasons": reasons,
        "current_overall": cur["overall"],
        "baseline_overall": base["overall"],
    }


def _record_label(record, index) -> str:
    if isinstance(record, dict):
        for key in ("name", "label", "id", "title"):
            if record.get(key):
                return str(record[key])
        stamp = record.get("recorded_at")
        if _is_number(stamp):
            return time.strftime("%Y-%m-%d %H:%M",
                                 time.localtime(float(stamp)))
    return f"#{index + 1}"


def trend_report(records) -> str:
    """Markdown trend table over history records, oldest first.

    Shows overall, verdict, change vs the previous record, a
    regression marker (same thresholds as :func:`compare_to_baseline`,
    applied record-to-record), and every category score.
    """
    records = [r for r in (records or []) if isinstance(r, dict)]
    if not records:
        return "# Stick quality trend\n\nNo records.\n"
    header = (["Record", "Overall", "Verdict", "Δ prev", "Regression"]
              + list(CATEGORIES))
    lines = ["# Stick quality trend", "",
             "| " + " | ".join(header) + " |",
             "|" + "---|" * len(header)]
    previous = None
    for index, record in enumerate(records):
        scores = _record_scores(record)
        overall = scores["overall"]
        verdict = str(record.get("verdict") or "-")
        if previous is not None and overall is not None \
                and previous["overall"] is not None:
            delta_text = f"{overall - previous['overall']:+.2f}"
            comparison = compare_to_baseline(record, previous["_raw"])
            regression_text = "YES" if comparison["regression"] else "no"
        else:
            delta_text = "-"
            regression_text = "-"
        cells = [_record_label(record, index),
                 f"{overall:.2f}" if overall is not None else "-",
                 verdict, delta_text, regression_text]
        for name in CATEGORIES:
            value = scores["categories"].get(name)
            cells.append(f"{value:.2f}" if value is not None else "-")
        lines.append("| " + " | ".join(cells) + " |")
        previous = dict(scores, _raw=record)
    first = _record_scores(records[0])["overall"]
    last = _record_scores(records[-1])["overall"]
    if first is not None and last is not None and len(records) > 1:
        lines += ["", f"Overall {first:.2f} -> {last:.2f} "
                      f"({last - first:+.2f}) over {len(records)} record(s)."]
    return "\n".join(lines) + "\n"
