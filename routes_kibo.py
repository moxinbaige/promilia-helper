from dataclasses import replace
from functools import partial

from engine import Case, State, Task
from kibo_maps import DEFAULT_ARCHIVE, KiboBundle, REGIONS
from routes_login import EXPLORATION_ANCHORS


TASK_ID = "kibo-search"
TEMPLATES = {}
START = "确认大世界的小地图可见"


def survey(engine, view, *, regions=tuple(REGIONS), archive=DEFAULT_ARCHIVE):
    from kibo_route import run_route

    engine.last_step = "读取搜寻奇波航线与地图"
    with KiboBundle(archive) as bundle:
        return run_route(engine, bundle, regions)


def with_settings(task, regions, archive):
    state = task.states[task.start]
    runner = partial(survey, regions=regions, archive=archive)
    cases = tuple(replace(case, runner=runner) for case in state.cases)
    return replace(task, states={task.start: replace(state, cases=cases)})


TASKS = (Task(TASK_ID, "自动跑图记录特殊奇波", START, {
    START: State(tuple(Case(anchors, runner=survey) for anchors in EXPLORATION_ANCHORS), timeout=25),
}, timeout=25, hint="进入大世界并骑上飞行坐骑，让小地图保持北朝上且完整可见。启用「操作时置前」，选择要搜寻的地图。"),)
