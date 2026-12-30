module RsBuild.Program

open System
open System.IO

/// Bar times of the tab in the recording: start of each bar (and end of the last), end of each one, lines for the
/// report and the key shift of the track (semitones the recording sounds above it, which the tuning follows).
type Timing = AlphaTab.Model.Score -> int list -> int -> float[] * float[] * string list * int

/// Writes the arrangement's tone changes from its sounds (bar, time in ms, category; the first is the base) and
/// the tone key of each category. Sounds without a key are skipped. Returns the lines for the report and the keys
/// used (the first one is the base); with a single key there are no changes to write.
let private writeTones (arr: Rocksmith2014.XML.InstrumentalArrangement) (toneKeys: Map<string, string>) (sounds: (int * int * string) list) =
    let segs =
        sounds
        |> List.choose (fun (bar, t, c) -> toneKeys.TryFind c |> Option.map (fun key -> bar, t, c, key))
        // Two sounds with the same tone share a key: no change between them
        |> List.fold (fun acc (bar, t, c, key) -> match acc with (_, _, _, cur) :: _ when cur = key -> acc | _ -> (bar, t, c, key) :: acc) []
        |> List.rev
    let keysUsed = segs |> List.map (fun (_, _, _, key) -> key) |> List.distinct
    let notes =
        if keysUsed.Length > 1 then
            arr.Tones.BaseToneName <- keysUsed.Head
            keysUsed |> List.iteri (fun i key -> arr.Tones.Names[i] <- key)
            [ for bar, t, c, key in segs.Tail do
                  arr.Tones.Changes.Add(Rocksmith2014.XML.ToneChange(key, t, byte (List.findIndex ((=) key) keysUsed)))
                  yield $"Tone change at bar {bar + 1} ({t / 60000}:{float (t % 60000) / 1000.0:F1}): {key} (the tab says {c})" ]
        else []
    notes, keysUsed

/// Phrases, checks and saves the arrangement. Returns the lines for the report: heading, notes, warnings and checks.
let private saveArrangement (arr: Rocksmith2014.XML.InstrumentalArrangement) (outXml: string) (heading: string) (notes: string list) (warnings: string list) =
    Rocksmith2014.XML.Processing.PhraseGenerator.generate arr
    let issues = Rocksmith2014.XML.Processing.ArrangementChecker.checkInstrumental arr
    arr.Save outXml
    let lvl = arr.Levels[0]
    [ $"{heading}: {lvl.Notes.Count} notes, {lvl.Chords.Count} chords ({arr.ChordTemplates.Count} templates), {lvl.Anchors.Count} anchors, {arr.Ebeats.Count} beats, {arr.PhraseIterations.Count} phrases"
      yield! notes
      yield! warnings |> List.map (fun w -> "WARNING: " + w)
      yield! issues |> Seq.countBy (fun i -> i.IssueType.ToString()) |> Seq.map (fun (k, c) -> $"Checker: {k} x{c}") ]

/// Tab → Rocksmith XML with the given bar times. toneKeys: sound category → tone key;
/// if the track changes sound and there are tones for it, writes the tone changes. Returns the arrangement,
/// the report lines and the tone keys used (the first one is the base).
let tabToXml (tab: string) (track: int) (kind: ArrangementBuilder.ArrangementKind) (barTimes: Timing)
             (songLengthMs: int) (outXml: string) (toneKeys: Map<string, string>) =
    let score = GpImport.load tab
    let times, ends, timingNotes, keyShift = barTimes score (GpImport.playbackOrder score) track
    // Fewer bar times than bars: the recording ends before the tab and the rest is left out
    let order = GpImport.playbackOrder score |> List.truncate (times.Length - 1)
    let r = ArrangementBuilder.build score track kind order times ends songLengthMs keyShift
    let sounds =
        GpImport.toneSegments score track order
        |> List.map (fun (k, tick, c) ->
            let barTicks = score.MasterBars[order[k]].CalculateDuration(false)
            k, int (Math.Round(times[k] + (ends[k] - times[k]) * tick / barTicks)), c)
    let toneNotes, keysUsed = writeTones r.Arrangement toneKeys sounds
    let span = $"Bar 1 at {times[0] / 1000.0:F2} s, last bar ends at {times[times.Length - 1] / 1000.0:F2} s"
    let report =
        saveArrangement r.Arrangement outXml $"{kind} = track {track} ({score.Tracks[track].Name})"
            (span :: timingNotes @ toneNotes) r.Warnings
    score, r.Arrangement, report, keysUsed

/// Like tabToXml, for the Combo arrangement: the lead track with another one in its rests (Combo.fs).
/// Error: why there is no Combo to make.
let comboToXml (tab: string) (lead: int) (other: int) (barTimes: Timing) (songLengthMs: int) (outXml: string) (toneKeys: Map<string, string>) =
    let score = GpImport.load tab
    let isGuitar t = t >= 0 && t < score.Tracks.Count && score.Tracks[t].Staves[0].StringTuning.Tunings.Count >= 6
    match [ lead; other ] |> List.tryFind (isGuitar >> not) with
    | Some t -> Error $"it needs two guitar tracks (6 strings or more), and track {t} is not one"
    | None when lead = other -> Error $"it needs two different tracks (both are track {lead})"
    | None ->
    let times, ends, _, leadShift = barTimes score (GpImport.playbackOrder score) lead
    let _, _, _, otherShift = barTimes score (GpImport.playbackOrder score) other
    let order = GpImport.playbackOrder score |> List.truncate (times.Length - 1)
    let source = Combo.source score order times ends
    Combo.build (int (Math.Round times[0])) (source lead leadShift) (source other otherShift)
    |> Result.map (fun combo ->
        let r = ArrangementBuilder.assemble score ArrangementBuilder.Combo order times ends songLengthMs combo.Track
        let toneNotes, keysUsed = writeTones r.Arrangement toneKeys combo.Tones
        let report =
            saveArrangement r.Arrangement outXml
                $"Combo = track {lead} ({score.Tracks[lead].Name}) with track {other} ({score.Tracks[other].Name}) in its rests"
                (combo.Notes @ toneNotes) r.Warnings
        score, r.Arrangement, report, keysUsed)

/// Milliseconds each guitar of the tab would play in the rests of the lead, at the written tempo.
let private comboFills (tab: string) (lead: int) =
    let score = GpImport.load tab
    let order = GpImport.playbackOrder score
    let times = ArrangementBuilder.barTimesFromTempo score order 0.0
    let isGuitar (t: AlphaTab.Model.Track) = not t.IsPercussion && t.Staves[0].StringTuning.Tunings.Count >= 6
    let source track = Combo.source score order times times[1..] track 0
    let leadIsGuitar = lead >= 0 && lead < score.Tracks.Count && isGuitar score.Tracks[lead]
    [ for t in score.Tracks do
          let index = int t.Index
          if leadIsGuitar && index <> lead && isGuitar t then
              match Combo.build 0 (source lead) (source index) with
              | Ok combo -> index, combo.FilledMs
              | Error _ -> () ]

/// --key value arguments
let private parseArgs (args: string[]) =
    args
    |> Array.chunkBySize 2
    |> Array.choose (function
        | [| k; v |] when k.StartsWith "--" -> Some(k.Substring 2, v)
        | _ -> None)
    |> Map.ofArray

let private usage () =
    eprintfn "Usage:"
    eprintfn "  RsBuild inspect <tab>"
    eprintfn "  RsBuild timeline <tab> <out.json>"
    eprintfn "  RsBuild xml <tab> <track> <offset_ms> <length_ms> <out.xml>      (written tempo)"
    eprintfn "  RsBuild combo-xml <tab> <lead> <other> <offset_ms> <length_ms> <out.xml> [<bar_times.json>]"
    eprintfn "                (the lead track with the other one in its rests; written tempo if there are no bar times)"
    eprintfn "  RsBuild combo-fills <tab> <lead>        (track and ms it would play in the rests of the lead, one per line)"
    eprintfn "  RsBuild build --tab T --lead N [--rhythm M] [--bass B] [--combo C] --bar-times J --wav W --out-dir D"
    eprintfn "                --artist A --title T [--album A] [--year Y] [--cover C] [--preview-ms P] [--tone J]"
    eprintfn "                [--tones-lead \"clean=J|distortion=J\"] [--tones-rhythm ...] [--tones-combo ...]   (one tone per track sound)"
    eprintfn "                [--combo C]     (adds a Combo arrangement: the lead track, with track C in its rests)"
    eprintfn "                [--dlc-dir D]   (next version after those in D, in the title and file name)"
    eprintfn "                [--variant V]   (variant: goes in the title and key, coexists with the normal version)"
    eprintfn "                [--key-shift N] (semitones added to the tuning; default: the shift in the bar times, 0 keeps the tab's)"
    eprintfn "                --wem-cmd \"python external/wem-encoder/wav2wem.py\"   (wav → wem command)"
    eprintfn "                (or --wem-cmd ready: the .wem files are already next to the .wav ones)"
    eprintfn "  RsBuild tones <dlc_folder> <out_dir>     (extracts guitar tones from the .psarc files)"
    eprintfn "  RsBuild preview <wav> <out.wav> <start_ms>      (the preview clip, before its .wem)"
    eprintfn "  RsBuild cover-dds <pixels.rgba> <size> <out.dds>   (a square cover, without ImageMagick)"
    eprintfn "  RsBuild pack <project.rs2dlc> <out_without_extension>"
    eprintfn "  RsBuild unpack <file.psarc> <out_dir>      (extracts all files and lists them)"
    eprintfn "  RsBuild backing-track <tab> <out_without_extension>   (GP8: saves the embedded audio, prints its path)"
    2

/// Bar times from the alignment's JSON. keyShift: fixes the shift instead of the one found (0: keep the tab's tuning).
let private timingFromJson (barTimesJson: string) (fixedShift: int option) : Timing =
    fun _ _ track ->
        let times, ends, suspicious, cut, found, byTrack = Align.loadBarTimes barTimesJson
        let keyShift = fixedShift |> Option.defaultValue (byTrack.TryFind track |> Option.defaultValue found)
        let dropped =
            match cut with
            | Some c when c >= 2 && c <= ends.Length ->
                [ $"ALIGNMENT: the recording ends before the tab: bars {c} to {ends.Length} left out (fade-out or a longer written ending)" ]
            | _ -> []
        let times, ends =
            match cut with
            | Some c when c >= 2 && c <= ends.Length -> times[.. c - 1], ends[.. c - 2]
            | _ -> times, ends
        let gaps =
            [ for k in 0 .. ends.Length - 1 do
                  if times[k + 1] - ends[k] > 1.0 then
                      yield $"ALIGNMENT: {(times[k + 1] - ends[k]) / 1000.0:F1} s of audio not in the tab before bar {k + 2} (left without notes)" ]
        let key =
            if keyShift = 0 then []
            else
                let n = abs keyShift
                [ $"""KEY: tuning moved {n} semitone{(if n > 1 then "s" else "")} {(if keyShift > 0 then "up" else "down")} to match the recording (same frets)""" ]
        let notes =
            key @ dropped @ gaps @
            (if suspicious.IsEmpty then []
             else [ $"ALIGNMENT: {suspicious.Length} bars with tempo >10%% off the median: " +
                    (suspicious |> List.truncate 30 |> List.map (sprintf "b%d") |> String.concat ", ") ])
        times, ends, notes, keyShift

/// Bar times from the tempo written in the tab.
let private timingFromTempo (offsetMs: float) : Timing =
    fun score order _ ->
        let t = ArrangementBuilder.barTimesFromTempo score order offsetMs
        t, t[1..], [], 0

/// Runs a command and returns the exit code. It never blocks on a task: the browser has one thread.
let run (argv: string[]) = task {
    Console.OutputEncoding <- Text.Encoding.UTF8
    // Decimal points in messages and reports regardless of the system locale
    Globalization.CultureInfo.DefaultThreadCurrentCulture <- Globalization.CultureInfo.InvariantCulture
    Globalization.CultureInfo.CurrentCulture <- Globalization.CultureInfo.InvariantCulture
    match argv with
    | [| "inspect-json"; tab |] ->
        printfn "%s" (GpImport.inspectJson (Path.GetFullPath tab))
        return 0
    | [| "inspect"; tab |] ->
        GpImport.inspect (Path.GetFullPath tab)
        return 0
    | [| "backing-track"; tab; outBase |] ->
        match GpImport.backingTrack (GpImport.load (Path.GetFullPath tab)) with
        | None ->
            eprintfn "The tab has no embedded audio"
            return 1
        | Some bytes ->
            let ext =
                let starts (sig': string) = bytes.Length >= sig'.Length && Text.Encoding.ASCII.GetString(bytes, 0, sig'.Length) = sig'
                if starts "OggS" then "ogg"
                elif starts "fLaC" then "flac"
                elif starts "RIFF" then "wav"
                elif starts "ID3" || (bytes.Length > 1 && bytes[0] = 0xFFuy && bytes[1] &&& 0xE0uy = 0xE0uy) then "mp3"
                else "bin"
            let path = Path.GetFullPath outBase + "." + ext
            File.WriteAllBytes(path, bytes)
            printfn "%s" path
            return 0
    | [| "timeline"; tab; outJson |] ->
        GpImport.exportTimeline (Path.GetFullPath tab) (Path.GetFullPath outJson)
        return 0
    | [| "xml"; tab; track; offsetMs; songLengthMs; outXml |] ->
        let _, _, report, _ = tabToXml (Path.GetFullPath tab) (int track) ArrangementBuilder.Lead (timingFromTempo (float offsetMs)) (int songLengthMs) (Path.GetFullPath outXml) Map.empty
        report |> List.iter (printfn "%s")
        return 0
    | [| "combo-xml"; tab; lead; other; offsetMs; songLengthMs; outXml |]
    | [| "combo-xml"; tab; lead; other; offsetMs; songLengthMs; outXml; _ |] ->
        let timing = if argv.Length > 7 then timingFromJson (Path.GetFullPath argv[7]) None else timingFromTempo (float offsetMs)
        // Each sound with its own name as the tone key
        let keys = [ "auto"; "clean"; "acoustic"; "overdrive"; "distortion"; "fuzz" ] |> List.map (fun c -> c, c) |> Map.ofList
        match comboToXml (Path.GetFullPath tab) (int lead) (int other) timing (int songLengthMs) (Path.GetFullPath outXml) keys with
        | Ok(_, _, report, _) ->
            report |> List.iter (printfn "%s")
            return 0
        | Error why ->
            eprintfn "No Combo: %s" why
            return 1
    | [| "combo-fills"; tab; lead |] ->
        for track, ms in comboFills (Path.GetFullPath tab) (int lead) do printfn "%d %d" track ms
        return 0
    | [| "tones"; dlcDir; outDir |] ->
        let psarcs = Directory.EnumerateFiles(Path.GetFullPath dlcDir, "*_p.psarc", SearchOption.AllDirectories)
        let entries = Tones.extract psarcs (Path.GetFullPath outDir)
        if entries.Count = 0 then
            eprintfn "No tones found in %s; the existing library was left as it was." dlcDir
            return 1
        else
            printfn "%d tones extracted to %s" entries.Count outDir
            return 0
    | [| "unpack"; psarcPath; outDir |] ->
        use psarc = Rocksmith2014.PSARC.PSARC.OpenFile(Path.GetFullPath psarcPath)
        do! psarc.ExtractFiles(Path.GetFullPath outDir)
        for name in psarc.Manifest do
            printfn "%10d  %s" (FileInfo(Path.Combine(outDir, name)).Length) name
        return 0
    | [| "preview"; wav; previewWav; startMs |] ->
        Rocksmith2014.Audio.Preview.create (Path.GetFullPath wav) (Path.GetFullPath previewWav) (TimeSpan.FromMilliseconds(float startMs))
        return 0
    | [| "cover-dds"; rgba; size; dds |] ->
        Dxt1.write (File.ReadAllBytes(Path.GetFullPath rgba)) (int size) (Path.GetFullPath dds)
        return 0
    | [| "pack"; project; outBase |] ->
        let! psarc = Package.buildFromProject (Path.GetFullPath project) (Path.GetFullPath outBase)
        printfn "OK %s" psarc
        return 0
    | args when args.Length > 0 && args[0] = "build" ->
        let a = parseArgs args[1..]
        let req k = match a.TryFind k with Some v -> v | None -> failwith $"Missing --{k}"
        let opt k d = a.TryFind k |> Option.defaultValue d
        let outDir = Path.GetFullPath(req "out-dir")
        Directory.CreateDirectory outDir |> ignore
        let wav = Path.GetFullPath(req "wav")
        let songLengthMs =
            use r = new NAudio.Wave.WaveFileReader(wav)
            int r.TotalTime.TotalMilliseconds
        let barTimesJson = Path.GetFullPath(req "bar-times")
        let fixedShift = a.TryFind "key-shift" |> Option.map int
        let timing = timingFromJson barTimesJson fixedShift
        let tab = Path.GetFullPath(req "tab")
        let parts =
            [ yield ArrangementBuilder.Lead, int (req "lead")
              match a.TryFind "rhythm" with
              | Some m -> yield ArrangementBuilder.Rhythm, int m
              | None -> ()
              match a.TryFind "bass" with
              | Some b -> yield ArrangementBuilder.Bass, int b
              | None -> () ]
        let toolRoot = Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, "..", "..", "..", "..", ".."))
        let defaultTone = Path.GetFullPath(opt "tone" (Path.Combine(toolRoot, "assets", "tones", "lead_default.json")))
        let defaultBassTone = Path.GetFullPath(opt "tone-bass" (Path.Combine(toolRoot, "assets", "tones", "bass_default.json")))
        // --tones-lead / --tones-rhythm / --tones-bass "category=file|category=file": one tone per track sound
        let toneFiles (kind: ArrangementBuilder.ArrangementKind) =
            match a.TryFind $"tones-{(string kind).ToLowerInvariant()}" with
            | None | Some "" -> Map.empty
            | Some spec ->
                spec.Split('|') |> Array.choose (fun e -> match e.Split('=', 2) with [| c; f |] -> Some(c, Path.GetFullPath f) | _ -> None)
                |> Map.ofArray
        let combo = a.TryFind "combo" |> Option.map int
        let parts = parts @ (match combo with Some _ -> [ ArrangementBuilder.Combo, int (req "lead") ] | None -> [])
        let made =
            parts |> List.map (fun (kind, track) ->
                let name = (string kind).ToLowerInvariant()
                let xml = Path.Combine(outDir, $"arr_{name}_RS2.xml")
                let files = toneFiles kind
                // The key is that of the first sound using each file: same file, same key
                let keyOf (c: string) =
                    let first = files |> Map.toList |> List.find (fun (_, f) -> f = files[c]) |> fst
                    $"{name}_{first}"
                let keys = files |> Map.map (fun c _ -> keyOf c)
                let result =
                    match kind, combo with
                    | ArrangementBuilder.Combo, Some other ->
                        // With a fixed shift the tab's tuning stays, but its two tracks must still sound in the same key
                        let shiftOf t = let _, _, _, shift = timingFromJson barTimesJson None null [] t in shift
                        let timing score order t =
                            let times, ends, notes, shift = timing score order t
                            times, ends, notes, (if fixedShift.IsSome then shift + shiftOf t - shiftOf track else shift)
                        // An extra: whatever goes wrong with it, the song is made without it
                        try comboToXml tab track other timing songLengthMs xml keys
                        with e -> Error $"it could not be made ({e.Message})"
                    | _ -> Ok(tabToXml tab track kind timing songLengthMs xml keys)
                result |> Result.map (fun (score, arr, report, keysUsed) ->
                    let fileOf (key: string) = files[key.Substring(name.Length + 1)]
                    let tones =
                        match keysUsed, kind with
                        | [], ArrangementBuilder.Bass -> [ "bass", defaultBassTone ]
                        // No sound of its own: the --tone tone
                        | [], _ -> [ "guitar", defaultTone ]
                        | keys, _ -> keys |> List.map (fun key -> key, fileOf key)
                    score,
                    { Package.Xml = xml; Package.Kind = kind; Package.Tuning = arr.MetaData.Tuning.Strings; Package.Tones = tones
                      Package.BassPicked = arr.MetaData.ArrangementProperties.BassPick },
                    report))
        let built = made |> List.choose (function Ok b -> Some b | Error _ -> None)
        let notMade = made |> List.choose (function Error why -> Some $"WARNING: Combo left out: {why}" | Ok _ -> None)
        let score, _, _ = List.head built
        let report = (built |> List.collect (fun (_, _, r) -> r)) @ notMade
        let info =
            { Package.Artist = opt "artist" score.Artist
              Package.Title = opt "title" score.Title
              Package.Album = opt "album" score.Album
              Package.Year = int (opt "year" "0")
              Package.Version = 0
              Package.Variant = opt "variant" "" }
        // Version: the next one after those in the game folder (--dlc-dir); goes in the title and file name
        let dlcKey = Package.dlcKeyOf info
        let version = Package.nextVersion (opt "dlc-dir" "") dlcKey
        let info = { info with Version = version }
        let previewMs = float (opt "preview-ms" (string (min 60000 (songLengthMs / 3))))
        let previewWav = Package.convertAudio wav previewMs (req "wem-cmd")
        let cover = Path.GetFullPath(opt "cover" (Path.Combine(toolRoot, "assets", "cover_default.png")))
        let specs = built |> List.map (fun (_, spec, _) -> spec)
        let project = Package.writeProject outDir info specs wav previewWav previewMs cover
        let outBase = Path.Combine(outDir, Path.GetFileNameWithoutExtension project + $"_v{version}")
        let! psarc = Package.buildFromProject project outBase
        let reportPath = Path.Combine(outDir, "report.md")
        File.WriteAllLines(reportPath, [ $"# {info.Artist} - {info.Title}"; "" ] @ (report |> List.map (fun l -> "- " + l)))
        report |> List.iter (printfn "%s")
        printfn "Project:  %s" project
        printfn "PSARC:    %s" psarc
        printfn "Report:   %s" reportPath
        return 0
    | _ -> return usage ()
  }

[<EntryPoint>]
let main argv = (run argv).GetAwaiter().GetResult()
