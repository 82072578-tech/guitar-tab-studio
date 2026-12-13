"""GuitarTab Studio 吉他指法与六线 ASCII TAB 引擎（SPEC.md §2.2 / §2.4 / §4.4 / §7）。

本模块是**纯标准库**实现（不依赖 numpy），提供：

- ``TUNINGS``：七套冻结调弦（string 1 = 高音 e 弦，string 6 = 低音 E 弦；含木吉他常用开放调弦）；
- ``string_midi`` / ``fit_string``：弦品位与音高互算（唯一口径）；
- ``assign_positions``：单声部可演奏性动态规划（确定性）；
- ``to_tab``：六线 ASCII TAB、小节结构、量化与 BPM 排版；
- ``tab_warnings``：中文提示（空输入 / 越界音），供 transcribe 层写入 ``meta.warnings``。

约定（与 SPEC.md 一致）：

- ``midi = open_midi[tuning][string] + capo + fret``，``fret ∈ [0, 24]``，``capo ∈ [0, 12]``；
- 不可弹奏的音不进入 ``positions``（由 ``tab_warnings`` 产生中文 warning）；
- 同一输入 + 同一参数下结果逐字段一致（除浮点运算本身外无随机性）。

关于 DP 代价的说明：SPEC.md §7.2 冻结了「换品 1.0 / 换弦 0.5 / 高把位 0.01」三项；
仅用这三项无法复现 §7.4 的黄金指法（第 7 音 E4 会落到 (2,5) 而不是黄金的 (1,0)），
因此按任务要求补充两项仍有确定性的偏好项：
``OPEN_STRING_BONUS``（开弦偏好，0.6）与 ``REPEAT_POSITION_BONUS``（同音同位，1.0），
二者权重在下方常量中冻结；黄金样例与「无同音异位来回跳」均依赖它们。
"""

from __future__ import annotations

import math
from typing import Any, Final

# ---------------------------------------------------------------------------
# 冻结常量（SPEC.md §2.4 / §4.4）
# ---------------------------------------------------------------------------

TUNINGS: Final[dict[str, dict]] = {
    "standard": {
        "label": "标准调弦",
        "names": ("e", "B", "G", "D", "A", "E"),
        "midi": (64, 59, 55, 50, 45, 40),
    },
    "drop_d": {
        "label": "Drop D",
        "names": ("e", "B", "G", "D", "A", "D"),
        "midi": (64, 59, 55, 50, 45, 38),
    },
    "eb_standard": {
        "label": "降半音（Eb）",
        "names": ("Eb", "Bb", "Gb", "Db", "Ab", "Eb"),
        "midi": (63, 58, 54, 49, 44, 39),
    },
    "d_standard": {
        "label": "D 标准调弦",
        "names": ("D", "A", "F", "C", "G", "D"),
        "midi": (62, 57, 53, 48, 43, 38),
    },
    "dadgad": {
        "label": "DADGAD（木吉他）",
        "names": ("D", "A", "G", "D", "A", "D"),
        "midi": (62, 57, 55, 50, 45, 38),
    },
    "open_d": {
        "label": "Open D（木吉他）",
        "names": ("D", "A", "F#", "D", "A", "D"),
        "midi": (62, 57, 54, 50, 45, 38),
    },
    "open_g": {
        "label": "Open G（木吉他）",
        "names": ("D", "B", "G", "D", "G", "D"),
        "midi": (62, 59, 55, 50, 43, 38),
    },
}

MAX_FRET: Final[int] = 24
CAPO_MAX: Final[int] = 12
DEFAULT_QUANTIZE: Final[int] = 16
QUANTIZE_CHOICES: Final[tuple[int, ...]] = (0, 4, 8, 16, 32)
BPM_MIN: Final[float] = 30.0
BPM_MAX: Final[float] = 300.0
DEFAULT_BPM: Final[float] = 120.0

#: v1 固定 4/4；``to_tab`` 仍暴露 ``beats_per_measure`` 参数（SPEC.md §4.4）。
BEATS_PER_MEASURE: Final[int] = 4

#: 每个 TAB 格固定 3 字符（SPEC.md §7.3 第 4 条）。
CELL_WIDTH: Final[int] = 3
EMPTY_CELL: Final[str] = "---"

# DP 代价权重（SPEC.md §7.2 + 任务要求的开弦偏好 / 同音同位）。
FRET_CHANGE_COST: Final[float] = 1.0
STRING_CHANGE_COST: Final[float] = 0.5
HIGH_FRET_COST: Final[float] = 0.01
OPEN_STRING_BONUS: Final[float] = 0.6
REPEAT_POSITION_BONUS: Final[float] = 1.0

#: 同音同位偏好的迭代次数（首轮无偏好，之后最多 3 轮修正）。
DP_REFINE_PASSES: Final[int] = 4

#: 渲染防御上限：避免异常大的时间值导致内存分配失控（10 分钟音频远低于此值）。
MAX_MEASURES: Final[int] = 10_000

# 中文错误 / 提示文案（集中放置，便于测试断言与后续复用）。
ERR_EMPTY_NOTE: Final[str] = "音符缺少 midi 字段"
ERR_TUNING: Final[str] = "非法调弦：{tuning!r}（可选：standard/drop_d/eb_standard/d_standard）"
ERR_CAPO: Final[str] = "变调夹必须在 0–{capo_max} 品之间"
ERR_STRING: Final[str] = "弦号必须为 1–6 的整数"
ERR_FRET: Final[str] = "品位必须为 0–{max_fret} 的整数"
ERR_QUANTIZE: Final[str] = "量化取值必须为 0/4/8/16/32"
ERR_BPM: Final[str] = "速度必须在 {bpm_min:.0f}–{bpm_max:.0f} BPM 之间"
ERR_BEATS: Final[str] = "每小节拍数必须为 1–16 的整数"
ERR_MIDI: Final[str] = "MIDI 音高必须为 0–127 的整数"
ERR_START: Final[str] = "音符 start 必须为非负有限数值"
ERR_DURATION: Final[str] = "音符 duration 必须为非负有限数值"
ERR_CONFIDENCE: Final[str] = "音符 confidence 必须为 0–1 的数值"
ERR_POSITION_MIDI: Final[str] = "位置音高与调弦不一致：string={string}, fret={fret}, midi={midi}"
ERR_TOO_LONG: Final[str] = "时间范围过大，无法渲染 TAB"

WARNING_EMPTY: Final[str] = "未检测到音符，TAB 为空谱"
WARNING_ALL_UNPLAYABLE: Final[str] = "所有音符超出可弹音域（共 {count} 个），无法生成指法"
WARNING_SOME_UNPLAYABLE: Final[str] = "有 {count} 个音超出所选调弦的可弹音域，已从 TAB 省略"


# ---------------------------------------------------------------------------
# 参数校验（统一抛 ValueError，供 HTTP 层映射为 400）
# ---------------------------------------------------------------------------


def _is_int(value: Any) -> bool:
    """严格整数判定：排除 bool（bool 是 int 的子类）。"""

    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_tuning(tuning: Any) -> dict:
    if not isinstance(tuning, str) or tuning not in TUNINGS:
        raise ValueError(ERR_TUNING.format(tuning=tuning))
    return TUNINGS[tuning]


def _check_capo(capo: Any) -> int:
    if not _is_int(capo) or not 0 <= capo <= CAPO_MAX:
        raise ValueError(ERR_CAPO.format(capo_max=CAPO_MAX))
    return capo


def _check_max_fret(max_fret: Any) -> int:
    if not _is_int(max_fret) or not 0 <= max_fret <= MAX_FRET:
        raise ValueError(ERR_FRET.format(max_fret=MAX_FRET))
    return max_fret


def _check_string(string: Any) -> int:
    if not _is_int(string) or not 1 <= string <= 6:
        raise ValueError(ERR_STRING)
    return string


def _check_fret(fret: Any, max_fret: int = MAX_FRET) -> int:
    if not _is_int(fret) or not 0 <= fret <= max_fret:
        raise ValueError(ERR_FRET.format(max_fret=max_fret))
    return fret


def _check_midi(midi: Any) -> int:
    if not _is_int(midi) or not 0 <= midi <= 127:
        raise ValueError(ERR_MIDI)
    return midi


def _check_quantize(quantize: Any) -> int:
    if not _is_int(quantize) or quantize not in QUANTIZE_CHOICES:
        raise ValueError(ERR_QUANTIZE)
    return quantize


def _check_bpm(bpm: Any) -> float:
    if not _is_number(bpm) or not math.isfinite(float(bpm)):
        raise ValueError(ERR_BPM.format(bpm_min=BPM_MIN, bpm_max=BPM_MAX))
    value = float(bpm)
    if not BPM_MIN <= value <= BPM_MAX:
        raise ValueError(ERR_BPM.format(bpm_min=BPM_MIN, bpm_max=BPM_MAX))
    return value


def _check_beats_per_measure(beats: Any) -> int:
    if not _is_int(beats) or not 1 <= beats <= 16:
        raise ValueError(ERR_BEATS)
    return beats


def _check_time(value: Any, message: str) -> float:
    if not _is_number(value) or not math.isfinite(float(value)) or float(value) < 0.0:
        raise ValueError(message)
    return float(value)


def _note_fields(note: Any) -> tuple[int, float, float, float]:
    """读取并校验 note/position 的公共字段：``(midi, start, duration, confidence)``。"""

    if not isinstance(note, dict):
        raise ValueError("音符必须为对象（dict）")
    if "midi" not in note:
        raise ValueError(ERR_EMPTY_NOTE)
    midi = _check_midi(note["midi"])
    start = _check_time(note.get("start", 0.0), ERR_START)
    duration = _check_time(note.get("duration", 0.0), ERR_DURATION)
    confidence = note.get("confidence", 1.0)
    if not _is_number(confidence) or not math.isfinite(float(confidence)) or not 0.0 <= float(confidence) <= 1.0:
        raise ValueError(ERR_CONFIDENCE)
    return midi, start, duration, float(confidence)


# ---------------------------------------------------------------------------
# 弦 / 品位互算（SPEC.md §2.3、§4.4）
# ---------------------------------------------------------------------------


def string_midi(tuning: str, string: int, fret: int, capo: int = 0) -> int:
    """返回 ``open_midi + capo + fret``；非法参数抛 ``ValueError``。"""

    spec = _check_tuning(tuning)
    string = _check_string(string)
    _check_capo(capo)
    fret = _check_fret(fret, MAX_FRET)
    return int(spec["midi"][string - 1]) + capo + fret


def fit_string(midi: int, tuning: str = "standard", capo: int = 0, max_fret: int = MAX_FRET) -> int | None:
    """返回可弹该音的最优弦号（1–6）：优先 fret 最小，并列取弦号小；不可弹返回 ``None``。"""

    spec = _check_tuning(tuning)
    _check_capo(capo)
    max_fret = _check_max_fret(max_fret)
    midi = _check_midi(midi)

    best: tuple[int, int] | None = None
    for string in range(1, 7):
        fret = midi - int(spec["midi"][string - 1]) - capo
        if 0 <= fret <= max_fret:
            key = (fret, string)
            if best is None or key < best:
                best = key
    return None if best is None else best[1]


def _candidates(midi: int, open_midi: tuple[int, ...], capo: int, max_fret: int) -> list[tuple[int, int]]:
    """生成某音的全部 ``(string, fret)`` 候选，按 ``(fret, string)`` 升序（确定性）。"""

    candidates = [
        (string, midi - int(open_midi[string - 1]) - capo)
        for string in range(1, 7)
        if 0 <= midi - int(open_midi[string - 1]) - capo <= max_fret
    ]
    candidates.sort(key=lambda item: (item[1], item[0]))
    return candidates


# ---------------------------------------------------------------------------
# 可演奏性动态规划（SPEC.md §7.2）
# ---------------------------------------------------------------------------


def _dp_path(
    candidates: list[list[tuple[int, int]]],
    midis: list[int],
    preferred: dict[int, tuple[int, int]] | None,
) -> list[tuple[int, int]]:
    """对候选集做一次确定性 DP，返回每个音选中的 ``(string, fret)`` 路径。

    成本（SPEC.md §7.2 + 补充偏好）：

    - 首音：``0.01 * f``；
    - 转移：``1.0 * |f_i - f_{i-1}| + 0.5 * (s_i != s_{i-1}) + 0.01 * f_i``；
    - 开弦：``f == 0`` 时减 ``OPEN_STRING_BONUS``；
    - 同音同位：候选等于该音首次出现时选中的位置，减 ``REPEAT_POSITION_BONUS``；
    - 并列：按 ``(f 小, s 小)``，再取更早候选（候选已按 ``(f, s)`` 排序）。
    """

    dp: list[list[float]] = []
    prev: list[list[int]] = []

    for i, note_candidates in enumerate(candidates):
        row: list[float] = []
        row_prev: list[int] = []
        for string, fret in note_candidates:
            add = HIGH_FRET_COST * fret
            if fret == 0:
                add -= OPEN_STRING_BONUS
            if preferred is not None and preferred.get(i) == (string, fret):
                add -= REPEAT_POSITION_BONUS

            if i == 0:
                row.append(add)
                row_prev.append(-1)
                continue

            best_cost: float | None = None
            best_key: tuple[float, int, int, int] | None = None
            best_index = -1
            previous = candidates[i - 1]
            previous_dp = dp[i - 1]
            for k, (prev_string, prev_fret) in enumerate(previous):
                cost = (
                    previous_dp[k]
                    + FRET_CHANGE_COST * abs(fret - prev_fret)
                    + STRING_CHANGE_COST * (1.0 if string != prev_string else 0.0)
                )
                key = (cost, prev_fret, prev_string, k)
                if best_key is None or key < best_key:
                    best_key = key
                    best_cost = cost
                    best_index = k
            assert best_cost is not None  # 候选集非空（调用方保证）
            row.append(best_cost + add)
            row_prev.append(best_index)

        dp.append(row)
        prev.append(row_prev)

    # 末音按 (成本, fret, string) 裁决；候选顺序即「更早候选」。
    last_candidates = candidates[-1]
    last_index = min(
        range(len(last_candidates)),
        key=lambda j: (dp[-1][j], last_candidates[j][1], last_candidates[j][0], j),
    )

    path: list[tuple[int, int]] = []
    index = last_index
    for i in range(len(candidates) - 1, -1, -1):
        path.append(candidates[i][index])
        index = prev[i][index]
    path.reverse()
    return path


def _solve_path(
    candidates: list[list[tuple[int, int]]],
    midis: list[int],
) -> list[tuple[int, int]]:
    """迭代求解「同音同位」偏好，直到路径稳定（最多 ``DP_REFINE_PASSES`` 轮）。"""

    reference: list[tuple[int, int]] | None = None
    for _ in range(DP_REFINE_PASSES):
        preferred: dict[int, tuple[int, int]] = {}
        if reference is not None:
            first_position: dict[int, tuple[int, int]] = {}
            for i, position in enumerate(reference):
                midi = midis[i]
                if midi in first_position:
                    # 同一音高的重复出现优先沿用首次出现的位置，避免同音异位来回跳。
                    preferred[i] = first_position[midi]
                else:
                    first_position[midi] = position
        path = _dp_path(candidates, midis, preferred)
        if path == reference:
            return path
        reference = path
    assert reference is not None
    return reference


def assign_positions(
    notes: list[dict],
    tuning: str = "standard",
    capo: int = 0,
    max_fret: int = MAX_FRET,
) -> list[dict]:
    """为可弹音符分配 ``(string, fret)``，返回按 ``start`` 升序的位置列表。

    - 每个音生成全部 ``0 <= fret <= max_fret`` 的 6 弦候选；
    - 用确定性 DP 最小化可演奏性成本（换品 / 换弦 / 高把位 / 开弦 / 同音同位）；
    - 不可弹音符被跳过（调用方用 :func:`tab_warnings` 生成中文 warning）；
    - 输出位置字段与 SPEC.md §2.2 一致：``string/fret/midi/start/duration/confidence``。
    """

    spec = _check_tuning(tuning)
    _check_capo(capo)
    max_fret = _check_max_fret(max_fret)
    if notes is None:
        notes = []
    if not isinstance(notes, (list, tuple)):
        raise ValueError("notes 必须为列表")

    open_midi = tuple(int(value) for value in spec["midi"])
    entries: list[dict] = []
    for order, note in enumerate(notes):
        midi, start, duration, confidence = _note_fields(note)
        entries.append(
            {
                "order": order,
                "midi": midi,
                "start": start,
                "duration": duration,
                "confidence": confidence,
            }
        )

    # 按 start 升序（并列保持输入顺序），与 SPEC.md §2.2「positions 按 start 升序」一致。
    entries.sort(key=lambda entry: (entry["start"], entry["order"]))

    playable: list[dict] = []
    candidates: list[list[tuple[int, int]]] = []
    for entry in entries:
        note_candidates = _candidates(entry["midi"], open_midi, capo, max_fret)
        if not note_candidates:
            continue
        playable.append(entry)
        candidates.append(note_candidates)

    if not playable:
        return []

    path = _solve_path(candidates, [entry["midi"] for entry in playable])

    positions: list[dict] = []
    for entry, (string, fret) in zip(playable, path):
        positions.append(
            {
                "string": string,
                "fret": fret,
                "midi": entry["midi"],
                "start": entry["start"],
                "duration": entry["duration"],
                "confidence": entry["confidence"],
            }
        )
    return positions


# ---------------------------------------------------------------------------
# 中文 warning（transcribe 层写入 meta.warnings）
# ---------------------------------------------------------------------------


def tab_warnings(
    notes: list[dict],
    tuning: str = "standard",
    capo: int = 0,
    max_fret: int = MAX_FRET,
) -> list[str]:
    """返回中文 warning 列表（空输入 / 越界音）；无警告时返回 ``[]``。

    本函数不修改输入；``to_tab`` 的返回键固定（SPEC.md §4.4），因此 warning 由
    调用方（``backend.transcribe``）通过本函数取得后写入 ``meta.warnings``。
    """

    spec = _check_tuning(tuning)
    _check_capo(capo)
    max_fret = _check_max_fret(max_fret)
    if notes is None:
        notes = []
    if not isinstance(notes, (list, tuple)):
        raise ValueError("notes 必须为列表")
    if not notes:
        return [WARNING_EMPTY]

    open_midi = tuple(int(value) for value in spec["midi"])
    total = len(notes)
    unplayable = 0
    for note in notes:
        midi, _start, _duration, _confidence = _note_fields(note)
        if not _candidates(midi, open_midi, capo, max_fret):
            unplayable += 1

    if unplayable == 0:
        return []
    if unplayable == total:
        return [WARNING_ALL_UNPLAYABLE.format(count=unplayable)]
    return [WARNING_SOME_UNPLAYABLE.format(count=unplayable)]


# ---------------------------------------------------------------------------
# 六线 ASCII TAB 渲染（SPEC.md §7.3）
# ---------------------------------------------------------------------------


def _normalise_positions(positions: list[dict], tuning: str, capo: int) -> list[dict]:
    """校验并规范化调用方传入的位置列表（音高必须与调弦一致）。"""

    if positions is None:
        return []
    if not isinstance(positions, (list, tuple)):
        raise ValueError("positions 必须为列表")

    normalised: list[dict] = []
    for order, position in enumerate(positions):
        if not isinstance(position, dict):
            raise ValueError("位置必须为对象（dict）")
        if "string" not in position or "fret" not in position:
            raise ValueError("位置缺少 string/fret 字段")
        string = _check_string(position["string"])
        fret = _check_fret(position["fret"], MAX_FRET)
        midi, start, duration, confidence = _note_fields(position)
        expected = int(TUNINGS[tuning]["midi"][string - 1]) + capo + fret
        if midi != expected:
            raise ValueError(ERR_POSITION_MIDI.format(string=string, fret=fret, midi=midi))
        normalised.append(
            {
                "string": string,
                "fret": fret,
                "midi": midi,
                "start": start,
                "duration": duration,
                "confidence": confidence,
                "_order": order,
            }
        )

    normalised.sort(key=lambda item: (item["start"], item["_order"]))
    for item in normalised:
        item.pop("_order", None)
    return normalised


def _fret_cell(fret: int) -> str:
    """品位格：左对齐、右侧补 ``-``（0 → ``0--``，5 → ``5--``，12 → ``12-``）。"""

    return str(fret).ljust(CELL_WIDTH, "-")


def to_tab(
    notes: list[dict],
    positions: list[dict] | None = None,
    tuning: str = "standard",
    capo: int = 0,
    quantize: int = DEFAULT_QUANTIZE,
    bpm: float = DEFAULT_BPM,
    beats_per_measure: int = 4,
) -> dict:
    """生成六线 ASCII TAB 与小节结构（SPEC.md §4.4 / §7.3）。

    返回键固定为 ``positions / measures / ascii / bpm / quantize / tuning /
    tuning_label / capo``；``measures[i]`` 含 ``index/start/end/bpm/notes/ascii``。
    ``positions`` 缺省时内部调用 :func:`assign_positions`。
    """

    spec = _check_tuning(tuning)
    _check_capo(capo)
    quantize = _check_quantize(quantize)
    bpm_value = _check_bpm(bpm)
    beats = _check_beats_per_measure(beats_per_measure)

    if positions is None:
        position_list = assign_positions(notes, tuning, capo)
    else:
        position_list = _normalise_positions(positions, tuning, capo)

    grid_q = quantize if quantize in (4, 8, 16, 32) else 16
    slot = (60.0 / bpm_value) * 4.0 / grid_q
    slots_per_measure = int(round(grid_q * beats / 4.0))
    if slots_per_measure < 1:  # 校验已保证 beats >= 1 且 grid_q >= 4，此分支仅为防御。
        slots_per_measure = 1
    measure_duration = (60.0 / bpm_value) * beats

    # 1) 吸附到渲染列（量化只影响渲染，位置自身的 start/duration 保持原值）。
    columns: list[int] = []
    for position in position_list:
        raw_column = position["start"] / slot + 0.5
        if not math.isfinite(raw_column):
            raise ValueError(ERR_TOO_LONG)
        column = int(math.floor(raw_column))
        if column < 0:
            column = 0
        columns.append(column)

    # 2) 小节数：以真实结束时间计算（SPEC.md §7.3 第 3 条），并保证量化列不会越界。
    if position_list:
        max_end = max(position["start"] + position["duration"] for position in position_list)
        measure_count = max(1, int(math.ceil((max_end - 1e-9) / measure_duration)))
        measure_count = max(measure_count, max(columns) // slots_per_measure + 1)
    else:
        measure_count = 1
    if measure_count > MAX_MEASURES:
        raise ValueError(ERR_TOO_LONG)

    # 3) 逐小节/弦建立格串；同列同弦取 confidence 高者（并列取更早，位置已按 start 稳定排序）。
    cells: list[list[list[str]]] = [
        [[EMPTY_CELL] * slots_per_measure for _ in range(6)] for _ in range(measure_count)
    ]
    winners: dict[tuple[int, int, int], tuple[float, int, int]] = {}
    notes_by_measure: list[list[dict]] = [[] for _ in range(measure_count)]
    for order, (position, column) in enumerate(zip(position_list, columns)):
        measure_index = min(column // slots_per_measure, measure_count - 1)
        cell_index = min(column % slots_per_measure, slots_per_measure - 1)
        notes_by_measure[measure_index].append(position)

        key = (measure_index, int(position["string"]), cell_index)
        current = winners.get(key)
        confidence = float(position["confidence"])
        # 位置按 start 稳定升序，因此「并列取更早」等价于不替换。
        if current is None or confidence > current[0]:
            winners[key] = (confidence, order, int(position["fret"]))
            cells[measure_index][int(position["string"]) - 1][cell_index] = _fret_cell(int(position["fret"]))

    names = tuple(str(name) for name in spec["names"])

    def _row(cells_per_string: list[str], string: int) -> str:
        return names[string - 1] + "|" + "".join(cells_per_string) + "|"

    measure_ascii: list[list[str]] = []
    for measure_index in range(measure_count):
        rows: list[str] = []
        for string in range(1, 7):
            rows.append(_row(cells[measure_index][string - 1], string))
        measure_ascii.append(rows)

    ascii_lines: list[str] = []
    for string in range(1, 7):
        segments = ["".join(cells[measure_index][string - 1]) for measure_index in range(measure_count)]
        ascii_lines.append(names[string - 1] + "|" + "|".join(segments) + "|")

    measures: list[dict] = []
    for measure_index in range(measure_count):
        start = measure_index * measure_duration
        measures.append(
            {
                "index": measure_index + 1,
                "start": start,
                "end": (measure_index + 1) * measure_duration,
                "bpm": bpm_value,
                "notes": notes_by_measure[measure_index],
                "ascii": measure_ascii[measure_index],
            }
        )

    return {
        "positions": position_list,
        "measures": measures,
        "ascii": ascii_lines,
        "bpm": bpm_value,
        "quantize": quantize,
        "tuning": tuning,
        "tuning_label": str(spec["label"]),
        "capo": capo,
    }


__all__ = [
    "TUNINGS",
    "MAX_FRET",
    "CAPO_MAX",
    "DEFAULT_QUANTIZE",
    "QUANTIZE_CHOICES",
    "BPM_MIN",
    "BPM_MAX",
    "DEFAULT_BPM",
    "string_midi",
    "fit_string",
    "assign_positions",
    "tab_warnings",
    "to_tab",
]
