"""`backend.tab` 的单元测试。

覆盖 SPEC.md §7.4 黄金样例（逐字符断言）、四套调弦 + capo 0–7、DP 确定性、
规范音阶样例、越界音中文 warning、ASCII 六行/小节一致性、空输入与非法参数。

运行：``guitar-tab\\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab -p "test_tab.py" -v``
"""

from __future__ import annotations

import copy
import math
import unittest

from backend import tab

# ---------------------------------------------------------------------------
# 固定样例（SPEC.md §6.6 / §7.4）
# ---------------------------------------------------------------------------

GOLDEN_NOTES = [
    {"start": 0.0, "duration": 0.45, "midi": 64, "velocity": 96, "confidence": 0.96},
    {"start": 0.5, "duration": 0.4, "midi": 59, "velocity": 88, "confidence": 0.93},
    {"start": 1.0, "duration": 0.45, "midi": 55, "velocity": 92, "confidence": 0.91},
    {"start": 1.5, "duration": 0.4, "midi": 60, "velocity": 90, "confidence": 0.89},
    {"start": 2.0, "duration": 0.45, "midi": 62, "velocity": 94, "confidence": 0.92},
    {"start": 2.5, "duration": 0.4, "midi": 67, "velocity": 97, "confidence": 0.95},
    {"start": 3.0, "duration": 0.45, "midi": 64, "velocity": 95, "confidence": 0.97},
    {"start": 3.5, "duration": 0.4, "midi": 57, "velocity": 87, "confidence": 0.88},
]

GOLDEN_POSITIONS = [
    {"string": 1, "fret": 0, "midi": 64, "start": 0.0, "duration": 0.45, "confidence": 0.96},
    {"string": 2, "fret": 0, "midi": 59, "start": 0.5, "duration": 0.4, "confidence": 0.93},
    {"string": 3, "fret": 0, "midi": 55, "start": 1.0, "duration": 0.45, "confidence": 0.91},
    {"string": 2, "fret": 1, "midi": 60, "start": 1.5, "duration": 0.4, "confidence": 0.89},
    {"string": 2, "fret": 3, "midi": 62, "start": 2.0, "duration": 0.45, "confidence": 0.92},
    {"string": 1, "fret": 3, "midi": 67, "start": 2.5, "duration": 0.4, "confidence": 0.95},
    {"string": 1, "fret": 0, "midi": 64, "start": 3.0, "duration": 0.45, "confidence": 0.97},
    {"string": 3, "fret": 2, "midi": 57, "start": 3.5, "duration": 0.4, "confidence": 0.88},
]

GOLDEN_MEASURE_1_ASCII = [
    "e|0-----------------------------------------------|",
    "B|------------0-----------------------1-----------|",
    "G|------------------------0-----------------------|",
    "D|------------------------------------------------|",
    "A|------------------------------------------------|",
    "E|------------------------------------------------|",
]

GOLDEN_MEASURE_2_ASCII = [
    "e|------------3-----------0-----------------------|",
    "B|3-----------------------------------------------|",
    "G|------------------------------------2-----------|",
    "D|------------------------------------------------|",
    "A|------------------------------------------------|",
    "E|------------------------------------------------|",
]

GOLDEN_ASCII = [
    "e|0-----------------------------------------------|------------3-----------0-----------------------|",
    "B|------------0-----------------------1-----------|3-----------------------------------------------|",
    "G|------------------------0-----------------------|------------------------------------2-----------|",
    "D|------------------------------------------------|------------------------------------------------|",
    "A|------------------------------------------------|------------------------------------------------|",
    "E|------------------------------------------------|------------------------------------------------|",
]

# 规范 C 大调音阶 C4→C5（开放把位单弦走位，DP 冻结结果）。
CANONICAL_SCALE_MIDI = (60, 62, 64, 65, 67, 69, 71, 72)
CANONICAL_SCALE_POSITIONS = [
    (2, 1),
    (2, 3),
    (2, 5),
    (2, 6),
    (2, 8),
    (2, 10),
    (2, 12),
    (2, 13),
]

# 开放把位 G 大调音阶片段（G3 A3 B3 C4 D4），整体品位跨度 ≤ 4。
COMPACT_SCALE_MIDI = (55, 57, 59, 60, 62)
COMPACT_SCALE_POSITIONS = [(3, 0), (3, 2), (2, 0), (2, 1), (2, 3)]


def _note(midi: int, start: float = 0.0, duration: float = 0.25, confidence: float = 0.9) -> dict:
    return {"start": start, "duration": duration, "midi": midi, "confidence": confidence}


def _positions_of(result: list[dict]) -> list[tuple[int, int]]:
    return [(position["string"], position["fret"]) for position in result]


class TuningTest(unittest.TestCase):
    """调弦表、弦品位公式与 fit_string（SPEC.md §2.3 / §2.4 / §4.4）。"""

    def test_tunings_frozen(self) -> None:
        self.assertEqual(
            set(tab.TUNINGS),
            {"standard", "drop_d", "eb_standard", "d_standard", "dadgad", "open_d", "open_g"},
        )
        self.assertEqual(tab.TUNINGS["standard"]["label"], "标准调弦")
        self.assertEqual(tab.TUNINGS["standard"]["names"], ("e", "B", "G", "D", "A", "E"))
        self.assertEqual(tab.TUNINGS["standard"]["midi"], (64, 59, 55, 50, 45, 40))
        self.assertEqual(tab.TUNINGS["drop_d"]["label"], "Drop D")
        self.assertEqual(tab.TUNINGS["drop_d"]["names"], ("e", "B", "G", "D", "A", "D"))
        self.assertEqual(tab.TUNINGS["drop_d"]["midi"], (64, 59, 55, 50, 45, 38))
        self.assertEqual(tab.TUNINGS["eb_standard"]["label"], "降半音（Eb）")
        self.assertEqual(tab.TUNINGS["eb_standard"]["names"], ("Eb", "Bb", "Gb", "Db", "Ab", "Eb"))
        self.assertEqual(tab.TUNINGS["eb_standard"]["midi"], (63, 58, 54, 49, 44, 39))
        self.assertEqual(tab.TUNINGS["d_standard"]["label"], "D 标准调弦")
        self.assertEqual(tab.TUNINGS["d_standard"]["names"], ("D", "A", "F", "C", "G", "D"))
        self.assertEqual(tab.TUNINGS["d_standard"]["midi"], (62, 57, 53, 48, 43, 38))
        self.assertEqual(tab.TUNINGS["dadgad"]["label"], "DADGAD（木吉他）")
        self.assertEqual(tab.TUNINGS["dadgad"]["names"], ("D", "A", "G", "D", "A", "D"))
        self.assertEqual(tab.TUNINGS["dadgad"]["midi"], (62, 57, 55, 50, 45, 38))
        self.assertEqual(tab.TUNINGS["open_d"]["label"], "Open D（木吉他）")
        self.assertEqual(tab.TUNINGS["open_d"]["names"], ("D", "A", "F#", "D", "A", "D"))
        self.assertEqual(tab.TUNINGS["open_d"]["midi"], (62, 57, 54, 50, 45, 38))
        self.assertEqual(tab.TUNINGS["open_g"]["label"], "Open G（木吉他）")
        self.assertEqual(tab.TUNINGS["open_g"]["names"], ("D", "B", "G", "D", "G", "D"))
        self.assertEqual(tab.TUNINGS["open_g"]["midi"], (62, 59, 55, 50, 43, 38))

    def test_constants_frozen(self) -> None:
        self.assertEqual(tab.MAX_FRET, 24)
        self.assertEqual(tab.CAPO_MAX, 12)
        self.assertEqual(tab.DEFAULT_QUANTIZE, 16)
        self.assertEqual(tab.QUANTIZE_CHOICES, (0, 4, 8, 16, 32))
        self.assertEqual(tab.BPM_MIN, 30.0)
        self.assertEqual(tab.BPM_MAX, 300.0)
        self.assertEqual(tab.DEFAULT_BPM, 120.0)

    def test_standard_reference_mapping(self) -> None:
        """验收固定映射：40→(6,0)、64→(1,0)、69→(1,5)、45→(5,0)。"""

        mapping = {40: (6, 0), 64: (1, 0), 69: (1, 5), 45: (5, 0)}
        for midi, (string, fret) in mapping.items():
            self.assertEqual(tab.string_midi("standard", string, fret, 0), midi)
            self.assertEqual(tab.fit_string(midi), string, msg=f"midi {midi} 的最优弦号错误")

    def test_open_strings_all_tunings(self) -> None:
        for tuning, spec in tab.TUNINGS.items():
            for string in range(1, 7):
                self.assertEqual(
                    tab.string_midi(tuning, string, 0, 0),
                    spec["midi"][string - 1],
                    msg=f"{tuning} 弦 {string} 空弦音高错误",
                )

    def test_capo_offsets_all_tunings_capo_0_to_7(self) -> None:
        """capo 0–7 对四套调弦的所有空弦整体升 capo 个半音。"""

        for tuning, spec in tab.TUNINGS.items():
            for capo in range(0, 8):
                for string in range(1, 7):
                    for fret in (0, 5, 12, 24):
                        expected = spec["midi"][string - 1] + capo + fret
                        self.assertEqual(
                            tab.string_midi(tuning, string, fret, capo),
                            expected,
                            msg=f"{tuning} capo={capo} string={string} fret={fret}",
                        )
                        fit = tab.fit_string(expected, tuning, capo)
                        self.assertIsNotNone(fit, msg=f"{tuning} capo={capo} 的 {expected} 应可弹")
                        self.assertEqual(
                            tab.string_midi(tuning, fit, expected - spec["midi"][fit - 1] - capo, capo),
                            expected,
                        )

    def test_drop_d_low_d_mapping(self) -> None:
        """Drop D 低音 D 弦：midi 38 → string 6 fret 0；standard 下不可弹。"""

        self.assertEqual(tab.string_midi("drop_d", 6, 0, 0), 38)
        self.assertEqual(tab.fit_string(38, "drop_d"), 6)
        self.assertIsNone(tab.fit_string(38, "standard"))
        self.assertIsNone(tab.fit_string(37, "drop_d"))
        # Drop D 的 A 弦（string 5）仍为 45，弦 6 空弦为 38。
        self.assertEqual(tab.string_midi("drop_d", 5, 0, 0), 45)
        self.assertEqual(tab.fit_string(45, "drop_d"), 5)
        # capo=3 时 midi 41 = 38 + 3 → (6, 0)。
        self.assertEqual(tab.fit_string(41, "drop_d", capo=3), 6)
        positions = tab.assign_positions([_note(41)], tuning="drop_d", capo=3)
        self.assertEqual(_positions_of(positions), [(6, 0)])
        self.assertEqual(tab.string_midi("drop_d", positions[0]["string"], positions[0]["fret"], 3), 41)

    def test_drop_d_assign_position_lowest_note(self) -> None:
        positions = tab.assign_positions([_note(38)], tuning="drop_d", capo=0)
        self.assertEqual(_positions_of(positions), [(6, 0)])

    def test_fit_string_prefers_lowest_fret(self) -> None:
        """fit_string：fret 最小优先；不可弹返回 None（与全候选暴力结果一致）。"""

        for tuning, spec in tab.TUNINGS.items():
            for capo in range(0, 8):
                for midi in range(20, 112):
                    candidates = []
                    for string in range(1, 7):
                        fret = midi - spec["midi"][string - 1] - capo
                        if 0 <= fret <= tab.MAX_FRET:
                            candidates.append((fret, string))
                    expected = min(candidates)[1] if candidates else None
                    self.assertEqual(
                        tab.fit_string(midi, tuning, capo),
                        expected,
                        msg=f"{tuning} capo={capo} midi={midi}",
                    )

    def test_fit_string_min_max_fret(self) -> None:
        self.assertEqual(tab.fit_string(64, "standard", max_fret=0), 1)
        self.assertIsNone(tab.fit_string(65, "standard", max_fret=0))
        self.assertEqual(tab.fit_string(88, "standard"), 1)  # 64 + 24
        self.assertIsNone(tab.fit_string(89, "standard"))
        self.assertEqual(tab.fit_string(40, "standard", max_fret=24), 6)

    def test_eb_and_d_standard_open_midi(self) -> None:
        self.assertEqual(tuple(tab.string_midi("eb_standard", s, 0) for s in range(1, 7)), (63, 58, 54, 49, 44, 39))
        self.assertEqual(tuple(tab.string_midi("d_standard", s, 0) for s in range(1, 7)), (62, 57, 53, 48, 43, 38))
        # 降半音调弦：标准调弦的 E4(64) 变成 Eb4(63)，需要 1 品才能得到 64。
        positions = tab.assign_positions([_note(64)], tuning="eb_standard")
        self.assertEqual(_positions_of(positions), [(1, 1)])
        self.assertEqual(tab.string_midi("eb_standard", 1, 1), 64)

    def test_open_string_melody_uses_open_positions(self) -> None:
        """6 个空弦音组成的旋律应全部落在空弦上（开弦偏好）。"""

        midis = (40, 45, 50, 55, 59, 64)
        notes = [_note(midi, index * 0.5, 0.4) for index, midi in enumerate(midis)]
        positions = tab.assign_positions(notes)
        self.assertEqual(_positions_of(positions), [(6, 0), (5, 0), (4, 0), (3, 0), (2, 0), (1, 0)])

    def test_capo7_assigns_open_position(self) -> None:
        # standard capo 7：高音 e 空弦 = 71，故 midi 71 → (1, 0)。
        positions = tab.assign_positions([_note(71)], capo=7)
        self.assertEqual(_positions_of(positions), [(1, 0)])
        self.assertEqual(tab.string_midi("standard", 1, 0, 7), 71)
        result = tab.to_tab([_note(71, 0.0, 0.2)], capo=7)
        self.assertEqual(result["capo"], 7)
        self.assertTrue(result["ascii"][0].startswith("e|0--"))


class AssignPositionsTest(unittest.TestCase):
    """assign_positions：候选完整性、可演奏性、确定性与规范音阶样例。"""

    def test_golden_positions(self) -> None:
        positions = tab.assign_positions(GOLDEN_NOTES)
        self.assertEqual(positions, GOLDEN_POSITIONS)

    def test_all_positions_playable_and_pitch_exact(self) -> None:
        """所有位置 0≤fret≤24、1≤string≤6，且 string_midi 回算等于原音高。"""

        for tuning, spec in tab.TUNINGS.items():
            for capo in range(0, 8):
                notes = [_note(midi, index * 0.05) for index, midi in enumerate(range(20, 112))]
                positions = tab.assign_positions(notes, tuning=tuning, capo=capo)
                playable = [
                    midi
                    for midi in range(20, 112)
                    if any(0 <= midi - spec["midi"][string - 1] - capo <= tab.MAX_FRET for string in range(1, 7))
                ]
                self.assertEqual(
                    [position["midi"] for position in positions],
                    playable,
                    msg=f"{tuning} capo={capo} 的可弹音符数量/顺序错误",
                )
                for position in positions:
                    self.assertTrue(1 <= position["string"] <= 6)
                    self.assertTrue(0 <= position["fret"] <= 24)
                    self.assertEqual(
                        tab.string_midi(tuning, position["string"], position["fret"], capo),
                        position["midi"],
                    )
                starts = [position["start"] for position in positions]
                self.assertEqual(starts, sorted(starts))

    def test_unplayable_notes_skipped_in_order(self) -> None:
        notes = [
            _note(30, 0.0),
            _note(64, 0.5),
            _note(100, 1.0),
            _note(67, 1.5),
            _note(20, 2.0),
            _note(45, 2.5),
        ]
        positions = tab.assign_positions(notes)
        self.assertEqual([position["midi"] for position in positions], [64, 67, 45])
        self.assertEqual([position["start"] for position in positions], [0.5, 1.5, 2.5])

    def test_note_metadata_copied(self) -> None:
        note = {"start": 1.25, "duration": 0.5, "midi": 64, "confidence": 0.42}
        positions = tab.assign_positions([note])
        self.assertEqual(positions[0]["start"], 1.25)
        self.assertEqual(positions[0]["duration"], 0.5)
        self.assertEqual(positions[0]["confidence"], 0.42)
        self.assertEqual(set(positions[0]), {"string", "fret", "midi", "start", "duration", "confidence"})

    def test_confidence_defaults_to_one(self) -> None:
        positions = tab.assign_positions([{"start": 0.0, "duration": 0.2, "midi": 64}])
        self.assertEqual(positions[0]["confidence"], 1.0)

    def test_unsorted_notes_are_sorted_by_start(self) -> None:
        notes = [_note(67, 1.0), _note(64, 0.0), _note(62, 0.5)]
        positions = tab.assign_positions(notes)
        self.assertEqual([position["midi"] for position in positions], [64, 62, 67])
        self.assertEqual([position["start"] for position in positions], [0.0, 0.5, 1.0])

    def test_determinism_same_input_twice(self) -> None:
        """同一输入两次运行结果必须完全一致（含 to_tab 全结构）。"""

        midis = [64, 62, 60, 59, 57, 55, 60, 64, 67, 69, 67, 64, 62, 60, 59, 55, 52, 55, 57, 60]
        notes = [_note(midi, index * 0.25, 0.2) for index, midi in enumerate(midis * 3)]
        first = tab.assign_positions(notes)
        second = tab.assign_positions(notes)
        self.assertEqual(first, second)
        self.assertEqual(tab.to_tab(notes), tab.to_tab(notes))
        self.assertEqual(tab.to_tab(notes)["positions"], first)

    def test_inputs_not_mutated(self) -> None:
        notes = copy.deepcopy(GOLDEN_NOTES)
        snapshot = copy.deepcopy(notes)
        tab.assign_positions(notes)
        tab.to_tab(notes)
        self.assertEqual(notes, snapshot)
        self.assertEqual([set(note) for note in notes], [set(note) for note in snapshot])

    def test_canonical_scale_frozen(self) -> None:
        """规范 C 大调音阶样例：冻结指法 + 相邻品位跨度 ≤ 4 + 无同音异位。"""

        notes = [_note(midi, index * 0.25, 0.2) for index, midi in enumerate(CANONICAL_SCALE_MIDI)]
        positions = tab.assign_positions(notes)
        self.assertEqual(_positions_of(positions), CANONICAL_SCALE_POSITIONS)
        frets = [fret for _string, fret in CANONICAL_SCALE_POSITIONS]
        adjacent = [abs(frets[index] - frets[index - 1]) for index in range(1, len(frets))]
        self.assertLessEqual(max(adjacent), 4, msg="规范音阶相邻品位跨度过大")
        self.assertEqual(len({position["midi"] for position in positions}), len(positions))

    def test_compact_scale_fragment_span(self) -> None:
        """开放把位五声音阶片段整体品位跨度 ≤ 4。"""

        notes = [_note(midi, index * 0.25, 0.2) for index, midi in enumerate(COMPACT_SCALE_MIDI)]
        positions = tab.assign_positions(notes)
        self.assertEqual(_positions_of(positions), COMPACT_SCALE_POSITIONS)
        frets = [fret for _string, fret in COMPACT_SCALE_POSITIONS]
        self.assertLessEqual(max(frets) - min(frets), 4)
        self.assertLessEqual(max(abs(frets[i] - frets[i - 1]) for i in range(1, len(frets))), 4)

    def test_repeat_pitch_no_alternate_position(self) -> None:
        """同音重复不得在同音异位之间来回跳（每个 midi 只对应一个位置）。"""

        midis = [64, 67, 64, 69, 64, 71, 64]
        notes = [_note(midi, index * 0.5, 0.3) for index, midi in enumerate(midis)]
        positions = tab.assign_positions(notes)
        self.assertEqual(
            _positions_of(positions),
            [(3, 9), (2, 8), (3, 9), (2, 10), (3, 9), (1, 7), (3, 9)],
        )
        by_midi: dict[int, set[tuple[int, int]]] = {}
        for midi, position in zip(midis, positions):
            by_midi.setdefault(midi, set()).add((position["string"], position["fret"]))
        for midi, used in by_midi.items():
            self.assertEqual(len(used), 1, msg=f"midi {midi} 出现同音异位：{sorted(used)}")

        high_midis = [72, 74, 64, 76, 64, 71, 64]
        high_notes = [_note(midi, index * 0.5, 0.3) for index, midi in enumerate(high_midis)]
        high_positions = tab.assign_positions(high_notes)
        self.assertEqual(
            _positions_of(high_positions),
            [(3, 17), (3, 19), (5, 19), (2, 17), (5, 19), (4, 21), (5, 19)],
        )
        high_by_midi: dict[int, set[tuple[int, int]]] = {}
        for midi, position in zip(high_midis, high_positions):
            high_by_midi.setdefault(midi, set()).add((position["string"], position["fret"]))
        for midi, used in high_by_midi.items():
            self.assertEqual(len(used), 1, msg=f"midi {midi} 出现同音异位：{sorted(used)}")

    def test_capo_positions_are_pitch_exact(self) -> None:
        notes = [_note(midi, index * 0.25, 0.2) for index, midi in enumerate(range(55, 85))]
        for tuning in tab.TUNINGS:
            for capo in range(0, 8):
                positions = tab.assign_positions(notes, tuning=tuning, capo=capo)
                for position in positions:
                    self.assertEqual(
                        tab.string_midi(tuning, position["string"], position["fret"], capo),
                        position["midi"],
                    )

    def test_long_input_deterministic(self) -> None:
        """长输入（2000 音）不崩溃且两次结果一致。"""

        midis = [(40 + (index * 7) % 49) for index in range(2000)]
        notes = [_note(midi, index * 0.05, 0.04) for index, midi in enumerate(midis)]
        first = tab.assign_positions(notes)
        second = tab.assign_positions(notes)
        self.assertEqual(first, second)
        self.assertEqual(len(first), 2000)


class TabRenderTest(unittest.TestCase):
    """to_tab：黄金 ASCII、小节结构、量化/BPM、空输入与单元格规则。"""

    def test_golden_tab(self) -> None:
        result = tab.to_tab(GOLDEN_NOTES)
        self.assertEqual(
            set(result),
            {"positions", "measures", "ascii", "bpm", "quantize", "tuning", "tuning_label", "capo"},
        )
        self.assertEqual(result["positions"], GOLDEN_POSITIONS)
        self.assertEqual(result["ascii"], GOLDEN_ASCII)
        self.assertEqual(result["bpm"], 120.0)
        self.assertEqual(result["quantize"], 16)
        self.assertEqual(result["tuning"], "standard")
        self.assertEqual(result["tuning_label"], "标准调弦")
        self.assertEqual(result["capo"], 0)

    def test_golden_measures(self) -> None:
        result = tab.to_tab(GOLDEN_NOTES)
        measures = result["measures"]
        self.assertEqual(len(measures), 2)

        self.assertEqual(measures[0]["index"], 1)
        self.assertEqual(measures[0]["start"], 0.0)
        self.assertEqual(measures[0]["end"], 2.0)
        self.assertEqual(measures[0]["bpm"], 120.0)
        self.assertEqual(measures[0]["notes"], GOLDEN_POSITIONS[:4])
        self.assertEqual(measures[0]["ascii"], GOLDEN_MEASURE_1_ASCII)

        self.assertEqual(measures[1]["index"], 2)
        self.assertEqual(measures[1]["start"], 2.0)
        self.assertEqual(measures[1]["end"], 4.0)
        self.assertEqual(measures[1]["notes"], GOLDEN_POSITIONS[4:])
        self.assertEqual(measures[1]["ascii"], GOLDEN_MEASURE_2_ASCII)

        self.assertEqual(
            [position for measure in measures for position in measure["notes"]],
            result["positions"],
        )

    def test_ascii_six_rows_and_bars(self) -> None:
        result = tab.to_tab(GOLDEN_NOTES)
        self.assertEqual(len(result["ascii"]), 6)
        for row in result["ascii"]:
            self.assertEqual(row.count("|"), len(result["measures"]) + 1)
        # 弦顺序固定 1 → 6（高音 e 在前），标签取调弦 names。
        labels = [row.split("|", 1)[0] for row in result["ascii"]]
        self.assertEqual(labels, ["e", "B", "G", "D", "A", "E"])
        for row in result["ascii"]:
            self.assertEqual(len(row), len("e") + 1 + 2 * 48 + 2)

    def test_measure_ascii_matches_global_rows(self) -> None:
        """整曲行 = 各小节格串用 ``|`` 连接，逐字符一致。"""

        cases = [
            (GOLDEN_NOTES, {}),
            ([_note(64, 0.0, 0.2), _note(67, 5.0, 0.2)], {"bpm": 100}),
            ([_note(60, 0.0, 0.2), _note(62, 0.5, 0.2), _note(64, 1.0, 0.2)], {"quantize": 8}),
        ]
        for notes, kwargs in cases:
            result = tab.to_tab(notes, **kwargs)
            labels = [row.split("|", 1)[0] for row in result["ascii"]]
            for string, row in enumerate(result["ascii"]):
                segments: list[str] = []
                for measure in result["measures"]:
                    measure_row = measure["ascii"][string]
                    prefix = labels[string] + "|"
                    self.assertTrue(measure_row.startswith(prefix))
                    self.assertTrue(measure_row.endswith("|"))
                    segments.append(measure_row[len(prefix):-1])
                self.assertEqual(row, labels[string] + "|" + "|".join(segments) + "|")
            self.assertEqual(
                [position for measure in result["measures"] for position in measure["notes"]],
                result["positions"],
            )
            # 每小节 6 行。
            for measure in result["measures"]:
                self.assertEqual(len(measure["ascii"]), 6)

    def test_explicit_positions_match_computed(self) -> None:
        computed = tab.to_tab(GOLDEN_NOTES)
        explicit = tab.to_tab(GOLDEN_NOTES, positions=computed["positions"])
        self.assertEqual(explicit, computed)

    def test_explicit_positions_are_sorted(self) -> None:
        computed = tab.to_tab(GOLDEN_NOTES)
        reversed_positions = list(reversed(computed["positions"]))
        explicit = tab.to_tab(GOLDEN_NOTES, positions=reversed_positions)
        self.assertEqual(explicit["ascii"], computed["ascii"])
        self.assertEqual(explicit["positions"], computed["positions"])
        self.assertEqual(
            [position for measure in explicit["measures"] for position in measure["notes"]],
            computed["positions"],
        )

    def test_empty_input(self) -> None:
        result = tab.to_tab([])
        self.assertEqual(result["positions"], [])
        self.assertEqual(len(result["measures"]), 1)
        self.assertEqual(result["measures"][0]["index"], 1)
        self.assertEqual(result["measures"][0]["notes"], [])
        self.assertEqual(len(result["ascii"]), 6)
        expected = "e|" + "---" * 16 + "|"
        self.assertEqual(result["ascii"][0], expected)
        self.assertEqual(result["ascii"][-1], "E|" + "---" * 16 + "|")
        for row in result["ascii"]:
            self.assertEqual(len(row), 51)
            self.assertEqual(row.count("|"), 2)
        self.assertEqual(result["bpm"], 120.0)
        self.assertEqual(result["quantize"], 16)

    def test_empty_input_other_tuning_and_quantize(self) -> None:
        result = tab.to_tab([], tuning="drop_d", quantize=8, capo=2)
        self.assertEqual(len(result["measures"]), 1)
        self.assertEqual(result["measures"][0]["notes"], [])
        self.assertEqual([row.split("|", 1)[0] for row in result["ascii"]], ["e", "B", "G", "D", "A", "D"])
        self.assertEqual(result["ascii"][0], "e|" + "---" * 8 + "|")
        self.assertEqual(result["tuning_label"], "Drop D")
        self.assertEqual(result["capo"], 2)

    def test_all_unplayable_renders_empty(self) -> None:
        result = tab.to_tab([_note(20, 0.0), _note(110, 0.5)])
        self.assertEqual(result["positions"], [])
        self.assertEqual(result["measures"][0]["notes"], [])
        self.assertEqual(result["ascii"], tab.to_tab([])["ascii"])

    def test_multi_digit_fret_cells(self) -> None:
        cases = {88: "24-", 74: "10-", 69: "5--", 64: "0--"}
        for midi, cell in cases.items():
            result = tab.to_tab([_note(midi, 0.0, 0.2)])
            row = result["ascii"][0]
            self.assertEqual(row[: 2 + len(cell)], "e|" + cell, msg=f"midi {midi} 的品位格错误：{row!r}")

    def test_quantize_8_grid(self) -> None:
        result = tab.to_tab([_note(64, 0.5, 0.2)], quantize=8)
        self.assertEqual(result["quantize"], 8)
        self.assertEqual(len(result["measures"]), 1)
        # slot = 0.25s，0.5s → col 2 → 6 个 '-'
        self.assertEqual(result["ascii"][0], "e|------0--" + "---" * 5 + "|")
        self.assertEqual(len(result["ascii"][0]), 1 + 1 + 8 * 3 + 1)

    def test_quantize_32_grid(self) -> None:
        result = tab.to_tab([_note(64, 0.0, 0.2)], quantize=32)
        self.assertEqual(result["quantize"], 32)
        self.assertEqual(result["measures"][0]["ascii"][0], "e|0--" + "---" * 31 + "|")
        self.assertEqual(len(result["ascii"][0]), 1 + 1 + 32 * 3 + 1)

    def test_quantize_4_grid(self) -> None:
        result = tab.to_tab([_note(64, 1.0, 0.2)], quantize=4)
        # slot = 0.5s → col 2（第 3 格）
        self.assertEqual(result["ascii"][0], "e|------0--" + "---" + "|")

    def test_quantize_zero_uses_16_grid(self) -> None:
        result_zero = tab.to_tab(GOLDEN_NOTES, quantize=0)
        result_16 = tab.to_tab(GOLDEN_NOTES, quantize=16)
        self.assertEqual(result_zero["quantize"], 0)
        self.assertEqual(result_zero["ascii"], result_16["ascii"])
        self.assertEqual(result_zero["measures"], result_16["measures"])
        # 原始 start/duration 不被量化改写。
        self.assertEqual(result_zero["positions"], GOLDEN_POSITIONS)

    def test_quantize_rounding(self) -> None:
        slot_note_a = tab.to_tab([_note(64, 0.0624, 0.1)], quantize=16)
        slot_note_b = tab.to_tab([_note(64, 0.0626, 0.1)], quantize=16)
        self.assertTrue(slot_note_a["ascii"][0].startswith("e|0--"))
        self.assertTrue(slot_note_b["ascii"][0].startswith("e|---0--"))

    def test_bpm_100_measure_structure(self) -> None:
        notes = [_note(64, 0.0, 0.2), _note(59, 5.0, 0.2)]
        result = tab.to_tab(notes, bpm=100.0)
        self.assertEqual(len(result["measures"]), 3)
        self.assertEqual([measure["index"] for measure in result["measures"]], [1, 2, 3])
        for measure, expected_start in zip(result["measures"], [0.0, 2.4, 4.8]):
            self.assertAlmostEqual(measure["start"], expected_start, places=9)
            self.assertAlmostEqual(measure["end"], expected_start + 2.4, places=9)
            self.assertEqual(measure["bpm"], 100.0)
        self.assertEqual([position["midi"] for position in result["measures"][0]["notes"]], [64])
        self.assertEqual([position["midi"] for position in result["measures"][2]["notes"]], [59])
        # 5.0s / 0.15s = 33.33 → col 33；第 3 小节（cols 32–47）第 2 格 → 3 个 '-'。
        self.assertTrue(result["measures"][0]["ascii"][0].startswith("e|0--"))
        self.assertTrue(result["measures"][2]["ascii"][1].startswith("B|---0--"))

    def test_bpm_60_measure_boundary(self) -> None:
        result = tab.to_tab([_note(64, 0.0, 0.2), _note(59, 4.0, 0.2)], bpm=60.0)
        self.assertEqual(len(result["measures"]), 2)
        self.assertEqual(result["measures"][1]["start"], 4.0)
        self.assertEqual(result["measures"][1]["notes"][0]["midi"], 59)
        self.assertTrue(result["measures"][1]["ascii"][1].startswith("B|0--"))

    def test_beats_per_measure_3_4(self) -> None:
        result = tab.to_tab([_note(64, 1.6, 0.2)], quantize=16, beats_per_measure=3)
        self.assertEqual(len(result["measures"]), 2)
        # grid_q=16、3/4 → 12 格/小节；1.6s → col 13 → 第 2 小节第 2 格。
        self.assertEqual(len(result["measures"][0]["ascii"][0]), 1 + 1 + 12 * 3 + 1)
        self.assertTrue(result["measures"][1]["ascii"][0].startswith("e|---0--"))

    def test_same_cell_higher_confidence_wins(self) -> None:
        positions = [
            {"string": 1, "fret": 5, "midi": 69, "start": 0.0, "duration": 0.2, "confidence": 0.4},
            {"string": 1, "fret": 7, "midi": 71, "start": 0.0, "duration": 0.2, "confidence": 0.9},
        ]
        result = tab.to_tab([], positions=positions)
        self.assertEqual(result["ascii"][0], "e|7--" + "---" * 15 + "|")
        self.assertEqual(len(result["positions"]), 2)
        self.assertEqual(len(result["measures"][0]["notes"]), 2)

    def test_same_cell_tie_uses_earlier(self) -> None:
        positions = [
            {"string": 1, "fret": 5, "midi": 69, "start": 0.0, "duration": 0.2, "confidence": 0.9},
            {"string": 1, "fret": 7, "midi": 71, "start": 0.0, "duration": 0.2, "confidence": 0.9},
        ]
        result = tab.to_tab([], positions=positions)
        self.assertEqual(result["ascii"][0], "e|5--" + "---" * 15 + "|")

    def test_same_column_different_strings_both_rendered(self) -> None:
        positions = [
            {"string": 1, "fret": 0, "midi": 64, "start": 0.0, "duration": 0.2, "confidence": 0.9},
            {"string": 2, "fret": 5, "midi": 64, "start": 0.0, "duration": 0.2, "confidence": 0.9},
        ]
        result = tab.to_tab([], positions=positions)
        rows = result["ascii"]
        self.assertTrue(rows[0].startswith("e|0--"))
        self.assertTrue(rows[1].startswith("B|5--"))
        self.assertEqual(
            [position for measure in result["measures"] for position in measure["notes"]],
            result["positions"],
        )

    def test_quantized_tail_extension_keeps_all_positions(self) -> None:
        """量化四舍五入到末尾小节之后时，扩展小节而不是丢失位置。"""

        result = tab.to_tab([_note(64, 3.95, 0.02)], bpm=120.0, quantize=16)
        self.assertEqual(len(result["positions"]), 1)
        self.assertEqual(
            sum(len(measure["notes"]) for measure in result["measures"]),
            len(result["positions"]),
        )
        self.assertGreaterEqual(len(result["measures"]), 2)
        rendered = "".join("".join(measure["ascii"][0].split("|")[1:-1]) for measure in result["measures"])
        self.assertIn("0--", rendered)

    def test_ascii_cell_width_three(self) -> None:
        result = tab.to_tab(GOLDEN_NOTES)
        for measure in result["measures"]:
            for row in measure["ascii"]:
                cells = row.split("|")[1:-1]
                self.assertEqual(len(cells), 1)
                self.assertEqual(len(cells[0]), 48)
                self.assertEqual(len(cells[0]) % 3, 0)

    def test_measure_start_order(self) -> None:
        result = tab.to_tab([_note(64, 0.0, 0.2), _note(67, 9.0, 0.2)], bpm=120.0)
        starts = [measure["start"] for measure in result["measures"]]
        self.assertEqual(starts, sorted(starts))
        self.assertEqual([measure["index"] for measure in result["measures"]], list(range(1, len(starts) + 1)))


class TabWarningsTest(unittest.TestCase):
    """中文 warning：空输入、全部/部分越界音。"""

    def test_empty_input_warning(self) -> None:
        warnings = tab.tab_warnings([])
        self.assertEqual(warnings, ["未检测到音符，TAB 为空谱"])
        self.assertIn("TAB", warnings[0])

    def test_no_warning_when_all_playable(self) -> None:
        self.assertEqual(tab.tab_warnings(GOLDEN_NOTES), [])

    def test_all_unplayable_warning(self) -> None:
        warnings = tab.tab_warnings([_note(20), _note(110)])
        self.assertEqual(len(warnings), 1)
        self.assertIn("所有音符超出可弹音域", warnings[0])
        self.assertIn("2", warnings[0])

    def test_partial_unplayable_warning(self) -> None:
        warnings = tab.tab_warnings([_note(64), _note(20), _note(67), _note(110)])
        self.assertEqual(len(warnings), 1)
        self.assertIn("有 2 个音超出所选调弦的可弹音域", warnings[0])
        self.assertIn("省略", warnings[0])

    def test_unplayable_depends_on_capo(self) -> None:
        # standard 最高可弹音为 64+24=88；capo=5 时上限 93。
        self.assertEqual(tab.tab_warnings([_note(90)]), ["所有音符超出可弹音域（共 1 个），无法生成指法"])
        self.assertEqual(tab.tab_warnings([_note(90)], capo=5), [])
        # Drop D 低音下限 38。
        self.assertEqual(tab.tab_warnings([_note(38)], tuning="drop_d"), [])
        self.assertEqual(tab.tab_warnings([_note(38)], tuning="standard"), [
            "所有音符超出可弹音域（共 1 个），无法生成指法"
        ])

    def test_warnings_do_not_change_positions(self) -> None:
        notes = [_note(20), _note(64), _note(110)]
        before = tab.assign_positions(notes)
        tab.tab_warnings(notes)
        after = tab.assign_positions(notes)
        self.assertEqual(before, after)
        self.assertEqual([position["midi"] for position in after], [64])


class ValidationTest(unittest.TestCase):
    """非法参数统一抛 ValueError（HTTP 层映射 400）。"""

    def test_invalid_tuning(self) -> None:
        for tuning in ("", "drop_c", "STANDARD", None, 1):
            with self.assertRaises(ValueError):
                tab.string_midi(tuning, 1, 0)  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                tab.fit_string(64, tuning)  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                tab.assign_positions([], tuning=tuning)  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                tab.to_tab([], tuning=tuning)  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                tab.tab_warnings([], tuning=tuning)  # type: ignore[arg-type]

    def test_invalid_capo(self) -> None:
        for capo in (-1, 13, 1.0, True, "0", None):
            with self.assertRaises(ValueError):
                tab.string_midi("standard", 1, 0, capo)  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                tab.fit_string(64, capo=capo)  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                tab.assign_positions(GOLDEN_NOTES, capo=capo)  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                tab.to_tab(GOLDEN_NOTES, capo=capo)  # type: ignore[arg-type]

    def test_valid_capo_bounds(self) -> None:
        self.assertEqual(tab.string_midi("standard", 1, 0, 0), 64)
        self.assertEqual(tab.string_midi("standard", 1, 0, 12), 76)
        self.assertEqual(tab.fit_string(76, "standard", capo=12), 1)

    def test_invalid_string(self) -> None:
        for string in (0, 7, -1, 1.0, True, "1", None):
            with self.assertRaises(ValueError):
                tab.string_midi("standard", string, 0)  # type: ignore[arg-type]

    def test_invalid_fret(self) -> None:
        for fret in (-1, 25, 1.0, True, "0", None):
            with self.assertRaises(ValueError):
                tab.string_midi("standard", 1, fret)  # type: ignore[arg-type]

    def test_invalid_midi(self) -> None:
        for midi in (-1, 128, 64.0, True, "64", None):
            with self.assertRaises(ValueError):
                tab.fit_string(midi)  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                tab.assign_positions([{"start": 0.0, "duration": 0.2, "midi": midi}])  # type: ignore[arg-type]

    def test_invalid_max_fret(self) -> None:
        for max_fret in (-1, 25, 5.0, True, None):
            with self.assertRaises(ValueError):
                tab.fit_string(64, max_fret=max_fret)  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                tab.assign_positions([_note(64)], max_fret=max_fret)  # type: ignore[arg-type]

    def test_invalid_quantize(self) -> None:
        for quantize in (1, 3, 5, 12, 31, 33, 8.0, True, "16", None):
            with self.assertRaises(ValueError):
                tab.to_tab(GOLDEN_NOTES, quantize=quantize)  # type: ignore[arg-type]

    def test_invalid_bpm(self) -> None:
        for bpm in (0, 29.99, 300.01, -120, math.nan, math.inf, -math.inf, True, "120", None):
            with self.assertRaises(ValueError):
                tab.to_tab(GOLDEN_NOTES, bpm=bpm)  # type: ignore[arg-type]

    def test_valid_bpm_bounds(self) -> None:
        self.assertEqual(tab.to_tab(GOLDEN_NOTES, bpm=30)["bpm"], 30.0)
        self.assertEqual(tab.to_tab(GOLDEN_NOTES, bpm=300)["bpm"], 300.0)
        self.assertEqual(tab.to_tab(GOLDEN_NOTES, bpm=120)["bpm"], 120.0)

    def test_invalid_beats_per_measure(self) -> None:
        for beats in (0, -4, 17, 4.0, True, None):
            with self.assertRaises(ValueError):
                tab.to_tab(GOLDEN_NOTES, beats_per_measure=beats)  # type: ignore[arg-type]

    def test_invalid_note_fields(self) -> None:
        bad_notes = [
            {},
            {"midi": 64, "start": -0.1, "duration": 0.2},
            {"midi": 64, "start": math.nan, "duration": 0.2},
            {"midi": 64, "start": 0.0, "duration": -0.2},
            {"midi": 64, "start": 0.0, "duration": math.inf},
            {"midi": 64, "start": 0.0, "duration": 0.2, "confidence": 1.5},
            {"midi": 64, "start": 0.0, "duration": 0.2, "confidence": -0.1},
            "not-a-dict",
        ]
        for note in bad_notes:
            with self.assertRaises(ValueError):
                tab.assign_positions([note])  # type: ignore[list-item]
            with self.assertRaises(ValueError):
                tab.tab_warnings([note])  # type: ignore[list-item]

    def test_note_optional_fields_default(self) -> None:
        """start/duration/confidence 可缺省（SPEC 可选字段），缺省值 0/0/1.0。"""

        positions = tab.assign_positions([{"midi": 64}])
        self.assertEqual(len(positions), 1)
        self.assertEqual(positions[0]["start"], 0.0)
        self.assertEqual(positions[0]["duration"], 0.0)
        self.assertEqual(positions[0]["confidence"], 1.0)
        self.assertEqual(tab.tab_warnings([{"midi": 64}]), [])
        rendered = tab.to_tab([{"midi": 64}])
        self.assertEqual(len(rendered["positions"]), 1)
        self.assertEqual(rendered["positions"][0]["string"], 1)
        self.assertEqual(rendered["positions"][0]["fret"], 0)

    def test_invalid_positions(self) -> None:
        good = {"string": 1, "fret": 0, "midi": 64, "start": 0.0, "duration": 0.2, "confidence": 0.9}
        bad_positions = [
            dict(good, midi=65),  # 音高不匹配
            dict(good, string=7),
            dict(good, string=0),
            dict(good, fret=25),
            dict(good, fret=-1),
            {key: value for key, value in good.items() if key != "midi"},
            dict(good, confidence=2.0),
            "not-a-dict",
        ]
        for position in bad_positions:
            with self.assertRaises(ValueError):
                tab.to_tab([], positions=[position])  # type: ignore[list-item]

    def test_invalid_notes_container(self) -> None:
        with self.assertRaises(ValueError):
            tab.assign_positions("not-a-list")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            tab.tab_warnings(123)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            tab.to_tab([], positions="not-a-list")  # type: ignore[arg-type]

    def test_too_long_timeline_raises_value_error(self) -> None:
        """异常大的时间值抛 ValueError（而非 OverflowError/MemoryError）。"""

        with self.assertRaises(ValueError):
            tab.to_tab([_note(64, 1e308, 0.2)])
        with self.assertRaises(ValueError):
            tab.to_tab([_note(64, 1_000_000.0, 0.2)])


if __name__ == "__main__":
    unittest.main()
