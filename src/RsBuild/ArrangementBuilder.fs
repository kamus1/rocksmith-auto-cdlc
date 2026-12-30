module RsBuild.ArrangementBuilder

open System
open System.Collections.Generic
open AlphaTab.Model
open Rocksmith2014.XML

/// Start times (ms) of each bar in playback order, plus the end of the last one (length = bars + 1).
type BarTimes = float[]

/// Bar starts from the tab's written tempo, shifted by offsetMs.
let barTimesFromTempo (score: Score) (order: int list) (offsetMs: float) : BarTimes =
    let mutable tempo = 120.0
    let mutable t = offsetMs
    [| yield t
       for i in order do
           let mb = score.MasterBars[i]
           for a in mb.TempoAutomations do tempo <- a.Value
           t <- t + mb.CalculateDuration(false) / 960.0 * 60000.0 / tempo
           yield t |]

let private standardMidi = [| 40; 45; 50; 55; 59; 64 |]
let private bassStandardMidi = [| 28; 33; 38; 43 |]

/// Tuning offsets in semitones relative to E standard (low string first).
/// A 4-string (bass) track is played on the guitar's 4 low strings, one octave up.
let tuningOffsets (staff: Staff) =
    let t = staff.StringTuning.Tunings |> Seq.map int |> Seq.rev |> Seq.toArray
    let reference = if t.Length = 4 then bassStandardMidi else standardMidi
    Array.init 6 (fun i -> if i < t.Length && i < reference.Length then int16 (t[i] - reference[i]) else 0s)

let private pcNames = [| "C"; "C#"; "D"; "Eb"; "E"; "F"; "F#"; "G"; "Ab"; "A"; "Bb"; "B" |]

/// Suffix by the intervals over the root (relative pitch classes).
let private chordSuffixes =
    [ set [ 0; 7 ], "5"
      set [ 0; 4; 7 ], ""
      set [ 0; 3; 7 ], "m"
      set [ 0; 4; 7; 10 ], "7"
      set [ 0; 3; 7; 10 ], "m7"
      set [ 0; 4; 7; 11 ], "maj7"
      set [ 0; 2; 7 ], "sus2"
      set [ 0; 5; 7 ], "sus4"
      set [ 0; 3; 6 ], "dim"
      set [ 0; 4; 8 ], "aug"
      set [ 0; 2; 4; 7 ], "add9"
      set [ 0; 7; 10 ], "7"
      set [ 0; 4; 10 ], "7" ]
    |> Map.ofList

/// Chord name from the MIDI pitch of each note (low string first).
/// The lowest note is tried as the root and, if it does not fit, the others (inversions, e.g. "C/G").
let chordName (pitches: int list) =
    match pitches with
    | [] -> ""
    | _ ->
        let bass = List.min pitches % 12
        let pcs = pitches |> List.map (fun p -> p % 12) |> Set.ofList
        // Two pitch classes: only named if it is a power chord (fifth)
        if pcs.Count = 1 then ""
        elif pcs.Count = 2 && not (pcs.Contains((bass + 7) % 12)) then ""
        else
            let tryRoot r =
                let rel = pcs |> Set.map (fun pc -> (pc - r + 12) % 12)
                chordSuffixes.TryFind rel |> Option.map (fun suffix -> pcNames[r] + suffix)
            match tryRoot bass with
            | Some n -> n
            | None ->
                pcs
                |> Seq.tryPick (fun r -> tryRoot r |> Option.map (fun n -> $"{n}/{pcNames[bass]}"))
                |> Option.defaultValue ""

/// One finger can hold two strings at the same fret if no string between them has to sound lower.
let private sameFinger (frets: sbyte[]) (a: int) (b: int) =
    frets[a] = frets[b] && Seq.forall (fun s -> frets[s] < 0y || frets[s] >= frets[a]) (seq { min a b + 1 .. max a b - 1 })

/// Strings each finger holds in a chord, from the lowest fret up: one string per finger or, when there are more
/// than four, with barres (the lowest ones first). More than four groups: a hand cannot play it.
let fingerGroups (frets: sbyte[]) : int list list =
    let rec barres (doneFrets: int list list) (left: int list list) =
        match left with
        | [] -> List.rev doneFrets
        | _ when doneFrets.Length + left.Length <= 4 -> List.rev doneFrets @ left
        | (s :: _) :: _ ->
            let here, higher = left |> List.partition (fun g -> frets[g.Head] = frets[s])
            let joined =
                here |> List.fold (fun acc g ->
                    match acc with
                    | cur :: rest when sameFinger frets (List.last cur) g.Head -> (cur @ g) :: rest
                    | _ -> g :: acc) []
            barres (joined @ doneFrets) higher
        | _ -> left
    [ 0 .. frets.Length - 1 ] |> List.filter (fun s -> frets[s] > 0y) |> List.sortBy (fun s -> frets[s], s) |> List.map List.singleton
    |> barres []

/// Fingering by distance: lowest fret = finger 1 (barre if repeated), the rest by their distance to it.
/// If two strings share a distance > 0, consecutive fingers are used (power chord 1-3-4).
let private fingersByDistance (frets: sbyte[]) =
    let fingers = Array.create frets.Length -1y
    let fretted = frets |> Array.indexed |> Array.filter (fun (_, f) -> f > 0y)
    if fretted.Length > 0 then
        let minFret = fretted |> Array.map snd |> Array.min
        let mutable used = Set.empty
        for (i, f) in fretted |> Array.sortBy (fun (i, f) -> f, i) do
            let d = int (f - minFret)
            let ideal = if d = 0 then 1 else min 4 (d + 1)
            let finger =
                if d = 0 then 1
                elif used.Contains ideal && ideal < 4 then ideal + 1
                else ideal
            used <- used.Add finger
            fingers[i] <- sbyte finger
    fingers

/// Fingering of a chord: by distance or, when that asks a finger to hold strings it cannot (an open one between
/// them, two frets), one finger for each group of fingerGroups.
let chordFingers (frets: sbyte[]) =
    let simple = fingersByDistance frets
    let possible =
        [ 0 .. frets.Length - 1 ] |> List.filter (fun s -> simple[s] > 0y) |> List.groupBy (fun s -> simple[s])
        |> List.forall (fun (_, strings) -> strings |> List.pairwise |> List.forall (fun (a, b) -> sameFinger frets a b))
    let groups = fingerGroups frets
    if possible || groups.Length > 4 then simple
    else
        let fingers = Array.create frets.Length -1y
        let lowest = frets[groups.Head.Head]
        groups |> List.indexed |> List.fold (fun previous (i, strings) ->
            let ideal = int (frets[strings.Head] - lowest) + 1
            let finger = ideal |> max (previous + 1) |> min (4 - (groups.Length - 1 - i))    // leaves one for each of the rest
            for s in strings do fingers[s] <- sbyte finger
            finger) 0
        |> ignore
        fingers

type ArrangementKind =
    | Lead
    | Rhythm
    | Bass
    /// The lead track with another guitar in its rests (Combo.fs)
    | Combo

/// Where the tab's strings go in Rocksmith (low string first). Guitar: the tab's 6 low strings as they are.
/// Bass (Rocksmith has 4 strings): the 4 consecutive tab strings closest to E standard; a note on another
/// string (low B of a 5-string, high C of a 6-string) moves to the nearest kept string at the same pitch
/// when the fret allows it, otherwise it is dropped.
/// Returns (tab string 1-based, fret → Rocksmith string 0-based and fret) and the open pitches of the
/// Rocksmith strings.
let private stringLayout (staff: Staff) (kind: ArrangementKind) =
    let t = staff.StringTuning.Tunings |> Seq.map int |> Seq.rev |> Seq.toArray
    match kind with
    | Bass when t.Length > 4 ->
        let first =
            [ 0 .. t.Length - 4 ]
            |> List.minBy (fun s -> Array.sumBy (fun i -> abs (t[s + i] - bassStandardMidi[i])) [| 0 .. 3 |])
        let place (str: int) (fret: int) =
            let s = str - 1
            if s >= first && s < first + 4 then Some(s - first, fret)
            else
                let pitch = t[s] + fret
                let target = if s < first then 0 else 3
                let f = pitch - t[first + target]
                if f >= 0 && f <= 24 then Some(target, f) else None
        place, t[first .. first + 3]
    | _ ->
        let place (str: int) (fret: int) = if str >= 1 && str <= 6 then Some(str - 1, fret) else None
        place, t

/// Strings an arrangement is written for: open-string pitches without the capo (MIDI, low string first; they name
/// the chords), offsets from E standard and capo. The key shift is already in both.
type Strings =
    { Open: int[]
      Offsets: int16[]
      Capo: int }

/// Fret where a note sounds: an open string sounds at the capo.
let soundingFret (capo: int) (fret: int) = if fret = 0 then capo else fret

/// An attacked note of the tab, on a Rocksmith string (0 = low) and fret. Rocksmith counts the frets from the nut
/// (0 = open string) and the tab from the capo.
type PlacedNote =
    { Source: AlphaTab.Model.Note
      String: int
      Fret: int
      /// What the notes tied to it add to its length (ms)
      TieMs: int
      /// It does not sound past this time (ms): another note is attacked on its string
      Until: int
      /// The note it is hammered on or pulled off from is not in the arrangement: it is picked
      Picked: bool
      /// The note it slides to is not in the arrangement, or not on its string: it does not slide
      Unslid: bool }

/// A beat with notes, at its time in the recording. Notes is empty when all of them are tied to earlier ones:
/// nothing is attacked, but the track is still sounding.
type TabEvent =
    { Time: int
      DurMs: int
      DurTicks: float
      /// Position in the tab: bar in playback order (0-based) and tick within it
      Bar: int
      Tick: float
      Notes: PlacedNote list
      /// Some note sounds, attacked or tied (false: they are all on strings Rocksmith does not have)
      Sounds: bool
      Beat: Beat
      /// Nothing of the event may sound past this time (ms)
      EndLimit: int
      /// The hand comes from another part: the anchor of the next fretted note is already here
      NewPart: bool }

/// EndLimit of an event that nothing cuts (far from the largest integer, so that adding to it is safe).
let noLimit = Int32.MaxValue / 2

let private sustainFor (ev: TabEvent) (p: PlacedNote) =
    let n = p.Source
    let hasTech =
        n.SlideOutType <> SlideOutType.None || n.HasBend || n.Vibrato <> VibratoType.None
    let dur = min (ev.DurMs + p.TieMs) (min ev.EndLimit p.Until - ev.Time)
    if (ev.DurTicks >= 960.0 || hasTech || p.TieMs > 0) && not n.IsPalmMute && not n.IsDead then
        max 0 (dur - 10)
    else 0

let private makeNote (capo: int) (ev: TabEvent) (p: PlacedNote) =
    let n, fret = p.Source, p.Fret
    let rn = Rocksmith2014.XML.Note()
    rn.Time <- ev.Time
    rn.String <- sbyte p.String
    rn.Fret <- sbyte fret
    let shift = soundingFret capo fret - int n.Fret     // ≠ 0 with a capo or when the note moved on the neck
    rn.Sustain <- sustainFor ev p
    if n.IsPalmMute then rn.IsPalmMute <- true
    if n.IsDead then rn.IsFretHandMute <- true
    if n.Accentuated <> AccentuationType.None then rn.IsAccent <- true
    if ev.Beat.TremoloPicking <> null then rn.IsTremolo <- true
    if ev.Beat.Slap then rn.IsSlap <- true
    if ev.Beat.Pop then rn.IsPluck <- true
    if n.Vibrato <> VibratoType.None then rn.Vibrato <- 80uy
    match n.HarmonicType with
    | HarmonicType.Natural -> rn.IsHarmonic <- true
    | HarmonicType.Artificial | HarmonicType.Pinch | HarmonicType.Semi -> rn.IsPinchHarmonic <- true
    | _ -> ()
    match n.HammerPullOrigin with
    | null -> ()
    | _ when p.Picked -> ()
    | o when n.Fret > o.Fret -> rn.IsHammerOn <- true
    | _ -> rn.IsPullOff <- true
    if rn.Sustain > 0 then
        match n.SlideOutType with
        | SlideOutType.Shift | SlideOutType.Legato when p.Unslid -> ()
        | SlideOutType.Shift | SlideOutType.Legato when n.SlideTarget <> null && n.SlideTarget.Fret <> n.Fret ->
            let target = int n.SlideTarget.Fret + shift
            rn.SlideTo <- sbyte (if target <= capo then 0 else min 24 target)
        | SlideOutType.OutDown -> rn.SlideUnpitchTo <- sbyte (max (capo + 1) (fret - 5))
        | SlideOutType.OutUp -> rn.SlideUnpitchTo <- sbyte (min 24 (soundingFret capo fret + 5))
        | _ -> ()
        if n.HasBend then
            // Over the whole note, also when it is cut: then it stays at the bend it has at that point
            let whole = max rn.Sustain (ev.DurMs + p.TieMs - 10)
            let points = n.BendPoints |> Seq.map (fun bp -> int (bp.Offset / 60.0 * float whole), bp.Value / 4.0) |> List.ofSeq
            let kept, cut = points |> List.partition (fun (t, _) -> t <= rn.Sustain)
            let atCut =
                match List.tryLast kept, cut with
                | Some(t0, v0), (t1, v1) :: _ -> [ rn.Sustain, v0 + (v1 - v0) * float (rn.Sustain - t0) / float (t1 - t0) ]
                // Cut before the first point: it is already at that bend
                | None, (_, v) :: _ -> [ 0, v ]
                | _ -> []
            let bends =
                kept @ atCut
                |> Seq.map (fun (t, v) -> BendValue(ev.Time + t, float32 v))
                |> Seq.distinctBy (fun b -> b.Time)
                |> ResizeArray
            rn.BendValues <- bends
            rn.MaxBend <- bends |> Seq.map (fun b -> b.Step) |> Seq.max
    rn

/// Result of building the arrangement, with warnings for the report.
type BuildResult =
    { Arrangement: InstrumentalArrangement
      Warnings: string list }

/// A tab track as the arrangement will play it.
type TrackEvents =
    { Strings: Strings
      Events: TabEvent list
      Warnings: string list }

/// Reads a tab track: its beats with notes in playback order, at their time in the recording.
/// barEnds[k] is the actual end of bar k: equal to barTimes[k + 1] unless a gap follows (audio not in the tab).
/// keyShift: semitones the recording sounds above the tab (a tab written for another tuning). The
/// tuning moves by it and the frets stay, so the arrangement sounds like the recording.
let readTrack (score: Score) (trackIndex: int) (kind: ArrangementKind) (order: int list) (barTimes: BarTimes) (barEnds: float[])
              (keyShift: int) : TrackEvents =
    let staff = score.Tracks[trackIndex].Staves[0]
    let warnings = ResizeArray<string>()
    match kind, staff.StringTuning.Tunings.Count with
    | Bass, 4 | (Lead | Rhythm | Combo), 6 -> ()
    | Bass, n when n > 4 -> warnings.Add $"{n}-string bass: notes on the extra strings move to the nearest of the 4 kept ones."
    | Bass, n -> warnings.Add $"The track has {n} strings; a Rocksmith bass has 4."
    | _, 4 -> warnings.Add "4-string track (bass): played on the guitar's 4 low strings, one octave up."
    | _, n -> warnings.Add $"The track has {n} strings; only 6 are used."
    let place, openPitches = stringLayout staff kind
    let openPitches = openPitches |> Array.map (fun p -> p + keyShift)
    let capo = int staff.Capo
    let placed (n: AlphaTab.Model.Note) =
        // Dead notes of old tabs have no fret (-1): on the open string
        place (int n.String) (int n.Fret) |> Option.map (fun (s, f) -> s, (if f > 0 then f + capo else 0))
        |> Option.filter (fun (_, f) -> capo = 0 || f <= 24)
    let mutable dropped = 0
    let mutable tooHigh = 0

    let timeAt (k: int) (tick: float) (barTicks: float) =
        let a, b = barTimes[k], barEnds[k]
        int (Math.Round(a + (b - a) * (tick / barTicks)))

    // 1. Beats with notes in playback order, with the notes that fit on the strings (tied ones included)
    let beats = ResizeArray<TabEvent * AlphaTab.Model.Note list>()
    order |> List.iteri (fun k mbIndex ->
        let mb = score.MasterBars[mbIndex]
        let barTicks = mb.CalculateDuration(false)
        let bar = staff.Bars[mbIndex]
        for beat in bar.Voices[0].Beats do
            if not beat.IsEmpty && beat.Notes.Count > 0 && beat.GraceType = GraceType.None then
                let t0 = timeAt k beat.PlaybackStart barTicks
                let t1 = timeAt k (min barTicks (beat.PlaybackStart + beat.PlaybackDuration)) barTicks
                let notes =
                    beat.Notes
                    |> Seq.filter (fun n ->
                        let ok = (placed n).IsSome
                        if not ok && not n.IsTieDestination then
                            if capo > 0 && int n.Fret + capo > 24 then tooHigh <- tooHigh + 1
                            elif kind = Bass then dropped <- dropped + 1
                        ok)
                    |> Seq.toList
                beats.Add(
                    { Time = t0
                      DurMs = t1 - t0
                      DurTicks = beat.PlaybackDuration
                      Bar = k
                      Tick = beat.PlaybackStart
                      Notes = []
                      Sounds = not notes.IsEmpty
                      Beat = beat
                      EndLimit = noLimit
                      NewPart = false }, notes))
    if dropped > 0 then
        warnings.Add $"{dropped} bass notes left out: they are below the lowest kept string."

    if tooHigh > 0 then
        warnings.Add $"{tooHigh} notes left out: with the capo they are above fret 24."

    // 2. Ties: the tied note is not played, it extends the sustain of the origin note
    let tieExtra = Dictionary<int * int, int>()   // (beat index, string) -> extra ms
    let lastOnString = Dictionary<int, int>()     // string -> index of the last beat that played it
    for i in 0 .. beats.Count - 1 do
        let ev, notes = beats[i]
        for n in notes do
            let s = fst (placed n).Value
            if n.IsTieDestination then
                match lastOnString.TryGetValue s with
                | true, j ->
                    let key = (j, s)
                    tieExtra[key] <- (match tieExtra.TryGetValue key with | true, v -> v | _ -> 0) + ev.DurMs
                | _ -> ()
            else
                lastOnString[s] <- i
    let events =
        [ for i in 0 .. beats.Count - 1 do
              let ev, notes = beats[i]
              { ev with
                  Notes =
                    notes
                    |> List.filter (fun n -> not n.IsTieDestination)
                    |> List.map (fun n ->
                        let s, f = (placed n).Value
                        { Source = n; String = s; Fret = f
                          TieMs = (match tieExtra.TryGetValue((i, s)) with | true, v -> v | _ -> 0)
                          Until = noLimit
                          Picked = false
                          Unslid = false })
                    // Two notes moved onto the same string: keep the first
                    |> List.distinctBy (fun p -> p.String) } ]
    let offsets =
        match kind with
        | Bass -> Array.init 6 (fun i -> if i < 4 && i < openPitches.Length then int16 (openPitches[i] - bassStandardMidi[i]) else 0s)
        | _ -> tuningOffsets staff |> Array.map (fun o -> o + int16 keyShift)
    { Strings = { Open = openPitches; Offsets = offsets; Capo = capo }
      Events = events
      Warnings = List.ofSeq warnings }

/// Writes the arrangement that plays the given events (in time order) on the given strings.
/// The stretches of audio that are not in the tab (barEnds[k] before barTimes[k + 1]) are left without notes and
/// with beats at the same tempo.
let assemble (score: Score) (kind: ArrangementKind) (order: int list) (barTimes: BarTimes) (barEnds: float[])
             (songLengthMs: int) (track: TrackEvents) : BuildResult =
    let events, openPitches, capo = track.Events, track.Strings.Open, track.Strings.Capo
    let warnings = ResizeArray<string>(track.Warnings)

    // 1. Notes, chords and handshapes
    let arr = InstrumentalArrangement()
    let level = Level(0y)
    let templates = Dictionary<string, int16>()
    for ev in events do
        match ev.Notes with
        | [] -> ()
        | [ p ] -> level.Notes.Add(makeNote capo ev p)
        | many ->
            let frets = Array.create 6 -1y
            for p in many do frets[p.String] <- sbyte p.Fret
            let name =
                many |> List.filter (fun p -> p.Source.Fret >= 0.0 && p.String < openPitches.Length)
                |> List.sortBy (fun p -> p.String)
                |> List.map (fun p -> openPitches[p.String] + soundingFret capo p.Fret)
                |> chordName
            let key = String.Join(",", frets) + " " + name
            let id =
                match templates.TryGetValue key with
                | true, id -> id
                | _ ->
                    let id = int16 arr.ChordTemplates.Count
                    arr.ChordTemplates.Add(ChordTemplate(name, name, chordFingers frets, frets))
                    templates[key] <- id
                    id
            let chord = Chord()
            chord.Time <- ev.Time
            chord.ChordId <- id
            chord.ChordNotes <- many |> List.map (makeNote capo ev) |> ResizeArray
            if many |> List.forall (fun p -> p.Source.IsPalmMute) then chord.IsPalmMute <- true
            if many |> List.forall (fun p -> p.Source.IsDead) then chord.IsFretHandMute <- true
            if many |> List.exists (fun p -> p.Source.Accentuated <> AccentuationType.None) then chord.IsAccent <- true
            level.Chords.Add chord
            let sustain = chord.ChordNotes |> Seq.map (fun n -> n.Sustain) |> Seq.max
            let ending = min (ev.EndLimit - 10) (ev.Time + max sustain (max 50 (ev.DurMs - 10)))
            level.HandShapes.Add(HandShape(id, ev.Time, max (ev.Time + 1) ending))

    // 2. Anchors: a 4-fret window that moves when a note falls outside it
    let fretted =
        Seq.append
            (level.Notes |> Seq.map (fun n -> n.Time, int n.Fret, int n.Fret))
            (level.Chords |> Seq.map (fun c ->
                let fs = arr.ChordTemplates[int c.ChordId].Frets |> Array.filter (fun f -> f > 0y) |> Array.map int
                if fs.Length = 0 then c.Time, 0, 0 else c.Time, Array.min fs, Array.max fs))
        |> Seq.sortBy (fun (t, _, _) -> t)
    //    The window cannot go past fret 24 (as in official charts: the last 4-fret one is 21–24);
    //    otherwise, with notes at 22–24 the camera goes off the neck.
    let lastFret = 24
    let mutable anchor = 0
    let mutable anchorWidth = 4
    let newParts = events |> List.filter (fun ev -> ev.NewPart) |> List.map (fun ev -> ev.Time) |> Set.ofList
    let mutable arrival = None
    for (t, lo, hi) in fretted do
        if newParts.Contains t then arrival <- Some t
        if lo > 0 then
            let width = min 6 (max 4 (hi - lo + 1))
            if anchor = 0 || lo < anchor || hi > anchor + anchorWidth - 1 then
                anchor <- max 1 (min lo (lastFret - width + 1))
                anchorWidth <- width
                level.Anchors.Add(Anchor(sbyte anchor, defaultArg arrival t, sbyte width))
            arrival <- None
    if level.Anchors.Count = 0 || (level.Anchors[0].Time > 0 && fretted |> Seq.exists (fun (t, _, _) -> t < level.Anchors[0].Time)) then
        let first = fretted |> Seq.tryHead |> Option.map (fun (t, _, _) -> t) |> Option.defaultValue 0
        level.Anchors.Insert(0, Anchor(sbyte (capo + 1), first, 4y))

    // 3. Beats (Ebeats): the bar's numerator spread evenly.
    //    Before the first bar, count-in bars are filled backwards down to t = 0.
    let beatTimes = ResizeArray<float * bool>()   // (time, is downbeat)
    let firstNum = int score.MasterBars[List.head order].TimeSignatureNumerator
    let firstBeatLen = (barTimes[1] - barTimes[0]) / float firstNum
    let countIn = ResizeArray<float * bool>()
    let mutable t = barTimes[0] - firstBeatLen
    let mutable b = firstNum - 1
    while t >= 0.0 do
        countIn.Insert(0, (t, b = 0))
        b <- if b = 0 then firstNum - 1 else b - 1
        t <- t - firstBeatLen
    beatTimes.AddRange countIn
    order |> List.iteri (fun k mbIndex ->
        let num = int score.MasterBars[mbIndex].TimeSignatureNumerator
        for b in 0 .. num - 1 do
            beatTimes.Add(barTimes[k] + (barEnds[k] - barTimes[k]) * float b / float num, (b = 0))
        // Gap: bars without notes at the previous bar's tempo up to the next tab bar
        let beatLen = (barEnds[k] - barTimes[k]) / float num
        let mutable t = barEnds[k]
        let mutable b = 0
        while t < barTimes[k + 1] - beatLen * 0.5 do
            beatTimes.Add(t, (b % num = 0))
            t <- t + beatLen
            b <- b + 1)
    let mutable measure = 0s
    for (t, isDown) in beatTimes do
        if isDown then measure <- measure + 1s
        arr.Ebeats.Add(Ebeat(int (Math.Round t), (if isDown then measure else -1s)))
    if countIn.Count < firstNum then
        warnings.Add $"Less than one bar of count-in ({barTimes[0] / 1000.0:F2} s before the first bar); add silence at the start of the audio."

    // 4. Metadata
    arr.Levels.Add level
    let md = arr.MetaData
    md.Arrangement <- string kind
    md.Title <- score.Title
    md.ArtistName <- score.Artist
    md.AlbumName <- score.Album
    md.SongLength <- songLengthMs
    md.Capo <- sbyte capo
    let offs = track.Strings.Offsets
    md.Tuning.SetTuning(offs[0], offs[1], offs[2], offs[3], offs[4], offs[5])
    let barsMs = barTimes[barTimes.Length - 1] - barTimes[0]
    let beats = order |> List.sumBy (fun i -> float score.MasterBars[i].TimeSignatureNumerator)
    md.AverageTempo <- float32 (beats / (barsMs / 60000.0))
    match kind with
    | Lead | Combo -> md.ArrangementProperties.PathLead <- true
    | Rhythm -> md.ArrangementProperties.PathRhythm <- true
    | Bass ->
        md.ArrangementProperties.PathBass <- true
        // Picked when the tab marks pick strokes; slap and pop are their own techniques
        let beats = events |> Seq.map (fun e -> e.Beat)
        md.ArrangementProperties.BassPick <- beats |> Seq.exists (fun b -> b.PickStroke <> PickStroke.None)
        md.ArrangementProperties.SlapPop <- beats |> Seq.exists (fun b -> b.Slap || b.Pop)
    md.ArrangementProperties.StandardTuning <- (offs |> Array.forall ((=) 0s))

    { Arrangement = arr; Warnings = List.ofSeq warnings }

/// Builds the arrangement of a tab track from the time of each bar (see readTrack and assemble).
let build (score: Score) (trackIndex: int) (kind: ArrangementKind) (order: int list) (barTimes: BarTimes) (barEnds: float[])
          (songLengthMs: int) (keyShift: int) : BuildResult =
    readTrack score trackIndex kind order barTimes barEnds keyShift
    |> assemble score kind order barTimes barEnds songLengthMs
