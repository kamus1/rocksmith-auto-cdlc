/// Cover art as DXT1 .dds files, without native libraries. Rocksmith2014.NET uses <cover>64.dds, <cover>128.dds
/// and <cover>256.dds if they are next to the cover, instead of making them with ImageMagick.
module RsBuild.Dxt1

open System
open System.IO

let private to565 (r: float, g: float, b: float) =
    let q v levels = int (Math.Round(Math.Clamp(v, 0.0, 255.0) * levels / 255.0))
    (q r 31.0 <<< 11) ||| (q g 63.0 <<< 5) ||| q b 31.0

let private from565 (c: int) =
    let r, g, b = c >>> 11, (c >>> 5) &&& 63, c &&& 31
    float ((r <<< 3) ||| (r >>> 2)), float ((g <<< 2) ||| (g >>> 4)), float ((b <<< 3) ||| (b >>> 2))

/// Best index of each pixel for a pair of end colors, and the total squared error.
let private fit (px: (float * float * float)[]) (c0: int) (c1: int) =
    let (r0, g0, b0), (r1, g1, b1) = from565 c0, from565 c1
    let mix a b = (2.0 * a + b) / 3.0
    let palette = [| r0, g0, b0; r1, g1, b1; mix r0 r1, mix g0 g1, mix b0 b1; mix r1 r0, mix g1 g0, mix b1 b0 |]
    let mutable error = 0.0
    let idx =
        px |> Array.map (fun (r, g, b) ->
            let d = palette |> Array.map (fun (pr, pg, pb) -> (r - pr) ** 2.0 + (g - pg) ** 2.0 + (b - pb) ** 2.0)
            let i = Array.IndexOf(d, Array.min d)
            error <- error + d[i]
            i)
    idx, error

/// One 4×4 block: end colors along the main axis of its colors, then least squares for the chosen indices.
let private encodeBlock (px: (float * float * float)[]) =
    let mean f = Array.averageBy f px
    let mr, mg, mb = mean (fun (r, _, _) -> r), mean (fun (_, g, _) -> g), mean (fun (_, _, b) -> b)
    let cov f g = px |> Array.sumBy (fun (r, g', b) -> let v = [| r - mr; g' - mg; b - mb |] in v[f] * v[g])
    let m = Array2D.init 3 3 cov
    let mutable axis = [| 1.0; 1.0; 1.0 |]
    for _ in 1 .. 8 do
        let v = Array.init 3 (fun i -> m[i, 0] * axis[0] + m[i, 1] * axis[1] + m[i, 2] * axis[2])
        let n = Math.Sqrt(Array.sumBy (fun x -> x * x) v)
        if n > 1e-9 then axis <- v |> Array.map (fun x -> x / n)
    let along = px |> Array.map (fun (r, g, b) -> (r - mr) * axis[0] + (g - mg) * axis[1] + (b - mb) * axis[2])
    let at t = mr + t * axis[0], mg + t * axis[1], mb + t * axis[2]
    let mutable c0, c1 = to565 (at (Array.max along)), to565 (at (Array.min along))
    let mutable idx, error = fit px c0 c1
    let mutable go = true
    let mutable rounds = 0
    while go && rounds < 4 do
        rounds <- rounds + 1
        // Weight of the first color for each index
        let w = idx |> Array.map (fun i -> [| 1.0; 0.0; 2.0 / 3.0; 1.0 / 3.0 |][i])
        let aa, bb, ab = Array.sumBy (fun a -> a * a) w, Array.sumBy (fun a -> (1.0 - a) ** 2.0) w, Array.sumBy (fun a -> a * (1.0 - a)) w
        let det = aa * bb - ab * ab
        go <- false
        if abs det > 1e-9 then
            let solve f =
                let xa, xb = Array.fold2 (fun (p, q) a c -> p + a * f c, q + (1.0 - a) * f c) (0.0, 0.0) w px
                (xa * bb - xb * ab) / det, (xb * aa - xa * ab) / det
            let (r0, r1), (g0, g1), (b0, b1) = solve (fun (r, _, _) -> r), solve (fun (_, g, _) -> g), solve (fun (_, _, b) -> b)
            let n0, n1 = to565 (r0, g0, b0), to565 (r1, g1, b1)
            let i, e = fit px n0 n1
            if e < error then
                c0 <- n0
                c1 <- n1
                idx <- i
                error <- e
                go <- true
    // The first color must be the larger number: otherwise the block has 3 colors and transparency
    if c0 = c1 then c0, c1, Array.zeroCreate 16
    elif c0 > c1 then c0, c1, idx
    else c1, c0, idx |> Array.map (fun i -> i ^^^ 1)

/// Writes a square image (RGBA, 8 bits per channel) as a DXT1 .dds without mipmaps.
let write (rgba: byte[]) (size: int) (path: string) =
    if rgba.Length <> size * size * 4 then failwith $"The cover should have {size * size * 4} bytes, not {rgba.Length}"
    use w = new BinaryWriter(File.Create path)
    let header = Array.zeroCreate<int> 32
    header[0] <- 0x20534444                       // "DDS "
    header[1] <- 124
    header[2] <- 0x81007                          // caps, height, width, pixel format, linear size
    header[3] <- size
    header[4] <- size
    header[5] <- size * size / 2
    header[7] <- 1                                // one image
    header[19] <- 32
    header[20] <- 4                               // the format is the four letters that follow
    header[21] <- 0x31545844                      // "DXT1"
    header[27] <- 0x1000                          // texture
    header |> Array.iter w.Write
    for by in 0 .. 4 .. size - 4 do
        for bx in 0 .. 4 .. size - 4 do
            let px = Array.init 16 (fun i ->
                let p = ((by + i / 4) * size + bx + i % 4) * 4
                float rgba[p], float rgba[p + 1], float rgba[p + 2])
            let c0, c1, idx = encodeBlock px
            w.Write(uint16 c0)
            w.Write(uint16 c1)
            w.Write(idx |> Array.mapi (fun i v -> uint32 v <<< (2 * i)) |> Array.sum)
