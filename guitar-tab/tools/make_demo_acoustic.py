# GuitarTab Studio · 木吉他演示音频生成器
"""生成 ``guitar-tab/assets/demo_acoustic.wav``（8 秒，C–G–Am–F 扫弦）。

用途：
- 桌面版/网页/安卓的「木吉他」示例音频（与电吉他 ``demo_riff.wav`` 并列）；
- 验收「木吉他解析」：单声道扫弦音频 → 和弦解读 + TAB/效果器分析。

生成过程完全确定性（固定随机种子），可在开发机重跑：

    guitar-tab\\py.cmd guitar-tab\\tools\\make_demo_acoustic.py

注意：该脚本只用于开发/构建演示资源，运行时（桌面/网页/安卓）不依赖它。
"""

from __future__ import annotations

import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.benchmark import synth_guitar_note_array  # noqa: E402

SR = 22050
DURATION = 8.0
#: 每小节 2 秒，C–Am–F–G；每小节两次扫弦（0 / 1 秒），6 根弦依次拨响（30 ms 扫弦）。
CHORDS = (
    ("C", (60, 64, 67, 72, 76, 79)),
    ("Am", (57, 60, 64, 69, 72, 76)),
    ("F", (53, 57, 60, 65, 69, 72)),
    ("G", (55, 59, 62, 67, 71, 79)),
)
BAR_SECONDS = 2.0
BAR_STRUM_OFFSETS = (0.0, 1.0)
STRING_STAGGER = 0.03
NOTE_SECONDS = 0.95


def render() -> np.ndarray:
    output = np.zeros(int(SR * DURATION), dtype=np.float64)
    for bar, (_name, tones) in enumerate(CHORDS):
        bar_start = bar * BAR_SECONDS
        for strum in BAR_STRUM_OFFSETS:
            for string_index, midi in enumerate(tones):
                note = synth_guitar_note_array(
                    midi,
                    duration=NOTE_SECONDS,
                    sr=SR,
                    velocity=0.45 + 0.05 * string_index,
                    seed=11 + bar * 6 + string_index,
                )
                start = int(
                    round((bar_start + strum + STRING_STAGGER * string_index) * SR)
                )
                end = min(output.size, start + note.size)
                output[start:end] += note[: end - start]
    rng = np.random.default_rng(9)
    output += rng.normal(0.0, 0.0012, output.size)
    peak = float(np.max(np.abs(output))) or 1.0
    return output / peak * 0.9


def main() -> int:
    samples = render()
    target = ROOT / "assets" / "demo_acoustic.wav"
    target.parent.mkdir(parents=True, exist_ok=True)
    pcm = np.clip(samples * 32767.0, -32768, 32767).astype("<i2")
    with wave.open(str(target), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SR)
        handle.writeframes(pcm.tobytes())
    print(f"wrote {target} ({target.stat().st_size} bytes, {DURATION:.0f}s, {SR} Hz mono)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
