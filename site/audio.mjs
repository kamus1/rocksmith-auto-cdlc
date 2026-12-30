// Audio for the game: what cdlc/audio.py does with ffmpeg, with the browser's own decoder.
// decodeAudioData only exists in the page, not in workers.

const RATE = 48000;

/** Decodes an audio file (ArrayBuffer) at 48 kHz, two channels at most. */
async function decode(data) {
  const audio = await new OfflineAudioContext(2, 1, RATE).decodeAudioData(data);
  if (audio.numberOfChannels <= 2) return audio;
  const mix = new OfflineAudioContext(2, audio.length, RATE);
  const source = mix.createBufferSource();
  source.buffer = audio;
  source.connect(mix.destination);
  source.start();
  return mix.startRendering();
}

/** Audio file (ArrayBuffer, any format the browser plays) → 48 kHz stereo 16-bit WAV with padSeconds of silence first. */
export async function toWav(data, padSeconds) {
  const audio = await decode(data);
  const pad = Math.round(padSeconds * 1000) * (RATE / 1000);
  const frames = pad + audio.length;
  const wav = new ArrayBuffer(44 + frames * 4);
  const view = new DataView(wav);
  const text = (at, s) => [...s].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
  text(0, "RIFF");
  view.setUint32(4, 36 + frames * 4, true);
  text(8, "WAVEfmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);            // PCM
  view.setUint16(22, 2, true);            // channels
  view.setUint32(24, RATE, true);
  view.setUint32(28, RATE * 4, true);     // bytes per second
  view.setUint16(32, 4, true);            // bytes per frame
  view.setUint16(34, 16, true);           // bits
  text(36, "data");
  view.setUint32(40, frames * 4, true);
  const pcm = new Int16Array(wav, 44);
  const scale = 32768 * (audio.numberOfChannels === 1 ? Math.SQRT1_2 : 1);     // mono: 3 dB less in each channel, like ffmpeg
  for (let c = 0; c < 2; c++) {
    const samples = audio.getChannelData(Math.min(c, audio.numberOfChannels - 1));
    for (let i = 0, o = pad * 2 + c; i < samples.length; i++, o += 2)
      pcm[o] = Math.max(-32768, Math.min(32767, Math.round(samples[i] * scale)));
  }
  return new Uint8Array(wav);
}
