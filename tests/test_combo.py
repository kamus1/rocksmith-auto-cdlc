"""Tests of the Combo arrangement: src/RsBuild/Combo.fs and its options in cdlc/.

    python -m unittest discover tests

The tabs are written here as text (alphaTex, which RsBuild reads like a Guitar Pro file). RsBuild has to be compiled.
"""

import contextlib
import io
import json
import random
import tempfile
import unittest
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cdlc import cli, pipeline
from cdlc.pipeline import PipelineError

STANDARD = [40, 45, 50, 55, 59, 64]
E_STANDARD, DROP_D, E_FLAT = "e4 b3 g3 d3 a2 e2", "e4 b3 g3 d3 a2 d2", "eb4 bb3 gb3 db3 ab2 eb2"
CLEAN, OVERDRIVE, DISTORTION, ACOUSTIC, PIANO = 27, 29, 30, 25, 0
OFFSET = 4000                       # ms of the first bar; at 120 bpm a 4/4 bar lasts 2000 ms and a quarter note 500
MIN_REST, HAND_MOVE = 1500, 100     # minRestMs and handMoveMs in Combo.fs


def travel(frets) -> int:
    """Time (ms) to go from some frets to others, all of them given: travelMs in Combo.fs."""
    span = max(frets) - min(frets) if frets else 0
    return 0 if span <= 4 else 250 + 30 * (span - 5)


def game_pitch(string: int, fret: int, tuning: list[int], capo: int) -> int:
    """MIDI pitch of a note in the game: the frets count from the nut and an open string sounds at the capo
    (toMidiNote in Rocksmith2014.NET, and the official songs with a capo)."""
    return STANDARD[string] + tuning[string] + (fret or capo)


def tab(lead: str, other: str, lead_tuning=E_STANDARD, other_tuning=E_STANDARD, lead_sound=DISTORTION,
        other_sound=DISTORTION, tempo=120, other_capo=0, lead_capo=0) -> str:
    def track(name, bars, tuning, sound, capo=0):
        return (f'\\track "{name}" "{name[0]}"\n\\staff {{tabs}}\n\\tuning {tuning}\n\\instrument {sound}\n'
                + (f"\\capo {capo}\n" if capo else "") + "\\ts 4 4\n" + bars + "\n")
    return (f'\\title "Test"\n\\artist "Nobody"\n\\tempo {tempo}\n.\n'
            + track("Lead", lead, lead_tuning, lead_sound, lead_capo) + track("Other", other, other_tuning, other_sound, other_capo))


class Combo:
    """The Combo arrangement RsBuild makes for a tab: notes as (ms, string, fret, sustain ms, xml element)."""

    def __init__(self, text: str, bar_times: dict | None = None):
        with tempfile.TemporaryDirectory() as folder:
            path, xml, times = Path(folder) / "tab.tex", Path(folder) / "combo.xml", Path(folder) / "times.json"
            path.write_text(text, encoding="utf-8")
            args = ["combo-xml", str(path), "0", "1", str(OFFSET), "600000", str(xml)]
            if bar_times:
                times.write_text(json.dumps(bar_times), encoding="utf-8")
                args.append(str(times))
            self.report = pipeline.rsbuild(*args)
            root = ET.parse(xml).getroot()
            pipeline.rsbuild("timeline", str(path), str(Path(folder) / "timeline.json"))
            self.timeline = json.loads((Path(folder) / "timeline.json").read_text(encoding="utf-8"))
        ms = lambda e, name: round(float(e.get(name) or 0) * 1000)
        self.root = root
        self.tuning = [int(root.find("tuning").get(f"string{i}")) for i in range(6)]
        self.capo = int(root.findtext("capo") or 0)
        self.notes = []
        self.shapes = [(ms(h, "startTime"), ms(h, "endTime")) for h in root.iter("handShape")]
        for level in root.iter("level"):
            single, chords = level.find("notes"), level.find("chords")
            for n in [*single, *(n for c in chords for n in c.findall("chordNote"))]:
                self.notes.append((ms(n, "time"), int(n.get("string")), int(n.get("fret")), ms(n, "sustain"), n))
        self.notes.sort(key=lambda n: n[:2])
        self.tones = [(ms(t, "time"), t.get("name")) for t in root.iter("tone")]
        self.base_tone = root.findtext("tonebase")

    def times(self) -> list[int]:
        """Attack times from the start of the tab."""
        return sorted({n[0] - OFFSET for n in self.notes})

    def pitches(self) -> list[tuple[int, int]]:
        """(ms from the start of the tab, MIDI pitch the note has in the game)."""
        return sorted((t - OFFSET, game_pitch(s, f, self.tuning, self.capo)) for t, s, f, _, _ in self.notes)

    def written(self, track: int) -> list[tuple[int, int, int]]:
        """(ms, duration, MIDI pitch) of the notes the tab has in a track, from RsBuild's timeline."""
        return sorted((round(t), round(d), round(p)) for t, d, p, k in self.timeline["notes"] if int(k) == track)


def times(lead, other, **kw) -> list[int]:
    return Combo(tab(lead, other, **kw)).times()


QUARTERS = "5.2.4 5.2.4 5.2.4 5.2.4"        # lead
RIFF = "3.6.4 3.6.4 3.6.4 3.6.4"            # other guitar


def check_links(test: unittest.TestCase, c: Combo, what: str):
    """Hammer-ons, pull-offs, slides and long notes that can be played as they are written."""
    on = {s: [n for n in c.notes if n[1] == s] for s in range(6)}
    for s, notes in on.items():
        for i, (t, _, f, sustain, n) in enumerate(notes):
            previous, following = notes[i - 1] if i else None, notes[i + 1] if i + 1 < len(notes) else None
            where = f"{what}: string {s}, {t - OFFSET} ms"
            if n.get("hammerOn") == "1" and n.get("tap") is None:
                test.assertTrue(previous and previous[2] < f, f"{where}: hammer-on from nowhere")
            if n.get("pullOff") == "1":
                test.assertTrue(previous and previous[2] >= f, f"{where}: pull-off from nowhere")
            if following:
                test.assertLessEqual(t + sustain, following[0], f"{where}: rings over the next note")
            if n.get("slideTo") is not None:
                test.assertTrue(following and following[2] == int(n.get("slideTo")), f"{where}: slides to nowhere")
    test.assertTrue(all(start < end for start, end in c.shapes), what)


@unittest.skipUnless(pipeline.RSBUILD.exists(), "RsBuild is not compiled")
class Rests(unittest.TestCase):
    def test_the_other_guitar_plays_a_whole_bar_of_rest(self):
        c = Combo(tab(f"{QUARTERS} | r.1 | {QUARTERS}", " | ".join([RIFF] * 3)))
        self.assertEqual(c.times(), [500 * i for i in range(12)])
        self.assertEqual([n[1] for n in c.notes], [4] * 4 + [0] * 4 + [4] * 4)

    def test_only_the_lead_when_both_play(self):
        c = Combo(tab(f"{QUARTERS} | r.1 | {QUARTERS}", " | ".join(["3.6.8 3.6.8 3.6.8 3.6.8 3.6.8 3.6.8 3.6.8 3.6.8"] * 3)))
        self.assertEqual([s for t, s, *_ in c.notes if not 2000 <= t - OFFSET < 4000], [4] * 8)

    def test_a_rest_is_filled_up_to_the_lead_even_inside_its_bar(self):
        # The lead comes in on the last beat of the second bar
        eighths = " ".join(["3.6.8"] * 8)
        self.assertEqual(times(f"{QUARTERS} | r.2 r.4 5.2.4", f"{eighths} | {eighths}"),
                         [0, 500, 1000, 1500, 2000, 2250, 2500, 2750, 3000, 3250, 3500])

    def test_short_rests_stay_empty(self):
        # Two beats at 120 bpm: 1 s
        self.assertEqual(times("5.2.4 r.4 r.4 5.2.4 | r.1 | 5.2.1", " | ".join([RIFF] * 3))[:3], [0, 1500, 2000])

    def test_time_to_move_the_hand(self):
        riff = " ".join(["3.6.16"] * 16)            # every 125 ms; the lead comes in at 1750
        for fret, last in ((5, 1625), (9, 1375), (17, 1125)):        # 2, 6 and 14 frets away
            got = times(f"r.2 r.4 r.8 {fret}.2.8 | {QUARTERS}", f"{riff} | {riff}")
            self.assertEqual([t for t in got if t < 1750], list(range(0, last + 1, 125)), fret)

    def test_time_to_move_the_hand_after_the_lead(self):
        riff = " ".join(["3.6.16"] * 16)
        for fret, first in ((5, 125), (17, 625)):
            got = times(f"{fret}.2.16 r.16 r.8 r.4 r.2 | r.1", f"{riff} | {riff}")
            self.assertEqual(got[:3], [0, first, first + 125], fret)

    def test_an_open_string_in_between_does_not_give_time(self):
        """The hand still has to go from fret 17 to 3 (14 frets: 520 ms) and back."""
        riff = " ".join(["3.6.16"] * 16)
        got = Combo(tab(f"17.2.8 0.2.16 r.16 r.4 r.2 | r.1 | r.2 r.4 r.8 0.2.16 17.2.16", " | ".join([riff] * 3)))
        fill = [t - OFFSET for t, s, *_ in got.notes if s == 0]
        self.assertEqual((fill[0], fill[-1]), (625, 5875 - 625))

    def test_too_little_to_be_worth_it(self):
        for other in ("3.6.4 3.6.4 3.6.4 r.4", "3.6.16 3.6.16 3.6.16 3.6.16 r.4 r.2"):     # three notes; half a second
            with self.assertRaises(PipelineError) as e:
                Combo(tab(f"{QUARTERS} | r.1 | {QUARTERS}", f"{RIFF} | {other} | {RIFF}"))
            self.assertIn("nothing to play in the rests", e.exception.detail)

    def test_a_held_note_is_not_a_rest(self):
        self.assertEqual(times("5.2.1 | -.2.1 | -.2.1 | r.1", " | ".join([RIFF] * 4)), [0, 6000, 6500, 7000, 7500])

    def test_before_the_first_note_and_after_the_last(self):
        self.assertEqual(times(f"r.1 | {QUARTERS} | r.1", " | ".join([RIFF] * 3)), [500 * i for i in range(12)])

    def test_the_count_in_is_not_a_rest(self):
        # The lead comes in 1 s after the first bar starts, whatever silence the audio has before it
        self.assertEqual(times(f"r.2 5.2.2 | {QUARTERS} | r.1", " | ".join([RIFF] * 3))[:5], [1000, 2000, 2500, 3000, 3500])

    def test_repeats(self):
        c = times(f"\\ro {QUARTERS} | \\rc 2 r.1", f"\\ro {RIFF} | \\rc 2 {RIFF}")
        self.assertEqual(c, [500 * i for i in range(16)])

    def test_nothing_to_fill(self):
        for other in (f"{RIFF} | r.1", f"3.6.1 | -.6.1"):
            with self.assertRaises(PipelineError) as e:
                Combo(tab(f"{QUARTERS} | r.1", other))
            self.assertIn("nothing to play in the rests", e.exception.detail)


@unittest.skipUnless(pipeline.RSBUILD.exists(), "RsBuild is not compiled")
class Joins(unittest.TestCase):
    """Where one guitar hands over to the other."""

    def test_a_tie_from_before_the_rest_is_not_played_nor_added_to_the_lead(self):
        c = Combo(tab(f"{'5.6.4 ' * 4}| r.1 | 5.6.1", "3.6.1 | -.6.2 3.6.8 3.6.8 3.6.8 3.6.8 | 3.6.1"))
        self.assertEqual(c.times(), [0, 500, 1000, 1500, 3000, 3250, 3500, 3750, 4000])
        self.assertLess(max(n[3] for n in c.notes if n[0] - OFFSET < 2000), 500)

    def test_a_long_note_stops_when_the_lead_comes_in(self):
        for fret, end in ((5, 5000), (12, 5000 - 400)):              # sooner if the hand has to go far
            c = Combo(tab(f"r.1 | r.1 | r.2 {fret}.2.2", f"{RIFF} | (0.6 2.5 2.4).1 | (-.6 -.5 -.4).1"))
            chord = [n for n in c.notes if n[0] == OFFSET + 2000]
            self.assertEqual(len(chord), 3)
            self.assertEqual({n[0] + n[3] for n in chord}, {OFFSET + end - 10})
            self.assertEqual([e for start, e in c.shapes if start == OFFSET + 2000], [OFFSET + end - 10])

    def test_the_hand_is_there_when_a_part_starts_on_an_open_string(self):
        c = Combo(tab("17.2.4 17.2.4 17.2.4 r.4 | r.1", f"{RIFF} | 0.6.4 0.6.4 3.6.4 3.6.4"))
        anchors = [(round(float(a.get("time")) * 1000) - OFFSET, int(a.get("fret"))) for a in c.root.iter("anchor")]
        self.assertEqual(anchors, [(0, 17), (2000, 3)])

    def test_a_hammer_on_without_its_first_note_is_picked(self):
        # The hammered note is the first one inside the rest; the next pair is whole
        c = Combo(tab("5.2.4 5.2.4 5.2.4 5.2.4 | r.1", "3.6.4 3.6.4 3.6.4 3.6{h}.4 | 5.6.4 3.6{h}.4 5.6.4 3.6.4"))
        hammered = {t - OFFSET: n.get("hammerOn") for t, _, _, _, n in c.notes if t - OFFSET >= 2000}
        self.assertNotEqual(hammered[2000], "1")
        self.assertEqual(hammered[3000], "1")


    def test_tapping_from_another_string_stays(self):
        c = Combo(tab("5.3{h}.4 8.2{lht}.4 5.3.4 5.3.4 | r.1", f"{RIFF} | {RIFF}"))
        self.assertEqual([n.get("hammerOn") for t, _, _, _, n in c.notes if t == OFFSET + 500], ["1"])

    def test_a_cut_bend_keeps_its_pace(self):
        """Up to a tone in the middle of the bar and back; the lead comes in at three quarters of it."""
        c = Combo(tab("r.1 | r.1 | r.2 r.4 7.2.4", f"{RIFF} | {RIFF} | 7.3{{b (0 4 0)}}.1"))
        note = next(n for t, _, _, _, n in c.notes if t == OFFSET + 4000)
        bends = [(round(float(b.get("time")) * 1000) - OFFSET - 4000, float(b.get("step") or 0)) for b in note.iter("bendValue")]
        self.assertAlmostEqual(max(bends, key=lambda b: b[1])[0], 995, delta=2)
        self.assertAlmostEqual(bends[-1][0], 1490, delta=2)
        self.assertAlmostEqual(bends[-1][1], 0.5, delta=0.02)

    def test_a_bend_cut_before_its_first_point(self):
        c = Combo(tab("r.1 | r.1 | r.2 r.4 7.2.4", f"{RIFF} | {RIFF} | 7.3{{be (50 2 60 4)}}.1"))
        note = next(n for t, _, _, _, n in c.notes if t == OFFSET + 4000)
        self.assertEqual([(float(b.get("time")), float(b.get("step"))) for b in note.iter("bendValue")], [(8.0, 0.5)])


@unittest.skipUnless(pipeline.RSBUILD.exists(), "RsBuild is not compiled")
class Sounds(unittest.TestCase):
    def test_each_guitar_keeps_its_sound(self):
        c = Combo(tab(f"{QUARTERS} | r.1 | {QUARTERS}", " | ".join([RIFF] * 3), other_sound=CLEAN))
        self.assertEqual(c.base_tone, "distortion")
        self.assertEqual([name for _, name in c.tones], ["clean", "distortion"])
        attacks = {n[0] for n in c.notes}
        for (t, _), first in zip(c.tones, (OFFSET + 2000, OFFSET + 4000)):
            self.assertTrue(first - 100 <= t < first, (t, first))
            self.assertNotIn(t, attacks)

    def test_a_lead_without_a_known_sound_gets_its_own_back(self):
        c = Combo(tab(f"{QUARTERS} | r.1 | {QUARTERS}", " | ".join([RIFF] * 3), lead_sound=PIANO, other_sound=CLEAN))
        self.assertEqual((c.base_tone, [name for _, name in c.tones]), ("auto", ["clean", "auto"]))

    def test_a_lead_that_says_its_sound_later_has_it_from_the_start(self):
        c = Combo(tab(f"{QUARTERS} | r.1 | {QUARTERS} | 5.2.4{{txt \"clean\"}} 5.2.4 5.2.4 5.2.4", " | ".join([RIFF] * 4), lead_sound=PIANO))
        self.assertEqual((c.base_tone, [name for _, name in c.tones]), ("clean", ["distortion", "clean"]))

    def test_the_lead_never_loses_its_tone(self):
        """The other guitar has four sounds and most of the notes."""
        other = " | ".join(f'3.6.8{{txt "{t}"}} ' + " ".join(["3.6.8"] * 7) for t in ("clean", "dist.", "overdrive", "fuzz"))
        c = Combo(tab(f"5.2.4 r.4 r.2 | r.1 | r.1 | r.1 | 5.2.1", other + " | r.1", lead_sound=PIANO))
        self.assertEqual(c.base_tone, "auto")
        self.assertEqual(c.tones[-1][1], "auto")
        self.assertEqual(len({name for _, name in c.tones}), 4)

    def test_no_more_than_four_tones(self):
        lead = " | ".join(f'5.2.4{{txt "{t}"}} 5.2.4 5.2.4 5.2.4' for t in ("clean", "dist.", "overdrive")) + " | r.1 | r.1"
        other = " | ".join([RIFF] * 3 + [f'3.6.4{{txt "{t}"}} 3.6.4 3.6.4 3.6.4' for t in ("fuzz", "acoustic")])
        c = Combo(tab(lead, other))
        self.assertLessEqual(len({name for _, name in c.tones} | {c.base_tone}), 4)
        self.assertGreaterEqual(len({name for _, name in c.tones} | {c.base_tone}), 3)


@unittest.skipUnless(pipeline.RSBUILD.exists(), "RsBuild is not compiled")
class Tunings(unittest.TestCase):
    """The two guitars tuned differently: every note must sound as in the tab."""

    def check(self, c: Combo):
        written = {(t, p) for k in (0, 1) for t, _, p in c.written(k)}
        self.assertEqual([n for n in c.pitches() if n not in written], [], "notes that are not in the tab")
        self.assertEqual([(t, p) for t, _, p in c.written(0) if (t, p) not in set(c.pitches())], [], "lead notes missing")

    def test_drop_d_riff_under_a_standard_lead(self):
        """Much of the riff needs the low D, and the lead plays the same with it."""
        riff = "(0.6 0.5 0.4).4 0.6.4 (3.6 3.5 3.4).4 0.6.4"
        c = Combo(tab(f"{QUARTERS} | r.1 | {QUARTERS}", " | ".join([riff] * 3), other_tuning=DROP_D))
        self.check(c)
        self.assertEqual(c.tuning, [-2, 0, 0, 0, 0, 0])
        self.assertEqual(sum(1 for t, _ in c.pitches() if 2000 <= t < 4000), 8)

    def test_the_lead_is_not_moved_for_a_few_notes(self):
        lead, few = "0.6.4 3.6.4 5.6.4 3.6.4", "0.6.4 5.5.4 5.5.4 5.5.4 5.5.4 5.5.4 5.5.4 5.5.4"
        c = Combo(tab(f"{lead} | r.1 | r.1 | {lead}", f"r.1 | {few.replace('.4 5.5.4 5.5.4 5.5.4 5.5.4', '.4 5.5.4 5.5.4 5.5.4 | 5.5.4', 1)} | r.1", other_tuning=DROP_D))
        self.check(c)
        self.assertEqual(c.tuning, [0] * 6)
        self.assertIn("1 note left out", c.report)
        self.assertEqual(sum(1 for t, _ in c.pitches() if 2000 <= t < 6000), 7)

    def test_a_riff_that_loses_too_much_is_not_played(self):
        """The low D is out of reach, and in Drop D the whole lead would move."""
        lead = "0.6.4 3.6.4 5.6.4 3.6.4"
        with self.assertRaises(PipelineError):
            Combo(tab(f"{lead} | r.1", f"{RIFF} | 0.6.4 0.6.4 5.6.4 0.6.4", other_tuning=DROP_D))

    def test_standard_riff_under_a_drop_d_lead(self):
        c = Combo(tab(f"0.6.4 0.6.4 0.6.4 0.6.4 | r.1 | {QUARTERS}", " | ".join(["(3.6 5.5 5.4).4 (0.6 2.5 2.4).4 3.6.4 0.6.4"] * 3),
                      lead_tuning=DROP_D))
        self.check(c)
        self.assertEqual(c.tuning, [-2, 0, 0, 0, 0, 0])

    def test_half_a_step_apart(self):
        c = Combo(tab(f"{QUARTERS} | r.1", f"{RIFF} | 3.6.4 (3.6 5.5 5.4).4 (1.5 3.4 3.3).4 5.6.4", other_tuning=E_FLAT))
        self.check(c)
        self.assertEqual(c.tuning, [0] * 6)
        self.assertNotIn("left out", c.report)

    def test_capo(self):
        chord = "(3.6 2.5 0.4 0.3 0.2 3.1).4"
        for capos in ((0, 2), (2, 0), (2, 2), (3, 1)):
            c = Combo(tab(f"{QUARTERS} | r.1", f"{RIFF} | {chord} {chord} 5.4.4 7.4.4", lead_capo=capos[0], other_capo=capos[1]))
            self.check(c)
            self.assertEqual(c.capo, capos[0])
            self.assertTrue(all(f == 0 or f > c.capo for _, _, f, _, _ in c.notes), capos)
            self.assertGreaterEqual(sum(1 for t, _ in c.pitches() if t == 2000), 5)

    def test_same_tuning_moves_nothing(self):
        c = Combo(tab(f"{QUARTERS} | r.1", f"{RIFF} | {RIFF}", lead_tuning=DROP_D, other_tuning=DROP_D))
        self.check(c)
        self.assertNotIn("tuned differently", c.report)

    def test_a_seventh_string_moves_nothing(self):
        """The same strings have other numbers on a 7-string guitar."""
        riff = "3.6.4 5.6.4 7.6.4 (5.6 7.5 7.4).4"
        c = Combo(tab("0.7.4 0.7.4 0.7.4 0.7.4 | r.1", f"{riff} | {riff}", lead_tuning=E_STANDARD + " b1"))
        self.check(c)
        self.assertEqual([(s, f) for t, s, f, _, _ in c.notes if t >= OFFSET + 2000],
                         [(1, 3), (1, 5), (1, 7), (1, 5), (2, 7), (3, 7)])

    def test_linked_notes_stay_on_one_string(self):
        hammered = "0.5{h}.4 3.5{h}.4 0.5.4 3.6.4"
        c = Combo(tab(f"0.6.4 3.6.4 0.6.4 3.6.4 | r.1", f"{RIFF} | {hammered}", other_tuning=E_FLAT))
        self.check(c)
        notes = [(s, f, n.get("hammerOn"), n.get("pullOff")) for t, s, f, _, n in c.notes if t >= OFFSET + 2000]
        self.assertEqual(notes[:3], [(0, 4, None, None), (0, 7, "1", None), (0, 4, None, "1")])
        c = Combo(tab(f"0.6.4 3.6.4 0.6.4 3.6.4 | r.1", f"{RIFF} | 1.5{{sl}}.4 5.5.4 3.6.4 3.6.4", other_tuning=E_FLAT))
        slide, end = [(s, f, n.get("slideTo")) for t, s, f, _, n in c.notes if t >= OFFSET + 2000][:2]
        self.assertEqual((slide[0], int(slide[2])), end[:2])

    def test_linked_notes_out_of_a_repeat(self):
        """The hammer-on goes on after the repeat only in its last pass."""
        lead = f"\\ro {QUARTERS} | \\rc 2 r.1 | r.1 | {QUARTERS}"
        other = f"\\ro {RIFF} | \\rc 2 5.6.4 5.6.4 1.5{{h}}.4 3.5{{h}}.4 | 0.5.4 5.6.4 5.6.4 5.6.4 | {RIFF}"
        c = Combo(tab(lead, other, other_tuning=E_FLAT))
        self.check(c)
        end = [(s, f, n.get("pullOff")) for t, s, f, _, n in c.notes if OFFSET + 7000 <= t <= OFFSET + 8000]
        self.assertEqual(end, [(0, 5, None), (0, 7, None), (0, 4, "1")])

    def test_chords_slide_to_where_the_next_one_is(self):
        slides = {"(5.6{sl} 7.5{sl} 7.4{sl}).4 (3.6 5.5 5.4).4 (1.5{sl} 3.4{sl} 3.3{sl}).4 (3.5 5.4 5.3).4": dict(lead_capo=2),
                  "(12.6{sl} 11.5{sl} 9.4{sl}).4 (7.6 6.5 4.4).4 5.6.4 5.6.4": dict(lead_tuning=DROP_D)}
        for riff, options in slides.items():
            c = Combo(tab(f"{QUARTERS} | r.1", f"{RIFF} | {riff}", other_tuning=E_FLAT, **options))
            self.check(c)
            check_links(self, c, riff)

    def test_a_tied_note_does_not_ring_over_another(self):
        c = Combo(tab(f"{QUARTERS} | r.1", f"{RIFF} | 3.6.4 (-.6 0.5).4 (-.6 -.5 2.4).4 5.4.4", lead_tuning=DROP_D, other_tuning=E_FLAT))
        self.check(c)
        check_links(self, c, "tie")

    def test_a_hammer_on_whose_first_note_was_lost(self):
        lost = "5.5.8 5.5.8 5.5.8 5.6.8 0.6{h}.8 3.6.8 5.5.8 5.5.8"         # the low D is not on the lead's strings
        between = "1.5{h}.4 0.4.4 3.5.4 5.6.4"                               # another note took its string
        lead = "0.6.4 3.6.4 5.6.4 3.6.4"
        for riff, tuning in ((lost, DROP_D), (between, E_FLAT)):
            for before, order in ((lead, "{0} | {1} | {1}"), ("r.1", "{1} | {1} | {0}")):
                bars = [lead, "r.1", "r.1"] if before == lead else ["r.1", "r.1", lead]
                c = Combo(tab(" | ".join(bars), order.format(RIFF, riff), other_tuning=tuning))
                self.check(c)
                check_links(self, c, riff)

    def test_dead_notes_are_not_behind_the_capo(self):
        c = Combo(tab(f"{QUARTERS} | r.1", f"{RIFF} | 2.6{{x}}.4 5.5.4 5.5.4 5.5.4", lead_capo=4))
        self.assertTrue(all(f == 0 or f > 4 for _, _, f, _, _ in c.notes))

    def test_a_bass_is_not_a_second_guitar(self):
        with self.assertRaises(PipelineError) as e:
            Combo(tab(f"{QUARTERS} | r.1", "3.4.4 3.4.4 3.4.4 3.4.4 | 3.4.4 3.4.4 3.4.4 3.4.4", other_tuning="g2 d2 a1 e1"))
        self.assertIn("needs two guitar tracks", e.exception.detail)

    def test_a_track_written_in_another_key(self):
        """The recording sounds a semitone above the other track only: its notes go up by it."""
        text = tab(f"{QUARTERS} | r.1", f"{RIFF} | {RIFF}")
        starts = [OFFSET, OFFSET + 2000, OFFSET + 4000]
        c = Combo(text, {"bar_times_ms": starts, "bar_ends_ms": starts[1:], "key_shift": 0, "track_key_shifts": {"1": 1}})
        self.assertEqual([p for t, p in c.pitches() if t < 2000], [64] * 4)
        self.assertEqual([p for t, p in c.pitches() if t >= 2000], [44] * 4)


@unittest.skipUnless(pipeline.RSBUILD.exists(), "RsBuild is not compiled")
class RandomTabs(unittest.TestCase):
    """What must hold for any tab, checked against RsBuild's timeline (which knows nothing about the Combo)."""

    def bars(self, rng: random.Random, rests: float, chords: float) -> str:
        bars = []
        for _ in range(12):
            if rng.random() < rests:
                bars.append("r.1")
                continue
            beats, left = [], 16
            while left:
                size = rng.choice([s for s in (1, 2, 4, 8) if s <= left])
                left -= size
                if rng.random() < rests / 2:
                    beats.append(f"r.{16 // size}")
                elif rng.random() < chords:
                    low, fret = rng.choice((6, 5, 4)), rng.randint(0, 9)
                    beats.append(f"({fret}.{low} {fret + 2}.{low - 1} {fret + 2}.{low - 2}).{16 // size}")
                else:
                    beats.append(f"{rng.randint(0, 15)}.{rng.randint(1, 6)}.{16 // size}")
            bars.append(" ".join(beats))
        return " | ".join(bars)

    def one(self, seed: int):
        rng = random.Random(seed)
        tempo = rng.choice((60, 90, 120, 180))
        text = tab(self.bars(rng, 0.5, 0.2), self.bars(rng, 0.1, 0.5), rng.choice((E_STANDARD, DROP_D, E_FLAT)),
                   rng.choice((E_STANDARD, DROP_D, E_FLAT)), rng.choice((DISTORTION, OVERDRIVE)), rng.choice((CLEAN, DISTORTION)),
                   tempo)
        try:
            c = Combo(text)
        except PipelineError as e:
            self.assertIn("No Combo", e.detail)
            return None
        near = lambda a, b: abs(a - b) <= 1             # both round to the millisecond
        self.check(seed, c, near)
        return len(c.notes)

    def check(self, seed, c, near):
        lead, other = c.written(0), c.written(1)
        starts = sorted({t for t, _, _ in lead})
        ends = sorted((t + d) for t, d, _ in lead)
        got = c.pitches()
        in_lead = lambda t: any(near(t, s) for s in starts)
        for t, p in got:
            self.assertTrue(any(near(t, a) and p == b for a, _, b in (lead if in_lead(t) else other)), f"seed {seed}: {t} ms, pitch {p} is not in the tab")
        for t, _, p in lead:
            self.assertTrue(any(near(t, a) and p == b for a, b in got), f"seed {seed}: lead note at {t} ms missing")
        frets = lambda t: [f for a, _, f, _, _ in c.notes if a - OFFSET == t and f > 0]
        attacked = c.times()
        for t, s, f, sustain, _ in c.notes:
            t -= OFFSET
            if in_lead(t):
                continue
            before = max((s for s in attacked if s < t and in_lead(s)), default=None)
            after = min((s for s in attacked if s > t and in_lead(s)), default=None)
            silent = max((e for e in ends if e <= t + 1), default=0)
            self.assertFalse(any(a < t - 1 and a + d > t + 1 for a, d, _ in lead), f"seed {seed}: over the lead at {t} ms")
            for there in (before, after):
                if there is not None:
                    self.assertGreaterEqual(abs(there - t), HAND_MOVE - 1, f"seed {seed}: {t} ms, from or to {there} ms")
            # The hand: from the lead's last fretted note, and to its next one, whatever open strings are in between
            for there in (max((s for s in attacked if s < t and in_lead(s) and frets(s)), default=None),
                          min((s for s in attacked if s > t and in_lead(s) and frets(s)), default=None)):
                if there is not None and frets(t):
                    self.assertGreaterEqual(abs(there - t), travel(frets(t) + frets(there)) - 1, f"seed {seed}: {t} ms, from or to {there} ms")
            if after is not None:
                self.assertGreaterEqual(after - silent, MIN_REST - 2, f"seed {seed}: {t} ms, in a short rest")
                self.assertLessEqual(t + sustain, after + 1, f"seed {seed}: sounds over the lead at {after} ms")
        # And every long rest is filled with all the other guitar plays far enough from the lead
        if "left out" not in c.report:
            edges = [(0, starts[0])] + [(max(t + d for t, d, _ in lead if t < b), b) for b in starts[1:]]
            for a, b in edges:
                previous = max((s for s in starts if s < b), default=-10**6)
                inside = [(t, p) for t, _, p in other if max(a, previous + 850) + 1 < t < b - 850]
                attacks = sorted({t for t, _ in inside})
                if b - a >= MIN_REST + 2 and len(attacks) >= 4 and attacks[-1] - attacks[0] >= 1000:
                    for t, p in inside:
                        self.assertTrue(any(near(t, x) and p == y for x, y in got), f"seed {seed}: rest not filled at {t} ms")

    def played(self, rng: random.Random, rests: float) -> str:
        """Bars with ties, hammer-ons, pull-offs, slides, dead notes and chords."""
        bars, last = [], {}
        for _ in range(8):
            if rng.random() < rests:
                bars.append("r.1")
                last = {}
                continue
            beats = []
            for _ in range(8):
                kind = rng.random()
                if kind < 0.1:
                    beats.append("r.8")
                    last = {}
                elif kind < 0.35:
                    low, fret = rng.choice((6, 5, 4)), rng.randint(0, 9)
                    shape = [(low, fret), (low - 1, fret + 2), (low - 2, fret + 2)]
                    slide = "{sl}" if fret and rng.random() < 0.4 else ""
                    beats.append("(" + " ".join(f"{f}.{s}{slide}" for s, f in shape) + ").8")
                    last = dict(shape)
                elif kind < 0.5 and last:
                    beats.append("(" + " ".join(f"-.{s}" for s in last) + ").8")
                else:
                    string = rng.choice([*last] or [1, 2, 3, 4, 5, 6]) if rng.random() < 0.6 else rng.randint(1, 6)
                    fret = rng.randint(0, 12)
                    beats.append(f"{fret}.{string}{rng.choice(['', '', '{h}', '{h}', '{sl}' if fret else '', '{x}'])}.8")
                    last = {string: fret}
            bars.append(" ".join(beats))
        return " | ".join(bars)

    def technique(self, seed: int):
        rng = random.Random(seed)
        tunings = (E_STANDARD, DROP_D, E_FLAT, "d4 a3 f3 c3 g2 d2")
        try:
            c = Combo(tab(self.played(rng, 0.5), self.played(rng, 0.1), rng.choice(tunings), rng.choice(tunings), tempo=rng.choice((70, 100, 140)),
                          lead_capo=rng.choice((0, 0, 0, 2, 3)), other_capo=rng.choice((0, 0, 0, 2))))
        except PipelineError as e:
            self.assertIn("No Combo", e.detail)
            return 0
        check_links(self, c, f"seed {seed}")
        self.assertTrue(all(f == 0 or c.capo < f <= 24 for _, _, f, _, _ in c.notes), f"seed {seed}")
        self.assertEqual(len({n[:2] for n in c.notes}), len(c.notes), f"seed {seed}: two notes on a string")
        return len(c.notes)

    def test_techniques(self):
        with ThreadPoolExecutor(6) as pool:
            made = [n for n in pool.map(self.technique, range(1000, 1060)) if n]
        self.assertGreater(len(made), 35)

    def test_many(self):
        with ThreadPoolExecutor(6) as pool:
            made = [n for n in pool.map(self.one, range(60)) if n]
        self.assertGreater(len(made), 35)


@unittest.skipUnless(pipeline.RSBUILD.exists(), "RsBuild is not compiled")
class Chords(unittest.TestCase):
    """What the Combo relies on and the other arrangements share: fingerings and capo."""

    def shapes(self, chords: list[str], capo=0) -> dict[str, list[tuple[int, int]]]:
        """(fret, finger) of each string, low to high, of each chord."""
        with tempfile.TemporaryDirectory() as folder:
            path, xml = Path(folder) / "tab.tex", Path(folder) / "lead.xml"
            path.write_text(tab(" | ".join(f"({c}).1" for c in chords), " | ".join(["r.1"] * len(chords)), lead_capo=capo), encoding="utf-8")
            pipeline.rsbuild("xml", str(path), "0", str(OFFSET), "600000", str(xml))
            templates = list(ET.parse(xml).getroot().iter("chordTemplate"))
        return {c: [(int(t.get(f"fret{s}") or -1), int(t.get(f"finger{s}") or -1)) for s in range(6)] for c, t in zip(chords, templates)}

    def test_a_finger_only_holds_what_it_can(self):
        a7, b7, d_fsharp, g_barre = "0.5 2.4 0.3 2.2 0.1", "2.5 1.4 2.3 0.2 2.1", "2.6 0.4 2.3 3.2 2.1", "5.6 4.5 2.4 2.3 5.2 5.1"
        for chord, shape in self.shapes([a7, b7, d_fsharp, g_barre]).items():
            used = {}
            for s, (fret, finger) in enumerate(shape):
                if fret > 0:
                    self.assertTrue(1 <= finger <= 4, (chord, shape))
                    used.setdefault(finger, []).append(s)
            for finger, strings in used.items():
                fret = shape[strings[0]][0]
                self.assertEqual({shape[s][0] for s in strings}, {fret}, (chord, shape))
                self.assertTrue(all(shape[s][0] == -1 or shape[s][0] >= fret for s in range(strings[0], strings[-1])), (chord, shape))
            order = [shape[used[f][0]][0] for f in sorted(used)]
            self.assertEqual(order, sorted(order), (chord, shape))

    def test_usual_fingerings(self):
        got = self.shapes(["3.6 5.5 5.4", "0.6 2.5 2.4 1.3 0.2 0.1", "1.6 3.5 3.4 2.3 1.2 1.1", "3.5 2.4 0.3 1.2 0.1"])
        self.assertEqual([[finger for _, finger in shape] for shape in got.values()],
                         [[1, 3, 4, -1, -1, -1], [-1, 2, 3, 1, -1, -1], [1, 3, 4, 2, 1, 1], [-1, 3, 2, -1, 1, -1]])

    def test_frets_count_from_the_nut_with_a_capo(self):
        shape = next(iter(self.shapes(["3.5 2.4 0.3 1.2 0.1"], capo=3).values()))
        self.assertEqual([fret for fret, _ in shape], [-1, 6, 5, 0, 4, 0])

    def test_no_fret_past_the_neck_with_a_capo(self):
        with tempfile.TemporaryDirectory() as folder:
            path, xml = Path(folder) / "tab.tex", Path(folder) / "lead.xml"
            path.write_text(tab("22.1.4 24.1.4 20.1.4 5.1.4", "r.1", lead_capo=4), encoding="utf-8")
            report = pipeline.rsbuild("xml", str(path), "0", str(OFFSET), "600000", str(xml))
            self.assertEqual([int(n.get("fret")) for n in ET.parse(xml).getroot().iter("note")], [24, 9])
            self.assertIn("2 notes left out: with the capo they are above fret 24", report)

    def test_every_guitar_that_could_fill(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "tab.tex"
            path.write_text(tab(f"{QUARTERS} | r.1 | r.1 | {QUARTERS}", f"{RIFF} | {RIFF} | r.1 | {RIFF}"), encoding="utf-8")
            self.assertEqual(pipeline.combo_fills(path, 0), {1: 2000})
            self.assertEqual(pipeline.combo_fills(path, 1), {})


GUITAR = {"strings": 6, "is_percussion": False, "program": 30, "tone_categories": ["distortion"]}


def track(index: int, name: str, bars: int, **kw) -> dict:
    return {**GUITAR, "index": index, "name": name, "bars_with_notes": bars, **kw}


class Options(unittest.TestCase):
    INFO = {"bars": 100, "tracks": [
        track(0, "Vocals", 80), track(1, "Lead Guitar", 60), track(2, "Rhythm Guitar", 70), track(3, "Guitar 3", 90),
        track(4, "Bass", 95, strings=4, program=33), track(5, "Drums", 99, strings=0, is_percussion=True)]}

    def test_which_guitar_fills(self):
        choose = lambda lead, rhythm, wanted=None, fills={}: pipeline.choose_combo(self.INFO, lead, rhythm, wanted, fills)
        self.assertEqual(choose(1, 2, None, {2: 9000, 3: 10000}), 2)        # nearly as much: the Rhythm arrangement's
        self.assertEqual(choose(1, 2, None, {2: 2000, 3: 10000}), 3)        # the one that fills the most
        self.assertEqual(choose(1, None, None, {2: 2000, 3: 10000}), 3)
        self.assertEqual(choose(1, 2, None, {0: 90000, 2: 2000}), 2)        # no voices written on six strings
        self.assertEqual(choose(1, 0, None, {0: 90000, 2: 2000}), 0)        # unless it was chosen as Rhythm
        self.assertIsNone(choose(1, 2, None, {}))
        self.assertEqual(choose(1, 3, 2), 2)                                # the one asked for
        for wanted in (1, 4, 5, 9, -1):
            with self.assertRaises(PipelineError):
                choose(1, 3, wanted)
        for lead, wanted in ((4, None), (4, 1), (9, None)):                 # the lead is a bass, or no track at all
            with self.assertRaises(PipelineError):
                choose(lead, 3, wanted, {})

    def test_command_line(self):
        def options(*args):
            with mock.patch.object(pipeline, "build_song") as build, contextlib.redirect_stdout(io.StringIO()):
                cli.main(["build", "--audio", "a.mp3", "--tab", "t.gp", *args])
            return build.call_args.args[0]
        self.assertEqual([(o.combo, o.combo_with) for o in (options(), options("--combo"), options("--combo", "0"), options("--combo", "2"))],
                         [(False, None), (True, None), (True, 0), (True, 2)])

    def test_tones_of_both_guitars(self):
        library = [{"File": f"{song[0]}_{d}.json".replace(" ", ""), "Song": song, "Arrangement": "Lead", "Name": d, "Descriptors": d}
                   for song, sounds in (("Band - Song", ("Distortion", "Overdrive")), ("Cover - Other", ("Clean", "Distortion")),
                                        ("Zed - Last", ("Clean", "Distortion", "Fuzz")))
                   for d in sounds]
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(pipeline, "TONES_DIR", Path(folder)):
            def tones(lead, other, lead_tones={}, lead_tone="B_Distortion.json", other_tones={}, artist="Band", title="Song"):
                got = pipeline.combo_tones({"tone_categories": lead}, {"tone_categories": other}, {c: Path(p) for c, p in lead_tones.items()},
                                           Path(lead_tone) if lead_tone else None, {c: Path(p) for c, p in other_tones.items()}, artist, title)
                return {c: p.name for c, (p, _) in got.items()}
            self.assertEqual(tones(["distortion"], ["clean"]), {})                      # no library
            (Path(folder) / "index.json").write_text(json.dumps(library), encoding="utf-8")
            # The lead keeps its own tone; the other guitar's is of the same song if it has something like it
            self.assertEqual(tones(["distortion"], ["clean"]), {"distortion": "B_Distortion.json", "clean": "B_Overdrive.json"})
            self.assertEqual(tones(["distortion"], ["clean"], lead_tone="C_Distortion.json"), {"distortion": "C_Distortion.json", "clean": "C_Clean.json"})
            self.assertEqual(tones(["distortion"], ["clean"], lead_tone=None, artist=None),
                             {"distortion": "lead_default.json", "clean": "C_Clean.json"})
            self.assertEqual(tones(["distortion", "clean"], ["fuzz", "clean"], {"distortion": "x.json", "clean": "y.json"}, artist=None),
                             {"distortion": "x.json", "clean": "y.json", "fuzz": "Z_Fuzz.json"})
            self.assertEqual(tones(["distortion"], ["clean"], other_tones={"clean": "z.json"}), {"distortion": "B_Distortion.json", "clean": "z.json"})
            self.assertEqual(tones(["auto"], ["clean"], artist=None, lead_tone=None), {"auto": "lead_default.json", "clean": "C_Clean.json"})
            # The same sound: one tone for everything
            self.assertEqual(tones(["distortion"], ["distortion"]), {})
            self.assertEqual(tones(["distortion"], ["auto"]), {})


@unittest.skipUnless(pipeline.RSBUILD.exists(), "RsBuild is not compiled")
class Build(unittest.TestCase):
    """build_song with everything but the audio, the alignment and the packaging."""

    TAB = tab(f"{QUARTERS} | r.1 | {QUARTERS}", " | ".join([RIFF] * 3), other_sound=CLEAN)

    def build(self, folder: Path, text: str, log="", made=("lead", "rhythm", "combo"), **options):
        """Returns the result, RsBuild's arguments and the lines shown."""
        (folder / "tab.tex").write_text(text, encoding="utf-8")
        (folder / "song.mp3").write_bytes(b"")
        pkg, real, calls, lines = folder / "build" / "song" / "pkg", pipeline.rsbuild, [], []

        def rsbuild(*args, **kw):
            if args[0] != "build":
                return real(*args, **kw)
            calls.append(dict(zip(args[1::2], args[2::2])))
            if not made:
                raise PipelineError("RsBuild build failed")
            pkg.mkdir(exist_ok=True)
            for kind in made:
                (pkg / f"arr_{kind}_RS2.xml").write_text("<song><levels/></song>", encoding="utf-8")
            return f"{log}\nPSARC:    {pkg / 'song.psarc'}\n"

        def align(timeline, _wav, _out):
            starts = json.loads(Path(timeline).read_text(encoding="utf-8"))["bar_starts_ms"]
            return {"bar_times_ms": starts, "tempo_ratio_median": 1.0, "mean_abs_offset_ms": 0, "suspicious_bars": [],
                    "method": "hybrid", "chroma_match": 1}

        with (mock.patch.object(pipeline, "ROOT", folder), mock.patch.object(pipeline, "TONES_DIR", folder / "tones"),
              mock.patch.object(pipeline, "rsbuild", rsbuild), mock.patch.object(pipeline, "ensure_wem_encoder"),
              mock.patch("cdlc.audio.to_wav", lambda _in, out, **_kw: out), mock.patch("cdlc.align.align_hybrid", align)):
            result = pipeline.build_song(
                pipeline.BuildOptions(audio=folder / "song.mp3", tab=folder / "tab.tex", name="song", lookup=False, deploy=False, **options),
                lambda _n, text: lines.append(text), lines.append)
        return result, calls[0], lines

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        (self.folder / "tones").mkdir()
        (self.folder / "tones" / "index.json").write_text(json.dumps([
            {"File": f"{d}.json", "Song": "Nobody - Test", "Arrangement": "Lead", "Name": d, "Descriptors": d} for d in ("Clean", "Distortion")]),
            encoding="utf-8")

    def test_only_when_asked(self):
        result, args, _ = self.build(self.folder, self.TAB)
        self.assertFalse([a for a in args if "combo" in a])
        self.assertNotIn("Combo", result.tracks + result.tone)

    def test_with_a_combo(self):
        result, args, _ = self.build(self.folder, self.TAB, combo=True)
        self.assertEqual((args["--lead"], args["--combo"]), ("0", "1"))
        tones = dict(e.split("=") for e in args["--tones-combo"].split("|"))
        self.assertEqual({c: Path(p).name for c, p in tones.items()}, {"distortion": "Distortion.json", "clean": "Clean.json"})
        self.assertIn("Combo = Lead with Other in its rests", result.tracks)
        self.assertIn("Combo, clean", result.tone)
        self.assertEqual(result.warnings, ["The tab has no drums: fine alignment may be less accurate."])

    def test_one_tone_for_everything(self):
        _, args, _ = self.build(self.folder, self.TAB, combo=True, tone="clean")
        self.assertIn("--combo", args)
        self.assertNotIn("--tones-combo", args)

    def test_nothing_to_fill(self):
        full = tab(" | ".join([QUARTERS] * 3), " | ".join([RIFF] * 3))
        result, args, lines = self.build(self.folder, full, combo=True)
        self.assertNotIn("--combo", args)
        self.assertEqual(len([w for w in result.warnings if "Combo left out" in w]), 1)
        self.assertEqual(len([line for line in lines if "Combo left out" in line]), 1)
        # Asked for by number: RsBuild has the last word
        result, args, _ = self.build(self.folder, full, combo=True, combo_with=1, log="WARNING: Combo left out: nothing")
        self.assertEqual(args["--combo"], "1")
        self.assertIn("Combo left out: nothing", result.warnings)
        self.assertNotIn("Combo", result.tracks + result.tone)

    def test_arrangements_of_an_earlier_build(self):
        pkg = self.folder / "build" / "song" / "pkg"
        left = lambda: sorted(f.name.split("_")[1] for f in pkg.glob("arr_*"))
        self.build(self.folder, self.TAB, combo=True)
        self.assertEqual(left(), ["combo", "lead", "rhythm"])
        with self.assertRaises(PipelineError):                  # a failed build leaves the song as it was
            self.build(self.folder, self.TAB, made=())
        self.assertEqual(left(), ["combo", "lead", "rhythm"])
        self.build(self.folder, self.TAB, made=("lead", "rhythm"))
        self.assertEqual(left(), ["lead", "rhythm"])

    def test_high_notes_are_reported_once(self):
        xml = '<song><levels><level><notes>{}</notes><chords/></level></levels></song>'
        note = '<note time="1.0" fret="{}"/>'.format
        (self.folder / "arr_lead_RS2.xml").write_text(xml.format(note(23)), encoding="utf-8")
        (self.folder / "arr_combo_RS2.xml").write_text(xml.format(note(23)), encoding="utf-8")
        self.assertEqual([line.split(":")[0] for line in pipeline.high_fret_notes(self.folder, [0.0])], ["Lead"])
        (self.folder / "arr_combo_RS2.xml").write_text(xml.format(note(23) + note(24)), encoding="utf-8")
        self.assertEqual([line.split(":")[0] for line in pipeline.high_fret_notes(self.folder, [0.0])], ["Lead", "Combo"])


if __name__ == "__main__":
    unittest.main()
