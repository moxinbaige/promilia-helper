from commission_board import ASSEMBLY_BOARD, BOARD_SCREENS, HUB_CLOSE, REGIONAL_BOARD
from duel_lineup import EDITOR
from engine import Case, ClickMatch, Key, Pause, RouteError, State, Task, Template
from routes_home import PET_FEED_BACK_CONTROLS, PET_FEED_MENUS
from routes_level import CHARACTER_DETAILS_ANCHORS, CHARACTER_RESULT_ANCHORS, CHARACTER_UPGRADE_ANCHORS


def asset(name, rect, threshold=0.87, margin=10):
    return Template(f"assets/login/{name}.png", rect, threshold, margin)


TEMPLATES = {
    "login_title": asset("title", (1664, 50, 1868, 125), 0.89, (12, 16)),
    "login_start": asset("start", (888, 884, 1033, 922), 0.91, 9),
    "login_crystal_wide": asset("crystal_wide", (840, 440, 1080, 643), 0.72, 18),
    "login_crystal_narrow": asset("crystal_narrow", (870, 500, 1029, 710), 0.83, 18),
    "login_start_forest": asset("start_forest", (892, 887, 1027, 919), 0.88, (20, 56)),
    "login_start_animated": Template("assets/login/start_animated.png", (897, 889, 1026, 915),
                                     0.64, (20, 32), shape_only=True),
    "login_start_text": Template("assets/login/start_text.png", (891, 889, 1029, 916),
                                  0.75, (7, 8), shape_only=True),
    "login_start_text_bright": Template("assets/login/start_text_bright.png", (891, 889, 1029, 916),
                                         0.76, (7, 8), shape_only=True),
    "login_title_exit_icon": Template("assets/login/title_exit_icon.png", (1829, 685, 1868, 712),
                                       0.69, (6, 8), shape_only=True),
    "login_age_badge": asset("age_badge", (54, 934, 138, 1030), 0.92, (16, 58)),
    "login_exit_title": asset("exit_title", (555, 431, 640, 470), 0.92),
    "login_exit_prompt": asset("exit_prompt", (853, 523, 1056, 554), 0.91),
    "login_exit_cancel": asset("exit_cancel", (931, 633, 991, 669), 0.88),
    "login_world_help": asset("world_help", (228, 25, 259, 60), 0.87),
    "login_world_pet": asset("world_pet", (1770, 25, 1795, 58), 0.87),
    "login_commission_title": asset("commission_title", (39, 24, 127, 62), 0.88, (10, 16)),
    "login_settings_title": asset("settings_title", (43, 30, 145, 64), 0.89, (10, 14)),
    "login_panel_close": asset("panel_close", (1846, 23, 1893, 64), 0.88, 12),
    "login_reward_title": asset("reward_title", (131, 125, 513, 260), 0.89, (16, 24)),
    "login_reward_badge": asset("reward_badge", (221, 224, 320, 247), 0.88, (23, 25)),
    "login_reward_slots": asset("reward_slots", (1029, 895, 1336, 934), 0.89, (14, 44)),
    "login_reward_close": asset("reward_close", (1848, 20, 1891, 63), 0.85, 12),
}


EXPLORATION_ANCHORS = (
    ("login_world_help", "login_world_pet"),
    ("login_world_help", "daily_hud"),
    ("comm_world_esc", "login_world_pet"),
    ("comm_world_esc", "daily_hud"),
    ("login_world_pet", "level_character_world_icon"),
    ("comm_world_esc", "level_character_world_icon"),
)

in_game = (
    *((anchors, "探索界面") for anchors in EXPLORATION_ANCHORS),
    (("comm_pause",), "暂停菜单"),
    *((anchors, "委托首页") for anchors in (REGIONAL_BOARD, ASSEMBLY_BOARD)),
    *(((*anchors, close), "委托首页") for anchors in BOARD_SCREENS for close in HUB_CLOSE),
    (("comm_list", "comm_back"), "日常委托列表"),
    (("comm_list", "comm_back_hover"), "日常委托列表"),
    (("weekly_title", "weekly_list_allowance"), "往厄残影列表"),
    (("comm_team_header", "comm_begin"), "委托备战界面"),
    (("comm_team_header", "comm_begin_dim"), "委托备战界面"),
    (("comm_instance", "comm_arena_goal"), "委托挑战中"),
    (("comm_instance", "comm_timer"), "委托挑战中"),
    (("comm_chest", "comm_chest_stamina_suffix"), "委托宝箱界面"),
    (("comm_result", "comm_return"), "委托结算界面"),
    (("daily_selected", "daily_weekly"), "日常活跃界面"),
    (("cook_menu", "home_close"), "家园烹饪锅"),
    (("stone_menu", "home_close"), "家园共鸣石台"),
    *((("pet_house_menu", control), "奇波小屋")
      for control in ("home_close", "pet_house_close_hover", "pet_house_close_glow")),
    *(((anchor, control), screen) for anchor, screen in (
        *((menu, "奇波喂食界面") for menu in PET_FEED_MENUS), ("pet_exp_panel", "奇波喂食选材界面"),
    ) for control in PET_FEED_BACK_CONTROLS),
    (("duel_menu", "duel_start"), "奇波对决准备界面"),
    (("duel_menu", "duel_start_hover"), "奇波对决准备界面"),
    (("duel_menu", "duel_missing_team"), "奇波对决准备界面"),
    (EDITOR, "奇波对决阵容编辑界面"),
    (("duel_defeat", "duel_exit"), "奇波对决结算界面"),
    (("duel_center_title", "duel_region_tab"), "奇波对决中心"),
    (("duel_map_title", "duel_opponent_row"), "奇波对决地图"),
    (("duel_map_title", "duel_warp"), "奇波对决地图"),
    (("duel_map_title", "duel_map_team"), "奇波对决地图"),
    (("duel_map_title", "duel_valley_choice"), "奇波对决地图"),
    (("duel_warp_prompt", "duel_warp_confirm"), "奇波对决传送确认"),
    (("duel_warp_region_prompt", "duel_warp_confirm"), "奇波对决传送确认"),
    (("duel_verified_first",), "奇波对决首发选择"),
    (("duel_battle",), "奇波对决进行中"),
    (("duel_defeat", "duel_result_retry"), "奇波对决结算界面"),
    *((anchors, "角色详情界面") for anchors in CHARACTER_DETAILS_ANCHORS),
    *((anchors, "角色升级界面") for anchors in CHARACTER_UPGRADE_ANCHORS),
    (CHARACTER_RESULT_ANCHORS, "角色升级结果界面"),
    (("hub_title",), "家园中枢"),
    (("hub_buildings_title", "hub_buildings_back"), "建筑管理"),
    (("hub_ranch_title", "hub_ranch_close"), "奇波牧场"),
    (("hub_dining_title", "hub_dining_close"), "奇波餐桌"),
)
already_in_game = tuple(
    Case(when, result=f"完成：已登录，保留当前{screen}")
    for when, screen in in_game
)
entered_game = tuple(
    Case(when, result=f"完成：已进入游戏，当前为{screen}")
    for when, screen in in_game
)


def title_cases(destination, actions):
    return (
        *(Case(("login_age_badge", "login_title_exit_icon", button), actions(button),
               to=destination, absent=("login_exit_prompt",))
          for button in ("login_start_text", "login_start_text_bright")),
        Case(("login_age_badge", "login_start_animated"), actions("login_start_animated"),
             to=destination, absent=("login_exit_prompt",)),
        *(Case(("login_title", button, marker), actions(button), to=destination,
               absent=("login_exit_prompt",))
          for button, marker in (
              ("login_start", "login_crystal_wide"),
              ("login_start", "login_crystal_narrow"),
              ("login_start_forest", "login_age_badge"),
        )),
    )


def click_start(button):
    return (ClickMatch(button),)


client_check = "等待游戏加载或标题页"
confirm_title = "等待标题页稳定"
press_start = "点击「开始旅程」，等待进入游戏"
start_clicked = "确认游戏开始加载"
title_visible = title_cases(confirm_title, lambda _: (Pause(0.7),))
title_recheck = "复查标题页并重试一次"
retry_clicked = "已重试「开始旅程」，等待游戏加载"
verify_entry = "确认游戏画面稳定"
loaded_game = tuple(Case(when, (Pause(2.5),), to=verify_entry) for when, _ in in_game)

cancel_exit = Case(
    ("login_title", "login_exit_title", "login_exit_prompt", "login_exit_cancel"),
    (ClickMatch("login_exit_cancel"),),
    to="等待开始旅程",
)
close_settings = Case(
    ("login_settings_title", "login_panel_close"), (ClickMatch("login_panel_close"),),
    to="等待设置面板关闭",
)


def gift_visible(vision):
    return vision.has("login_reward_close") and any(vision.has(name) for name in (
        "login_reward_badge", "login_reward_title", "login_reward_slots",
    ))


def recover_gift(engine, vision):
    if not gift_visible(vision):
        return False
    engine.log("检测到「来自星海的礼赠」，按 Esc 关闭")
    engine.execute(Key("esc"), vision)
    engine.wait(1.2)
    for attempt in range(2):
        current = engine.snapshot()
        if not gift_visible(current):
            engine.wait(.4)
            current = engine.snapshot()
            if not gift_visible(current):
                engine.log("礼赠界面已关闭，继续识别当前任务")
                return True
        if attempt == 0:
            engine.log("礼赠界面仍在，点击右上角关闭按钮")
            engine.execute(ClickMatch("login_reward_close"), current)
            engine.wait(1.4)
    raise RouteError("未能关闭「来自星海的礼赠」，已停止")


TASKS = (
    Task(
        "login", "进入游戏（已保存登录）", client_check,
        {
            client_check: State((*already_in_game, cancel_exit, *title_visible), timeout=115, capture_timeout=50),
            "等待开始旅程": State((*already_in_game, *title_visible), timeout=35, capture_timeout=30),
            confirm_title: State((*already_in_game, cancel_exit,
                *title_cases(press_start, lambda _: ()),
            ), timeout=35, capture_timeout=30),
            press_start: State((*loaded_game, cancel_exit, *title_cases(start_clicked, click_start)),
                               timeout=35, capture_timeout=30),
            start_clicked: State(
                (*loaded_game, close_settings, *title_cases(title_recheck, lambda _: (Pause(5.5),))),
                timeout=85, capture_timeout=60,
            ),
            title_recheck: State(
                (*loaded_game, close_settings, *title_cases(retry_clicked, click_start)),
                timeout=85, capture_timeout=60,
            ),
            retry_clicked: State((*loaded_game, close_settings), timeout=85, capture_timeout=60),
            "等待设置面板关闭": State(loaded_game, timeout=18),
            verify_entry: State(entered_game, timeout=30, capture_timeout=25),
        },
        timeout=250,
        hint="识别到「开始旅程」后进入游戏，自动关闭「来自星海的礼赠」。账号登录和验证由玩家处理。",
    ),
)
