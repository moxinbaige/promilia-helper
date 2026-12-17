from dataclasses import replace
from functools import lru_cache
from time import monotonic

import cv2

from commission_board import ASSEMBLY_BOARD, REGIONAL_BOARD, card_case
from duel_lineup import (EDITOR, ENTRY_CONTROL, SAVE_CONTROLS, SLOTS, TEMPLATES as LINEUP_TEMPLATES,
                         candidates, empty_slots, focused_empty_slot, lineup_members_unchanged)
from duel_tracking import tracked_opponent
from engine import CameraMove, Case, Click, ClickMatch, Key, Pause, RouteError, State, Task, Template
from routes_1126 import COMMISSION_LIST_BACK
from routes_home import PET_FEED_BACK_CONTROLS, PET_FEED_MENUS, pet_roster_visible
from routes_level import wait_view
from routes_login import EXPLORATION_ANCHORS


def asset(name, rect, threshold=0.85, margin=14, *, shape_only=False):
    return Template(f"assets/duel/{name}.png", rect, threshold, margin, shape_only=shape_only)


TEMPLATES = {
    **LINEUP_TEMPLATES,
    "duel_center_title": asset("center_title", (91, 28, 251, 58), 0.90),
    "duel_region_tab": asset("region_tab", (1208, 208, 1309, 240), 0.88),
    "duel_region_card": asset("region_card", (1605, 781, 1768, 832), 0.83, (55, 37)),
    "duel_map_title": asset("map_title", (82, 30, 191, 62), 0.86, shape_only=True),
    "duel_map_team": asset("map_team", (1798, 894, 1862, 952), 0.81, (14, 25), shape_only=True),
    "duel_valley_choice": asset("valley_choice", (1750, 146, 1853, 171), 0.88, (25, 24)),
    "duel_opponent_row": asset("opponent_row", (276, 155, 319, 179), 0.86, (14, 10)),
    "duel_opponent_detail": asset("opponent_detail", (1565, 72, 1614, 102), 0.88, (19, 34)),
    "duel_warp": asset("warp", (1649, 1003, 1706, 1031), 0.72, shape_only=True),
    "duel_warp_prompt": asset("warp_prompt", (854, 520, 1052, 554), 0.91),
    "duel_warp_region_prompt": asset("warp_region_prompt", (750, 520, 1158, 555), 0.9, 16),
    "duel_warp_confirm": asset("warp_confirm_text", (1237, 640, 1282, 662), 0.73, shape_only=True),
    "duel_world_pet": Template("assets/login/world_pet.png", (1770, 25, 1795, 58), 0.82),
    "duel_pet_recall": asset("pet_recall", (1745, 815, 1786, 842), 0.80, (7, 9), shape_only=True),
    "duel_pet_summon": asset("pet_summon", (1745, 815, 1786, 842), 0.80, (7, 9), shape_only=True),
    "duel_pet_key_z": asset("pet_key_z", (1836, 817, 1862, 841), 0.80, (7, 9), shape_only=True),
    "duel_waypoint": asset("waypoint", (947, 316, 978, 352), 0.77, (170, 166)),
    "duel_waypoint_40": asset("waypoint_40", (900, 266, 932, 299), 0.79, (200, 190)),
    "duel_waypoint_32": asset("waypoint_32", (924, 361, 956, 395), 0.79, (180, 150)),
    "duel_waypoint_23": asset("waypoint_23", (944, 365, 976, 399), 0.79, (170, 150)),
    "duel_waypoint_17": asset("waypoint_17", (963, 389, 994, 421), 0.79, (185, 225)),
    "duel_waypoint_46_offset": asset("waypoint_46_offset", (1093, 288, 1126, 321), 0.79, (275, 172)),
    "duel_waypoint_41": asset("waypoint_41", (1002, 289, 1033, 320), 0.79, (198, 290)),
    "duel_waypoint_day_24": asset("waypoint_day_24", (992, 337, 1023, 371), 0.80, (187, 124)),
    "duel_waypoint_day_28": asset("waypoint_day_28", (1024, 375, 1055, 409), 0.80, (190, 124)),
    "duel_waypoint_night_low": asset("waypoint_night_low", (1024, 562, 1057, 596), 0.80, (255, 115)),
    "duel_waypoint_night_bypass": asset("waypoint_night_bypass", (819, 428, 851, 462), 0.80, (230, 225)),
    "duel_waypoint_night_path": asset("waypoint_night_path", (919, 410, 951, 444), 0.79, (200, 225)),
    "duel_waypoint_night_near": asset("waypoint_night_near", (946, 429, 978, 460), 0.79, (200, 225)),
    "duel_waypoint_village_24": asset("waypoint_village_24", (976, 345, 1001, 373), 0.80, (200, 145)),
    "duel_waypoint_village_14": asset("waypoint_village_14", (980, 385, 1009, 415), 0.80, (205, 145)),
    "duel_waypoint_fence": asset("waypoint_fence", (1016, 310, 1043, 349), 0.83, (320, 190)),
    "duel_waypoint_fence_partial": asset("waypoint_fence_partial", (1024, 318, 1052, 351), 0.83, (300, 175)),
    "duel_waypoint_post_close": asset("waypoint_post_close", (1045, 380, 1075, 409), 0.83, (335, 195)),
    "duel_waypoint_behind": asset("waypoint_behind", (1240, 829, 1274, 869), 0.81, (460, 146)),
    "duel_waypoint_side": asset("waypoint_side", (1473, 341, 1506, 377), 0.83, (425, 220)),
    "duel_waypoint_rail": asset("waypoint_rail", (1024, 542, 1054, 580), 0.77, (275, 138)),
    "duel_waypoint_rail_flash": asset("waypoint_rail_flash", (1024, 542, 1054, 580), 0.77, (275, 138)),
    "duel_npc_marker_small": asset("npc_marker_small", (949, 252, 992, 295), 0.77, (148, 115)),
    "duel_npc_marker_large": asset("npc_marker_large", (925, 237, 998, 323), 0.78, (153, 116)),
    "duel_npc_marker_night_far": asset("npc_marker_night_far", (968, 275, 1011, 317), 0.80, (185, 215)),
    "duel_npc_marker_night_mid": asset("npc_marker_night_mid", (994, 264, 1047, 321), 0.80, (185, 215)),
    "duel_npc_marker_night_near": asset("npc_marker_night_near", (973, 265, 1031, 325), 0.81, (185, 215)),
    "duel_npc_marker_handoff": asset("npc_marker_handoff", (992, 435, 1037, 483), 0.81, (155, 120)),
    "duel_npc_marker_approach": asset("npc_marker_approach", (1009, 252, 1062, 306), 0.81, (175, 185)),
    "duel_npc_marker_final": asset("npc_marker_final", (934, 272, 1019, 347), 0.82, (185, 200)),
    "duel_npc_marker_lantern": asset("npc_marker_lantern", (986, 267, 1041, 324), 0.82, (170, 160)),
    "duel_npc_marker_cleared_small": asset("npc_marker_cleared_small", (982, 260, 1014, 292), 0.82, (230, 150)),
    "duel_npc_marker_cleared_approach": asset("npc_marker_cleared_approach", (973, 271, 999, 307), 0.83, (220, 140)),
    "duel_npc_marker_cleared_mid": asset("npc_marker_cleared_mid", (1049, 250, 1102, 303), 0.83, (280, 155)),
    "duel_npc_marker_cleared_near": asset("npc_marker_cleared_near", (887, 250, 954, 310), 0.85, (200, 150)),
    "duel_npc_marker_cleared_large": asset("npc_marker_cleared_large", (950, 248, 1029, 329), 0.85, (220, 165)),
    "duel_cleared_emblem": asset("npc_cleared_emblem", (1224, 248, 1268, 287), 0.86, (300, 190)),
    "duel_carved_post": asset("carved_post", (897, 269, 962, 357), 0.83, (130, 120)),
    "duel_carved_post_day": asset("carved_post_day", (966, 184, 1017, 242), 0.83, (155, 130)),
    "duel_carved_post_close": asset("carved_post_close", (883, 45, 982, 195), 0.83, (170, 105)),
    "duel_fence_right_near": asset("fence_right_near", (1082, 657, 1155, 799), 0.83, (134, 132)),
    "duel_fence_right_angle": asset("fence_right_angle", (1148, 665, 1231, 796), 0.80, (162, 130)),
    "duel_fence_road_post": asset("fence_road_post", (1105, 622, 1140, 662), 0.77, (95, 85)),
    "duel_fence_road_rail": asset("fence_road_rail", (1194, 814, 1266, 907), 0.80, (105, 116)),
    "duel_neighbor_shop": asset("neighbor_shop", (1200, 555, 1283, 578), 0.90, (16, 18)),
    "duel_opponent_prompt": asset("opponent_prompt", (1200, 554, 1324, 578), 0.89, (37, 55)),
    "duel_verified_start": asset("verified_start", (912, 1006, 1008, 1035), 0.88),
    "duel_start_hover": asset("start_hover", (910, 1009, 1017, 1041), 0.87),
    "duel_verified_first": asset("verified_first", (880, 998, 1049, 1034), 0.88, (16, 15)),
    "duel_verified_exit": asset("verified_exit", (758, 757, 850, 791), 0.88, (16, 15)),
    "duel_verified_exit_hover": asset("verified_exit_hover", (761, 757, 849, 790), 0.88, (16, 15)),
    "duel_result_retry": asset("result_retry", (1209, 759, 1282, 785), 0.89, (16, 12)),
}

map_row = ("duel_map_title", "duel_opponent_row")
target_selected = ("duel_map_title", "duel_opponent_detail", "duel_warp")
region_button = ("duel_map_title", "duel_map_team")
region_choice = ("duel_map_title", "duel_valley_choice")
warp_dialogs = tuple(
    (prompt, "duel_warp_confirm")
    for prompt in ("duel_warp_prompt", "duel_warp_region_prompt")
)
waypoint_markers = tuple(name for name in TEMPLATES if name.startswith("duel_waypoint"))
near_markers = tuple(name for name in TEMPLATES if name.startswith("duel_npc_marker_"))
world_markers = waypoint_markers + near_markers
heading_tolerance = 62
camera_scan = (175, 220, 205, -200, -220, -205, -220, -200, 220, 225)
walking_anchors = (*EXPLORATION_ANCHORS, ("duel_world_pet",))
interact = ("duel_opponent_prompt",)
exited_to_world = (*EXPLORATION_ANCHORS, ("duel_world_pet", *interact))


def in_exploration(vision):
    return any(vision.matches_all(anchors) for anchors in walking_anchors)


@lru_cache(maxsize=1)
def cleared_emblem_sizes():
    emblem = TEMPLATES["duel_cleared_emblem"].image
    return tuple(cv2.resize(emblem, None, fx=size / 2, fy=size / 2, interpolation=cv2.INTER_AREA)
                 for size in (.46, .52, .60, .68, .76, .86, 1., 1.12, 1.25, 1.38, 1.52))


def cleared_opponent(vision):
    # The cards and green check remain the same while the circle and its size change.
    left, top = 560, 160
    area = cv2.resize(vision.frame[top:500, left:1520], None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
    minimum = TEMPLATES["duel_cleared_emblem"].threshold
    best = None
    for emblem in cleared_emblem_sizes():
        scores = cv2.matchTemplate(area, emblem, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score >= minimum:
            height, width = emblem.shape[:2]
            best = (left + 2 * x + width, top + 2 * y + height)
            minimum = score
    return best


def opponent_position(vision):
    tracked = tracked_opponent(vision)
    if tracked:
        return tracked[0], True
    near = max((name for name in near_markers if vision.has(name)),
               key=lambda name: vision.measure(name).score, default=None)
    if near:
        return vision.measure(near).center, False
    waypoint = max((name for name in waypoint_markers if vision.has(name)),
                   key=lambda name: vision.measure(name).score, default=None)
    if waypoint:
        return vision.measure(waypoint).center, True
    cleared = cleared_opponent(vision)
    return (cleared, False) if cleared is not None else None


def blocking_post(vision, waypoint):
    x, y = waypoint
    for control, minimum_marker_y in (("duel_carved_post", 520), ("duel_carved_post_day", 335)):
        if y < minimum_marker_y or not vision.has(control):
            continue
        post_x, _ = vision.measure(control).center
        offset = x - post_x
        if 875 <= post_x <= 1050 and abs(offset) <= 170:
            return "a" if offset < -28 else "d"
    return None


def steer_to_marker(x, is_waypoint):
    error = x - 960
    if abs(error) <= heading_tolerance:
        return Key("w", 0.65 if is_waypoint else 0.43)
    duration = min(0.36, 0.16 + (abs(error) - heading_tolerance) / 450)
    return Key("a" if error < 0 else "d", duration)


def road_fence_in_the_way(vision):
    return any(vision.has(control) for control in ("duel_fence_road_post", "duel_fence_road_rail"))


def nearby_obstacle(vision, target_x):
    if road_fence_in_the_way(vision):
        return "路边木栏", "a"
    if target_x is None:
        return None
    for control in ("duel_fence_right_near", "duel_fence_right_angle"):
        if vision.has(control) and 1030 <= vision.measure(control).center[0] <= 1255:
            return "右侧木栏", "a"
    if vision.has("duel_carved_post_close"):
        post_x, _ = vision.measure("duel_carved_post_close").center
        if 860 <= post_x <= 1035:
            return "近处木桩", "a" if target_x < post_x else "d"
    return None


def move_and_observe(engine, action, vision):
    engine.execute(action, vision)
    engine.wait(0.23)
    return engine.snapshot()


def bypass_obstacle(engine, vision, obstacle, side, attempt, camera):
    road_rail = obstacle == "路边木栏"
    if road_rail:
        # Clear the near end of the rail before aiming back across it at the portrait.
        actions = [Key("s", 0.48 + attempt * 0.18), Key("a", 1.0 + attempt * 0.30),
                   Key("w", 0.70), Key("w", 0.72)]
    else:
        actions = [Key("s", 0.36 + attempt * 0.15), Key(side, 0.64 + attempt * 0.21)]
        if camera:
            actions.append(CameraMove((-1 if side == "a" else 1) * (76 + attempt * 24)))
        actions.extend((Key("w", 0.52), Key("w", 0.62)))
    for action in actions:
        engine.protect(vision)
        if not in_exploration(vision) or vision.matches_all(interact):
            break
        if road_rail and action.name == "w" and road_fence_in_the_way(vision):
            break
        vision = move_and_observe(engine, action, vision)
    return vision


def camera_aim(point, tracked=False):
    x, y = point
    if tracked:
        # A large mouse movement can send a valid portrait clear off the opposite side.
        error = x - 960
        if y >= 770:
            return CameraMove(64 if error >= 0 else -64)
        return CameraMove(max(-64, min(64, round(error * .16))))
    if y >= 770:
        # The tracker pins behind-camera targets near the bottom edge.
        return CameraMove(220 if x >= 960 else -220)
    error = x - 960
    return CameraMove(max(-210, min(210, round(error * 0.44))))


def recall_pet_before_walking(engine, vision):
    def pet_shortcut_visible(view):
        return (in_exploration(view) and view.has("duel_pet_key_z")
                and (view.has("duel_pet_recall") or view.has("duel_pet_summon")))

    if not pet_shortcut_visible(vision):
        vision = wait_view(engine, pet_shortcut_visible, 2.5)
        if vision is None:
            return engine.snapshot()
    for attempt in range(2):
        if vision.matches_all(interact) or vision.has("duel_pet_summon"):
            return vision
        engine.protect(vision)
        engine.log("寻路前按 Z 唤回跟随奇波" if attempt == 0 else "再次核对画面后重试唤回奇波")
        engine.execute(Key("z"), vision)
        engine.wait(.45)
        recalled = wait_view(engine, lambda view: pet_shortcut_visible(view) and view.has("duel_pet_summon"), 2.5)
        if recalled is not None:
            engine.wait(.30)
            return engine.snapshot()
        vision = engine.snapshot()
        if not pet_shortcut_visible(vision):
            break
    return vision


def walk_to_opponent(engine, vision):
    if in_exploration(vision) and not vision.matches_all(interact):
        vision = recall_pet_before_walking(engine, vision)
    deadline = monotonic() + 65
    prior = None
    stalled = 0
    sidesteps = 0
    post_bypass_steps = 0
    clear_post_steps = 0
    shop_bypassed = False
    clear_shop_step = False
    missing_since = None
    aligned_forward = False
    occluded_steps = 0
    continuing_on_heading = False
    camera = callable(getattr(engine.device, "camera_move", None))
    bypasses = {}
    camera_aims = 0
    off_axis_turns = 0
    camera_sweep = None
    forward_distance = None
    distance_stalls = 0
    engine.log("沿燎焰的追踪标记靠近对决入口")
    while monotonic() < deadline:
        engine.protect(vision)
        exploration = in_exploration(vision)
        if vision.matches_all(interact) and exploration:
            return engine.run(replace(TASKS[0], start="与燎焰交互", timeout=310))
        tracked = tracked_opponent(vision) if exploration else None
        distance = tracked[1] if tracked else None
        target = opponent_position(vision) if exploration else None
        point = target[0] if target is not None else prior
        # The path to 燎焰 passes the shopkeeper and the brazier on their left.
        can_bypass_shop = (exploration and not shop_bypassed and point is not None
                           and abs(point[0] - 960) <= 130 and vision.has("duel_neighbor_shop"))
        if exploration and (clear_shop_step or can_bypass_shop):
            if clear_shop_step:
                action = Key("w", 0.55)
            else:
                engine.log("已到城镇商店旁，绕过商店后重新对准燎焰")
                action = Key("a", 0.32)
                shop_bypassed = True
            clear_shop_step = not clear_shop_step
            aligned_forward = False
            stalled = 0
            vision = move_and_observe(engine, action, vision)
            continue
        if not exploration:
            clear_shop_step = False
        if target:
            (x, y), is_waypoint = target
            stalled = stalled + 1 if prior and abs(x - prior[0]) + abs(y - prior[1]) <= 4 else 0
            prior = x, y
        if distance is not None and forward_distance is not None:
            distance_stalls = distance_stalls + 1 if distance >= forward_distance else 0
            forward_distance = None
        detour = nearby_obstacle(vision, point[0] if point is not None else None) if exploration else None
        post_side = blocking_post(vision, target[0]) if target and target[1] else None
        if not detour and post_side and post_bypass_steps >= 3:
            detour = "木桩", post_side
        if not detour and target and not camera_aims:
            if distance_stalls >= 3 or (camera and distance is None and stalled >= 3):
                detour = "前进受阻", "d" if bypasses.get("前进受阻") else "a"
        if detour:
            obstacle, side = detour
            attempt = bypasses.get(obstacle, 0)
            if attempt >= 2:
                raise RouteError("尝试绕行后仍无法靠近燎焰，已停止移动")
            if attempt and obstacle == "近处木桩":
                side = "a" if side == "d" else "d"
            engine.log(f"{obstacle}，后退后从{'左侧' if side == 'a' else '右侧'}绕行")
            vision = bypass_obstacle(engine, vision, obstacle, side, attempt, camera)
            bypasses[obstacle] = attempt + 1
            clear_post_steps = 0
            stalled = 0
            aligned_forward = False
            forward_distance = None
            distance_stalls = 0
            camera_aims = 3 if camera else 0
            direction = 1 if side == "a" else -1
            camera_sweep = iter((direction * 110, direction * -215, direction * 105, *camera_scan))
            continue
        if target is None:
            if missing_since is None:
                missing_since = monotonic()
            missing_seconds = monotonic() - missing_since
            if missing_seconds >= (18 if camera else 12):
                raise RouteError("复查周围后仍未确认燎焰位置，已停止移动")
            # Stop the heading fallback if the world disappears or a post is still in the way.
            if not exploration or (aligned_forward and blocking_post(vision, prior)):
                aligned_forward = False
            occlusion_limit = 2 if forward_distance is not None else (6 if camera else 12)
            if aligned_forward and occluded_steps < occlusion_limit:
                if not continuing_on_heading:
                    engine.log("追踪标记暂时消失，沿最后确认的正前方短走并复查")
                    continuing_on_heading = True
                engine.execute(Key("w", 0.40), vision)
                occluded_steps += 1
            elif exploration and camera:
                if camera_sweep is None:
                    camera_sweep = iter(camera_scan)
                    engine.log("暂未看到燎焰，停下并转动视角搜索交互提示")
                turn = next(camera_sweep, None)
                if turn is not None:
                    vision = move_and_observe(engine, CameraMove(turn), vision)
                    continue
            engine.wait(0.24)
            vision = engine.snapshot()
            continue
        missing_since = None
        occluded_steps = 0
        continuing_on_heading = False
        error = x - 960
        aim_tolerance = heading_tolerance if distance is not None or not is_waypoint else 190
        if camera and (y >= 770 or abs(error) > aim_tolerance) and off_axis_turns < 6:
            if not off_axis_turns:
                engine.log("追踪标记偏离正前方，先转向燎焰")
            off_axis_turns += 1
            aligned_forward = False
            stalled = 0
            vision = move_and_observe(engine, camera_aim((x, y), tracked=distance is not None), vision)
            continue
        if y >= 770:
            raise RouteError("燎焰在当前视角后方，无法确认转向，已停止移动")
        if abs(error) <= heading_tolerance:
            off_axis_turns = 0
        if camera_aims and abs(error) > heading_tolerance:
            limit = 34 * camera_aims
            action = CameraMove(max(-limit, min(limit, round(error * 0.44))))
            camera_aims -= 1
            aligned_forward = False
            stalled = 0
            vision = move_and_observe(engine, action, vision)
            continue
        camera_aims = 0
        camera_sweep = None
        if post_side:
            if post_bypass_steps == 0:
                engine.log("已识别挡路木桩，从追踪标记所在一侧绕行")
            action = Key(post_side, 0.55)
            post_bypass_steps += 1
            clear_post_steps = 3
            stalled = 0
        elif clear_post_steps and stalled < 3:
            # Continue past the base before steering back toward its far side.
            action = Key("w", 0.65)
            clear_post_steps -= 1
        elif distance is None and stalled >= 3:
            if sidesteps >= 2:
                break
            clear_post_steps = 0
            action = Key("a" if sidesteps == 0 else "d", 0.3)
            stalled = 0
            sidesteps += 1
        else:
            action = steer_to_marker(x, is_waypoint)
        if action.name == "w" and distance is not None:
            forward_distance = distance
            if distance <= 10:
                action = Key("w", .28)
        aligned_forward = action.name == "w" and abs(error) <= heading_tolerance
        vision = move_and_observe(engine, action, vision)
    raise RouteError("未走到燎焰的对决提示。请靠近燎焰，看到「奇波对决·燎焰」后再运行")


def lineup_visible(vision):
    return empty_slots(vision) is not None


def select_empty_slot(engine, view, slot, missing):
    for _ in range(2):
        engine.execute(Click(*SLOTS[slot]), view)
        engine.wait(.35)
        focused = wait_view(engine, lambda candidate: (
            empty_slots(candidate) == missing and focused_empty_slot(candidate, missing) == slot
        ), 1.4)
        if focused is not None:
            return focused
        view = wait_view(engine, lambda candidate: empty_slots(candidate) == missing,
                         2, "选中空位前的奇波对决阵容")
    raise RouteError(f"未确认第 {slot + 1} 个空位已选中，未保存修改")


def fill_trial_lineup(engine, view):
    missing = empty_slots(view)
    if missing:
        engine.log(f"对决阵容缺 {len(missing)} 只，正在补空位")
    attempted = set()
    while missing:
        occupied = tuple(index for index in range(len(SLOTS)) if index not in missing)
        slot = focused_empty_slot(view, missing)
        if slot is None:
            slot = missing[0]
        focused = select_empty_slot(engine, view, slot, missing)
        if not lineup_members_unchanged(view, focused, occupied):
            raise RouteError("未能确认原有奇波阵容完整，未保存修改")
        view = focused
        point = next(((x, y) for x, y in candidates(view)
                      if all(abs(x - prior_x) + abs(y - prior_y) > 12 for prior_x, prior_y in attempted)), None)
        if point is None or len(attempted) >= 20:
            raise RouteError("当前页没有更多可上阵且不重复的奇波，未保存修改")
        attempted.add(point)
        engine.execute(Click(*point), view)
        observed = wait_view(engine, lambda candidate: empty_slots(candidate) not in (None, missing), 2.3)
        if observed is None:
            observed = wait_view(engine, lineup_visible, 3, "奇波对决阵容")
        remaining = empty_slots(observed)
        expected = tuple(index for index in missing if index != slot)
        if remaining not in (missing, expected) or not lineup_members_unchanged(view, observed, occupied):
            raise RouteError("未能确认原有奇波阵容完整，未保存修改")
        if remaining == expected:
            engine.log(f"已确认补齐第 {slot + 1} 个空位")
            attempted.clear()
        view, missing = observed, remaining
    full_lineup = view
    view = wait_view(engine, lambda candidate: empty_slots(candidate) == () and
                     any(candidate.has(control) for control in SAVE_CONTROLS), 4, "可保存的完整奇波阵容")
    if not lineup_members_unchanged(full_lineup, view, range(len(SLOTS))):
        raise RouteError("未能确认原有奇波阵容完整，未保存修改")
    save_control = next(control for control in SAVE_CONTROLS if view.has(control))
    engine.log("已核对对决阵容为 8 只，正在保存")
    engine.execute(ClickMatch(save_control), view)
    engine.wait(1.2)
    return engine.run(replace(TASKS[0], start="确认已保存对决阵容", timeout=320))


start_controls = ("duel_verified_start", "duel_start", "duel_start_hover")
start_duel = tuple(Case(("duel_menu", control), (ClickMatch(control), Pause(1.1)), to="等待首发选择")
                   for control in start_controls)
edit_lineup = ("duel_menu", "duel_missing_team", ENTRY_CONTROL)
open_editor = (ClickMatch(ENTRY_CONTROL), Pause(1.0))
check_lineup = Case(EDITOR, predicate=lineup_visible, runner=fill_trial_lineup)
before_match = (*start_duel, check_lineup, Case(edit_lineup, open_editor, to="确认阵容编辑已打开"))
fight_results = tuple(
    Case((result, "duel_result_retry", exit_button), (ClickMatch(exit_button),), to=destination)
    for result, destination in (("duel_defeat", "确认已退出落败对局"), ("duel_victory", "确认已退出获胜对局"))
    for exit_button in ("duel_verified_exit", "duel_verified_exit_hover", "duel_exit")
)
first_controls = ("duel_verified_first", "duel_first")
choose_first = tuple(Case((control,), (Click(405, 879),), to="确认首发奇波") for control in first_controls)
walk = tuple(
    Case((*anchors, marker), runner=walk_to_opponent)
    for anchors in walking_anchors for marker in world_markers
) + (Case(("duel_world_pet",), predicate=lambda vision: cleared_opponent(vision) is not None,
          runner=walk_to_opponent),
     Case(("duel_world_pet",), predicate=lambda vision: tracked_opponent(vision) is not None,
          runner=walk_to_opponent),
     *(Case(anchors, predicate=road_fence_in_the_way, runner=walk_to_opponent)
       for anchors in EXPLORATION_ANCHORS))
scan_after_warp = tuple(Case(anchors, runner=walk_to_opponent) for anchors in EXPLORATION_ANCHORS)
open_pause = tuple(
    Case(anchors, (Key("esc"),), to="进入委托首页")
    for anchors in (*EXPLORATION_ANCHORS, ("comm_world_esc", "duel_world_pet"))
)
click_commission = (ClickMatch("comm_pause"), Pause(0.95))
pause_commission = Case(("comm_pause",), click_commission, to="进入星协集会")
commission_list_back = tuple(
    Case((*page, control), (ClickMatch(control), Pause(0.95)), to="核对已返回委托首页")
    for page in (("comm_list",), ("weekly_title", "weekly_list_allowance")) for control in COMMISSION_LIST_BACK
)
settle_center = (Case(ASSEMBLY_BOARD, (Pause(0.55),), to="核对对决中心入口"),)
open_center = card_case(ASSEMBLY_BOARD, "奇波对决中心", "进入地区挑战", (0, 0))
open_assembly = (*settle_center, Case(REGIONAL_BOARD, (Pause(0.7),), to="核对星协集会入口"))
click_assembly = (ClickMatch("duel_assembly_tab"), Pause(1.05))
first_confirm = tuple(
    Case((control,), (ClickMatch(control), Pause(1.1)), to="核对首发确认") for control in first_controls
)
open_region = Case(("duel_center_title", "duel_region_tab", "duel_region_card"),
                   (ClickMatch("duel_region_card", dy=-32),), to="选中燎焰")
click_warp = (ClickMatch("duel_warp"), Pause(1.0))
warp_target = Case(target_selected, click_warp, to="确认传送至燎焰附近")
click_opponent = Case(map_row, (ClickMatch("duel_opponent_row", dx=-47, dy=-16), Pause(0.65)),
                      to="点击燎焰传送")
choose_valley = Case(region_choice, (ClickMatch("duel_valley_choice"), Pause(0.7)), to="核对新芽山谷地图")
# The map's current region tile is directly below the team button and uses the current region's artwork.
open_region_picker = Case(region_button, (ClickMatch("duel_map_team", dy=88), Pause(0.65)),
                          to="核对对决地区列表", absent=("duel_opponent_row", "duel_valley_choice", "duel_warp"))
# Clicking the map background closes the existing opponent card and reveals the region tile.
close_other_opponent = Case(("duel_map_title", "duel_warp"), (Click(1084, 648), Pause(0.65)),
                            to="核对其他对手详情已关闭", absent=("duel_opponent_row", "duel_opponent_detail"))
select_opponent = (warp_target, click_opponent, choose_valley, open_region_picker, close_other_opponent)
click_warp_confirm = (ClickMatch("duel_warp_confirm"), Pause(1.1))
confirm_warp = tuple(Case(dialog, click_warp_confirm, to="核对传送已提交") for dialog in warp_dialogs)
retry_warp_confirm = tuple(Case(dialog, click_warp_confirm, to="等待燎焰追踪标记") for dialog in warp_dialogs)
interaction_source = tuple((*anchors, *interact) for anchors in walking_anchors)
continue_at_npc = tuple(Case(anchors, to="与燎焰交互") for anchors in interaction_source)
press_interact = (Key("f"), Pause(1.1))
close_roster = Case(("pet_house_menu", "home_close"), (ClickMatch("home_close"),), to="从奇波小屋返回探索",
                    predicate=pet_roster_visible, absent=("pet_exp_panel",))
close_feeding = tuple(
    Case((menu, control), (ClickMatch(control),), to="退回奇波小屋",
         predicate=lambda view: not pet_roster_visible(view), absent=("pet_exp_panel",))
    for menu in PET_FEED_MENUS for control in PET_FEED_BACK_CONTROLS
)
close_fruit_picker = tuple(
    Case(("pet_exp_panel", control), (ClickMatch(control),), to="退出喂食预览")
    for control in PET_FEED_BACK_CONTROLS
)


def confirmed_exit(outcome):
    return State(tuple(Case(anchors, result=f"完成：已参与一场燎焰对决，{outcome}并返回探索界面")
                       for anchors in exited_to_world), timeout=45, capture_timeout=35)


TASKS = (
    Task("pet-duel", "参与一次奇波对决（燎焰）", "检查燎焰对决入口", {
        "检查燎焰对决入口": State((
            *fight_results, *before_match, *choose_first, Case(("duel_battle",), to="等待对决结算"),
            *continue_at_npc, *walk, *confirm_warp, *select_opponent, open_region, *open_assembly,
            pause_commission,
            Case(("daily_selected", "daily_weekly"), (Key("esc"), Pause(1.0)), to="离开日常活跃"),
            *close_fruit_picker, close_roster, *close_feeding,
            *commission_list_back,
            *open_pause,
        )),
        "离开日常活跃": State((*open_assembly, pause_commission, *open_pause)),
        "退出喂食预览": State((close_roster, *close_feeding, pause_commission, *open_pause)),
        "退回奇波小屋": State((close_roster, pause_commission, *open_pause)),
        "从奇波小屋返回探索": State((pause_commission, *open_pause)),
        "进入委托首页": State((pause_commission,)),
        "进入星协集会": State((*open_assembly, Case(("comm_pause",), (Pause(0.65),), to="复查委托按钮"))),
        "复查委托按钮": State((*open_assembly, Case(("comm_pause",), click_commission, to="等待委托首页"))),
        "核对已返回委托首页": State((
            *open_assembly,
            *(replace(case, actions=(Pause(0.65),), to="复查委托列表返回按钮") for case in commission_list_back),
        )),
        "复查委托列表返回按钮": State((
            *open_assembly,
            *(replace(case, to="等待委托首页") for case in commission_list_back),
        )),
        "等待委托首页": State(open_assembly),
        "核对星协集会入口": State((
            *settle_center,
            Case(REGIONAL_BOARD, click_assembly, to="点击奇波对决中心"),
        )),
        "点击奇波对决中心": State((
            *settle_center,
            Case(REGIONAL_BOARD, (Pause(0.7),), to="复查星协集会切换"),
        )),
        "复查星协集会切换": State((
            *settle_center,
            Case(REGIONAL_BOARD, click_assembly, to="等待星协集会已选中"),
        )),
        "等待星协集会已选中": State(settle_center),
        "核对对决中心入口": State((open_region, open_center), timeout=20),
        "进入地区挑战": State((
            open_region,
            Case(ASSEMBLY_BOARD, (Pause(0.65),), to="复查对决中心入口"),
        )),
        "复查对决中心入口": State((
            open_region,
            card_case(ASSEMBLY_BOARD, "奇波对决中心", "等待地区挑战入口", (42, 26)),
        )),
        "等待地区挑战入口": State((open_region,)),
        "选中燎焰": State(select_opponent),
        "核对其他对手详情已关闭": State((
            warp_target, click_opponent, choose_valley, open_region_picker,
            replace(close_other_opponent, to="等待其他对手详情关闭"),
        )),
        "等待其他对手详情关闭": State((warp_target, click_opponent, choose_valley, open_region_picker)),
        "核对对决地区列表": State((
            warp_target, click_opponent, choose_valley, replace(open_region_picker, to="等待对决地区列表"),
        )),
        "等待对决地区列表": State((warp_target, click_opponent, choose_valley)),
        "核对新芽山谷地图": State((
            warp_target, click_opponent, replace(choose_valley, to="等待新芽山谷地图"),
        )),
        "等待新芽山谷地图": State((warp_target, click_opponent)),
        "点击燎焰传送": State((warp_target, replace(click_opponent, to="等待燎焰详情"))),
        "等待燎焰详情": State((warp_target,)),
        "确认传送至燎焰附近": State((
            *confirm_warp, Case(target_selected, (Pause(0.8),), to="复查燎焰传送按钮"),
        )),
        "复查燎焰传送按钮": State((
            *confirm_warp, Case(target_selected, click_warp, to="等待传送确认弹窗"),
        )),
        "等待传送确认弹窗": State(confirm_warp),
        "核对传送已提交": State((
            *continue_at_npc, *walk,
            *(Case(dialog, (Pause(0.8),), to="复查传送确认弹窗") for dialog in warp_dialogs),
            *scan_after_warp,
        ), timeout=48, capture_timeout=38),
        "复查传送确认弹窗": State((*continue_at_npc, *walk, *retry_warp_confirm, *scan_after_warp),
                              timeout=48, capture_timeout=38),
        "等待燎焰追踪标记": State((*continue_at_npc, *walk, *scan_after_warp), timeout=45, capture_timeout=38),
        "与燎焰交互": State(tuple(
            Case(anchors, press_interact, to="核对燎焰已交互") for anchors in interaction_source
        ), timeout=8),
        "核对燎焰已交互": State((
            *before_match,
            *(Case(anchors, (Pause(0.65),), to="复查燎焰互动提示") for anchors in interaction_source),
        ), timeout=24),
        "复查燎焰互动提示": State((
            *before_match,
            *(Case(anchors, press_interact, to="确认奇波阵容") for anchors in interaction_source),
        ), timeout=12),
        "确认奇波阵容": State(before_match, timeout=24),
        "确认阵容编辑已打开": State((check_lineup,
            Case(edit_lineup, open_editor, to="复查阵容编辑界面"),
        ), timeout=16),
        "复查阵容编辑界面": State((check_lineup,), timeout=16),
        "确认已保存对决阵容": State((*start_duel,
            *(Case((*EDITOR, control), (ClickMatch(control), Pause(1.0)), to="复查已保存的对决阵容",
                   predicate=lambda vision: empty_slots(vision) == ()) for control in SAVE_CONTROLS),
        ), timeout=20),
        "复查已保存的对决阵容": State(start_duel, timeout=18),
        "等待首发选择": State((
            *choose_first,
            *(Case(("duel_menu", control), (Pause(0.75),), to="复查开始对决按钮") for control in start_controls),
        ), timeout=38),
        "复查开始对决按钮": State((
            *choose_first,
            *(Case(("duel_menu", control), (ClickMatch(control),), to="等待首发画面") for control in start_controls),
        ), timeout=12),
        "等待首发画面": State(choose_first, timeout=38),
        "确认首发奇波": State(first_confirm, timeout=8),
        "核对首发确认": State((
            *fight_results, Case(("duel_battle",), to="等待对决结算"),
            *(Case((control,), (Pause(0.6),), to="复查首发确认按钮") for control in first_controls),
        ), timeout=235, capture_timeout=35),
        "复查首发确认按钮": State((
            *fight_results, Case(("duel_battle",), to="等待对决结算"),
            *(Case((control,), (ClickMatch(control),), to="等待对决结算") for control in first_controls),
        ), timeout=235, capture_timeout=35),
        "等待对决结算": State(fight_results, timeout=235, capture_timeout=35),
        "确认已退出落败对局": confirmed_exit("本场落败"),
        "确认已退出获胜对局": confirmed_exit("本场获胜"),
    }, timeout=390, hint="保留原有成员，使用当前页可用奇波补齐对决阵容。选中首发第一格后等待游戏结算。"),
)
