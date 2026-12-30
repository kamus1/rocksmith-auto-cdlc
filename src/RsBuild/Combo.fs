/// Combo arrangement: the lead track, with another guitar of the tab in its rests, so that one player goes
/// through the whole song without stopping. The two never sound at once: the lead always wins, and the other
/// guitar only plays where the lead is silent for a while.
///
/// The rests are real ones (time without a note sounding), not whole bars: a bar where the lead plays only its
/// last beat is still filled up to it. What counts is the lead as the Lead arrangement has it: a second voice or a
/// seventh string, which are not in it, leave the player free. Each guitar keeps its own sounds, and when the two
/// are tuned differently the notes move on the neck to keep their pitch.
module RsBuild.Combo

open System
open System.Collections.Generic
open AlphaTab.Model
open RsBuild.ArrangementBuilder

/// Shorter rests of the lead are left as rests: jumping to another part and back takes longer than it gives.
let minRestMs = 1500

/// Closest attacks of the two parts when the hand stays where it is.
let handMoveMs = 100

/// Farther than nearFrets (from the lowest to the highest fret of the two parts at that point), the hand needs
/// farMoveMs and fretMoveMs more for each fret: 0.25 s for 5 frets, 0.46 s for 12.
let nearFrets = 4
let farMoveMs = 250
let fretMoveMs = 30

/// What the other guitar has to play in a rest to be worth it: attacks and length.
let minFillAttacks = 4
let minFillMs = 1000

/// A tone change goes this long before the first note with the new sound (less if the notes are closer).
let toneLeadMs = 100

/// Widest stretch, in frets, given to a chord when it moves to another tuning.
let maxStretch = 4

/// Rocksmith's limit of tones in one arrangement.
let maxTones = 4

/// Highest fret a note moves to: many guitars end there
let private maxFret = 22
let private standardMidi = [| 40; 45; 50; 55; 59; 64 |]

/// One of the two tracks: its index in the tab, its notes and its sounds (GpImport.toneSegments).
type Source =
    { Index: int
      Name: string
      Track: TrackEvents
      Sounds: (int * float * string) list }

type Joined =
    { Track: TrackEvents
      /// Sounds in time order: bar (0-based, playback order), time (ms) and category. The first is the base tone.
      Tones: (int * int * string) list
      /// Length (ms) of what the other guitar plays
      FilledMs: int
      /// Lines for the report
      Notes: string list }

/// Reads one of the tracks. keyShift: semitones the recording sounds above it.
let source (score: Score) (order: int list) (barTimes: BarTimes) (barEnds: float[]) (trackIndex: int) (keyShift: int) : Source =
    { Index = trackIndex
      Name = score.Tracks[trackIndex].Name
      Track = readTrack score trackIndex Combo order barTimes barEnds keyShift
      Sounds = GpImport.toneSegments score trackIndex order }

// ---------------------------------------------------------------- rests

/// A rest of the lead: from the end of its last note to its next one (ms), its last attack before it, and where the
/// hand is on both sides: the closest attacks with some fretted note.
type private Rest =
    { From: int
      To: int
      Last: TabEvent option
      Before: TabEvent option
      After: TabEvent option }

let private attacks (events: TabEvent list) = events |> List.filter (fun ev -> not ev.Notes.IsEmpty)

let private frets (ev: TabEvent) = ev.Notes |> List.map (fun p -> p.Fret) |> List.filter (fun f -> f > 0)

/// Rests of minRestMs or more, also from the first bar (start) to the lead's first note and after its last one.
let private rests (start: int) (lead: TabEvent list) =
    let found = ResizeArray<Rest>()
    let mutable silentFrom = start
    let mutable last, before = None, None
    let rec go (events: TabEvent list) =
        match events with
        | [] -> found.Add { From = silentFrom; To = noLimit; Last = last; Before = before; After = None }
        | ev :: later ->
            if ev.Time - silentFrom >= minRestMs then
                let after = events |> List.tryFind (fun e -> not (frets e).IsEmpty)
                found.Add { From = silentFrom; To = ev.Time; Last = last; Before = before; After = after }
            silentFrom <- max silentFrom (ev.Time + ev.DurMs)
            if not ev.Notes.IsEmpty then last <- Some ev
            if not (frets ev).IsEmpty then before <- Some ev
            go later
    go (lead |> List.filter (fun ev -> ev.Sounds))
    List.ofSeq found

let private isIn (rest: Rest) (ev: TabEvent) =
    ev.Time >= rest.From && ev.Time <= rest.To - handMoveMs
    && (match rest.Last with Some b -> ev.Time >= b.Time + handMoveMs | None -> true)

/// Time (ms) the hand needs to go from the frets of one event to those of another; 0 if it does not have to move.
let private travelMs (a: TabEvent) (b: TabEvent) =
    match frets a, frets b with
    | [], _ | _, [] -> 0
    | x, y ->
        let span = List.max (x @ y) - List.min (x @ y)
        if span <= nearFrets then 0 else farMoveMs + fretMoveMs * (span - nearFrets - 1)

/// What the other guitar plays in a rest, from its events (as written, on the strings of the arrangement): those
/// the hand has time to get to and to come back from. Nothing if it is too little, or if too many notes were lost.
let private fill (events: (TabEvent * TabEvent) list) (rest: Rest) =
    let tooClose (lead: TabEvent option) (_, ev: TabEvent) =
        match lead with
        | Some l -> abs (ev.Time - l.Time) < travelMs l ev
        | None -> false
    let inside = events |> List.filter (fun (_, ev) -> isIn rest ev)
    let first = inside |> List.tryFindIndexBack (tooClose rest.Before) |> Option.map ((+) 1) |> Option.defaultValue 0
    let inside = inside |> List.skip first
    let last = inside |> List.tryFindIndex (tooClose rest.After) |> Option.defaultValue inside.Length
    let inside = inside |> List.truncate last
    match attacks (inside |> List.map snd) with
    | played when played.Length < minFillAttacks -> [], 0
    | played ->
        let ending = List.last played
        let lengthMs = min rest.To (ending.Time + ending.DurMs) - played.Head.Time
        let count side = inside |> List.sumBy (fun e -> (side e: TabEvent).Notes.Length)
        let written, kept = count fst, count snd
        if lengthMs < minFillMs || (written - kept) * 3 > written then [], 0 else inside, lengthMs

/// Marks where the parts change hands in the merged events (true: the other guitar). No note sounds past the
/// first one of the next part, and it stops earlier, down to half its length, when the hand has to go far.
let private handOver (merged: (bool * TabEvent) list) =
    let all = Array.ofList merged
    let mutable next = noLimit
    let mutable leave = noLimit
    [ for i in all.Length - 1 .. -1 .. 0 do
          let isOther, ev = all[i]
          if i + 1 < all.Length && fst all[i + 1] <> isOther then
              next <- (snd all[i + 1]).Time
              leave <-
                  all[i + 1 ..] |> Seq.takeWhile (fun (o, e) -> o <> isOther && e.Time < next + 1000)
                  |> Seq.map (fun (_, e) -> e.Time - travelMs ev e) |> Seq.min |> min next
          let length = ev.DurMs + (ev.Notes |> List.map (fun p -> p.TieMs) |> List.max)
          yield isOther, { ev with EndLimit = min next (max leave (ev.Time + length / 2))
                                   NewPart = i > 0 && fst all[i - 1] <> isOther } ]
    |> List.rev

// ---------------------------------------------------------------- tuning

/// Pitch (MIDI) of a string at the nut.
let private nutPitch (s: Strings) (i: int) = standardMidi[i] + int s.Offsets[i]

let private sameTuning (a: Strings) (b: Strings) = a.Capo = b.Capo && Seq.forall (fun i -> nutPitch a i = nutPitch b i) (seq { 0 .. 5 })

/// Places where a note can be played to sound the same on other strings.
let private placesFor (from: Strings) (target: Strings) (p: PlacedNote) =
    let n = p.Source
    let openPitch (s: Strings) i = nutPitch s i + s.Capo
    if n.IsDead then
        // No pitch: on the same string, moved like the notes around it
        let s = Seq.minBy (fun s -> abs (nutPitch target s - nutPitch from p.String)) (seq { 0 .. 5 })
        let f = p.Fret + nutPitch from p.String - nutPitch target s
        [ s, (if p.Fret > 0 && f > target.Capo && f <= maxFret then f else 0) ]
    elif n.HarmonicType = HarmonicType.Natural then
        // Its pitch does not follow the fret: only a string with the same open pitch gives it
        [ for s in 0 .. 5 do if openPitch target s = openPitch from p.String then s, p.Fret - from.Capo + target.Capo ]
    else
        let fret = soundingFret from.Capo p.Fret
        let pitch = nutPitch from p.String + fret
        let highest = max maxFret p.Fret
        // An open string cannot be bent, slid or shaken
        let held = p.Fret > 0 && (n.HasBend || n.SlideOutType <> SlideOutType.None || n.Vibrato <> VibratoType.None
                                  || n.HarmonicType <> HarmonicType.None)
        let slideOk f =
            match n.SlideTarget with
            | null -> true
            | t when t.Fret < 1.0 -> true
            | t -> let to' = int t.Fret + f - int n.Fret in to' > target.Capo && to' <= max highest (int t.Fret + from.Capo)
        [ for s in 0 .. 5 do
              let f = pitch - nutPitch target s
              if f >= (if held then target.Capo + 1 else target.Capo) && f <= highest && slideOk f then
                  s, (if f = target.Capo then 0 else f) ]

/// How far a note goes from where it was. The frets count more: the same string can have another number (on a
/// 7-string guitar), and a figure keeps its shape.
let private moveCost (p: PlacedNote) (s: int, f: int) = 10 * abs (f - p.Fret) + abs (s - p.String)

/// The notes of a beat on other strings, sounding the same: each on its own string, in a shape a hand can hold
/// and as close as possible to where they were. None: no place for that note. wanted: string where a note should go,
/// by its string now, because the note it comes from is there.
let private replace (from: Strings) (target: Strings) (notes: PlacedNote list) (wanted: Map<int, int>) : (int * int) option list =
    let stretch (places: (int * int) list) =
        match places |> List.map snd |> List.filter (fun f -> f > 0) with
        | [] -> 0
        | frets -> List.max frets - List.min frets
    let fingers (places: (int * int) list) =
        let frets = Array.create 6 -1y
        for s, f in places do frets[s] <- sbyte f
        (fingerGroups frets).Length
    let before = notes |> List.map (fun p -> p.String, p.Fret)
    let widest, mostFingers = max maxStretch (stretch before), max 4 (fingers before)
    // The note of a chord to leave out, if any: one another string doubles; never the lowest if it can be helped
    let pitch (p: PlacedNote) = nutPitch from p.String + soundingFret from.Capo p.Fret
    let lowest = notes |> List.map pitch |> List.min
    let dropCost (p: PlacedNote) =
        if pitch p = lowest then 1500
        elif notes |> List.exists (fun o -> o.String <> p.String && (pitch o - pitch p) % 12 = 0) then 700
        else 1000
    let mutable best = List.replicate notes.Length None, noLimit
    let rec search (left: PlacedNote list) (chosen: (int * int) option list) cost =
        if cost < snd best then
            match left with
            | [] -> best <- List.rev chosen, cost
            | p :: rest ->
                let taken = List.choose id chosen
                for s, f in placesFor from target p do
                    let shape = (s, f) :: taken
                    if not (taken |> List.exists (fun (t, _) -> t = s)) && stretch shape <= widest && fingers shape <= mostFingers then
                        search rest (Some(s, f) :: chosen) (cost + moveCost p (s, f) + (match wanted.TryFind p.String with Some w when w <> s -> 200 | _ -> 0))
                search rest (None :: chosen) (cost + dropCost p)
    search notes [] 0
    fst best

/// Runs of single notes that one string has to play (each is hammered on, pulled off or slid to from the one before),
/// with the time of each.
let private linked (events: TabEvent list) : (int * PlacedNote) list list =
    let follows (a: PlacedNote) (b: PlacedNote) =
        Object.ReferenceEquals(b.Source.HammerPullOrigin, a.Source) || Object.ReferenceEquals(a.Source.SlideTarget, b.Source)
    events |> List.fold (fun runs ev ->
        match ev.Notes, runs with
        | [ p ], ((_, last) :: _ as run) :: rest when follows last p -> ((ev.Time, p) :: run) :: rest
        | [ p ], _ -> [ ev.Time, p ] :: runs
        | _ -> [] :: runs) []
    |> List.filter (fun run -> run.Length > 1)
    |> List.map List.rev

/// Moves the events of a track to other strings, one by one: (as it was, as it is now).
let private retune (from: Strings) (target: Strings) (events: TabEvent list) : (TabEvent * TabEvent) list =
    if sameTuning from target then events |> List.map (fun ev -> ev, ev)
    else
        // Linked notes go together to the string where all of them fit, if there is one. By time: in a repeat the
        // same written note can be in two runs
        let together = Dictionary<int, int * int>()
        for run in attacks events |> linked do
            let on s = run |> List.map (fun (t, p) -> placesFor from target p |> List.tryFind (fun (s', _) -> s' = s) |> Option.map (fun place -> t, p, place))
            match [ 0 .. 5 ] |> List.map on |> List.filter (List.forall Option.isSome) |> List.map (List.map Option.get) with
            | [] -> ()
            | options ->
                for t, _, place in options |> List.minBy (List.sumBy (fun (_, p, place) -> moveCost p place)) do together[t] <- place
        // Strings where the notes went, for those of a chord that come from them
        let stringOf = Dictionary<AlphaTab.Model.Note, int>(HashIdentity.Reference)
        let wanted (notes: PlacedNote list) =
            notes |> List.choose (fun p ->
                [ p.Source.SlideOrigin; p.Source.HammerPullOrigin ]
                |> List.tryPick (fun o ->
                    if isNull o || o.String <> p.Source.String then None
                    else match stringOf.TryGetValue o with | true, s -> Some(p.String, s) | _ -> None))
            |> Map.ofList
        let known = Dictionary<_, _>()
        let placesOf (ev: TabEvent) =
            match ev.Notes with
            | [] -> []
            | [ _ ] when together.ContainsKey ev.Time -> [ Some together[ev.Time] ]
            | notes ->
                // The same chord with the same techniques always goes to the same place
                let wanted = wanted notes
                let key = notes |> List.map (fun p -> p.String, p.Fret, placesFor from target p), wanted
                match known.TryGetValue key with
                | true, places -> places
                | _ ->
                    let places = replace from target notes wanted
                    known[key] <- places
                    places
        events |> List.map (fun ev ->
            let notes = List.zip ev.Notes (placesOf ev) |> List.choose (fun (p, place) -> place |> Option.map (fun (s, f) -> { p with String = s; Fret = f }))
            for p in notes do stringOf[p.Source] <- p.String
            ev, { ev with Notes = notes })

/// Notes of retuned events: how many there were, how many moved and how many were lost.
let private changes (events: (TabEvent * TabEvent) list) =
    let written = events |> List.sumBy (fun (a, _) -> a.Notes.Length)
    let kept = events |> List.sumBy (fun (_, b) -> b.Notes.Length)
    let moved =
        events |> List.sumBy (fun (a, b) ->
            b.Notes |> List.filter (fun p ->
                a.Notes |> List.exists (fun o -> Object.ReferenceEquals(o.Source, p.Source) && (o.String, o.Fret) <> (p.String, p.Fret)))
            |> List.length)
    written, moved, written - kept

/// Strings of the arrangement: the lead's. The other track's only if more than a quarter of its notes have no
/// place on the lead's and the lead plays the same on them, with less than a quarter of its notes moved.
let private chooseStrings (lead: TrackEvents) (other: TrackEvents) (candidates: TabEvent list) =
    let written, _, lost = retune other.Strings lead.Strings candidates |> changes
    if lost * 4 <= written then lead.Strings
    else
        let written, moved, lost = retune lead.Strings other.Strings lead.Events |> changes
        if lost = 0 && moved * 4 <= written then other.Strings else lead.Strings

/// Leaves each note only with what it can still do after the parts were joined and notes moved to other strings:
/// - a hammer-on or pull-off whose first note is not on its string any more becomes a picked note;
/// - a slide whose second note is not there does not slide;
/// - a note does not ring past the next one on its string.
let private unlink (capo: int) (events: TabEvent list) =
    let rec attacked (n: AlphaTab.Model.Note) = if n.IsTieDestination && not (isNull n.TieOrigin) then attacked n.TieOrigin else n
    // Forwards: the notes attacked since the part began, and the last one on each string
    let part = HashSet<AlphaTab.Model.Note>(HashIdentity.Reference)
    let last = Dictionary<int, PlacedNote>()
    let picked (p: PlacedNote) =
        match p.Source.HammerPullOrigin with
        | null -> false
        // Grace notes are never in the arrangement: as in the other arrangements, the mark stays
        | o when o.Beat.GraceType <> GraceType.None -> false
        // Tapping: it comes from another string
        | o when o.String <> p.Source.String -> not (part.Contains(attacked o))
        | o ->
            match last.TryGetValue p.String with
            // The two frets have to be as they were in the tab: up, down (or equal)
            | true, l when Object.ReferenceEquals(l.Source, attacked o) -> compare l.Fret p.Fret <> compare o.Fret p.Source.Fret
            | true, l -> if p.Source.Fret > o.Fret then l.Fret >= p.Fret else l.Fret <= p.Fret
            | _ -> true
    let events =
        events |> List.map (fun ev ->
            if ev.NewPart then
                part.Clear()
                last.Clear()
            let notes = ev.Notes |> List.map (fun p -> { p with Picked = picked p })
            for p in notes do
                part.Add p.Source |> ignore
                last[p.String] <- p
            { ev with Notes = notes })
    // Backwards: the next note on each string, in this part
    let next = Dictionary<int, int * PlacedNote>()
    let unslid (p: PlacedNote) =
        match p.Source.SlideTarget with
        | null -> false
        | t ->
            match next.TryGetValue p.String with
            | true, (_, n) when Object.ReferenceEquals(n.Source, t) ->
                // Both moved alike
                int t.Fret - int p.Source.Fret <> soundingFret capo n.Fret - soundingFret capo p.Fret
            | _ -> true
    [ for ev in List.rev events do
          let notes =
              ev.Notes |> List.map (fun p ->
                  { p with
                      Until = (match next.TryGetValue p.String with | true, (t, _) -> t | _ -> noLimit)
                      Unslid = unslid p })
          for p in notes do next[p.String] <- (ev.Time, p)
          yield { ev with Notes = notes }
          if ev.NewPart then next.Clear() ]
    |> List.rev

// ---------------------------------------------------------------- sounds

/// The closest sounds to each one, for when there are more than Rocksmith allows.
let private similar =
    Map [ "clean", [ "acoustic" ]; "acoustic", [ "clean" ]; "overdrive", [ "distortion"; "fuzz" ]
          "distortion", [ "overdrive"; "fuzz" ]; "fuzz", [ "distortion"; "overdrive" ] ]

/// Sound changes of the merged track: each event has the sound its own track has at that point of the tab. Before a
/// track says its sound it has the first one it says, as in the other arrangements ("auto" if it never does).
let private tones (lead: Source) (other: Source) (merged: (bool * TabEvent) list) =
    let soundOf (isOther, ev: TabEvent) =
        let sounds = (if isOther then other else lead).Sounds
        let sounds = match sounds |> List.filter (fun (_, _, c) -> c <> "auto") with [] -> sounds | (_, _, c) :: later -> (0, 0.0, c) :: later
        sounds
        |> List.tryFindBack (fun (bar, tick, _) -> (bar, tick) <= (ev.Bar, ev.Tick))
        |> Option.map (fun (_, _, c) -> c)
    let sounds = merged |> List.map (fun (isOther, ev) -> ev, soundOf (isOther, ev))
    let byUse sounds = sounds |> List.choose snd |> List.countBy id |> List.sortByDescending snd |> List.map fst
    // The lead's main sound always has its tone
    let leadSounds = List.zip merged sounds |> List.filter (fun ((isOther, _), _) -> not isOther) |> List.map snd
    let kept = (byUse leadSounds |> List.truncate 1) @ byUse sounds |> List.distinct |> List.truncate maxTones
    let allowed c =
        if List.contains c kept then Some c
        else similar.TryFind c |> Option.defaultValue [] |> List.tryFind (fun s -> List.contains s kept)
    let mutable current = None
    let mutable before = 0
    [ for ev, sound in sounds do
          match sound |> Option.bind allowed with
          | Some c when Some c <> current ->
              yield ev.Bar, (if current.IsNone then 0 else ev.Time - min toneLeadMs ((ev.Time - before) / 2)), c
              current <- Some c
          | _ -> ()
          before <- ev.Time ]

// ---------------------------------------------------------------- report

/// "6, 10, 18–19": 1-based bars, from 0-based ones.
let private barList (bars: int list) =
    let ranges =
        bars |> List.distinct |> List.sort
        |> List.fold (fun acc b -> match acc with (a, e) :: rest when e = b - 1 -> (a, b) :: rest | _ -> (b, b) :: acc) []
        |> List.rev
    let shown = ranges |> List.truncate 20 |> List.map (fun (a, b) -> if a = b then $"{a + 1}" else $"{a + 1}–{b + 1}")
    String.Join(", ", shown) + (if ranges.Length > 20 then "…" else "")

/// Joins the two tracks. start: time (ms) of the first bar. Error: why there is no Combo to make (without anything
/// of the other guitar it would be the Lead again).
let build (start: int) (lead: Source) (other: Source) : Result<Joined, string> =
    let written = attacks other.Track.Events
    let candidates = rests start lead.Track.Events |> List.collect (fun rest -> written |> List.filter (isIn rest))
    let strings = chooseStrings lead.Track other.Track candidates
    let leadEvents = retune lead.Track.Strings strings lead.Track.Events
    let otherEvents = retune other.Track.Strings strings written
    let fills = rests start (leadEvents |> List.map snd) |> List.map (fill otherEvents) |> List.filter (fun (events, _) -> not events.IsEmpty)
    if fills.IsEmpty then
        Error $"track {other.Index} ({other.Name}) has nothing to play in the rests of track {lead.Index} ({lead.Name})"
    else
        let filling = fills |> List.collect fst
        let merged =
            (leadEvents |> List.map (fun (_, ev) -> false, ev)) @ (filling |> List.map (fun (_, ev) -> true, ev))
            |> List.filter (fun (_, ev) -> not ev.Notes.IsEmpty)
            |> List.sortBy (fun (_, ev) -> ev.Time)
            |> handOver
        let owner = if Object.ReferenceEquals(strings, lead.Track.Strings) then lead else other
        let _, moved, lost = changes (leadEvents @ filling)
        let bars = merged |> List.filter fst |> List.map (fun (_, ev) -> ev.Bar)
        let plural n = if n = 1 then "" else "s"
        Ok { Track = { Strings = strings
                       Events = merged |> List.map snd |> unlink strings.Capo
                       Warnings = lead.Track.Warnings @ other.Track.Warnings |> List.distinct }
             Tones = tones lead other merged
             FilledMs = fills |> List.sumBy snd
             Notes =
               [ $"Track {other.Index} ({other.Name}) plays in {fills.Length} rest{plural fills.Length} of the lead: bars {barList bars}"
                 if not (sameTuning lead.Track.Strings other.Track.Strings) then
                     $"The two tracks are tuned differently: tuned like track {owner.Index} ({owner.Name}), {moved} note{plural moved} moved on the neck to sound the same"
                 if lost > 0 then
                     $"WARNING: Combo: {lost} note{plural lost} left out: they cannot be played in the tuning of track {owner.Index} ({owner.Name})" ] }
