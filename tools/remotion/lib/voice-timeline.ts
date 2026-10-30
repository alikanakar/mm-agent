// Scene timeline derived from ElevenLabs word timings (the <name>.words.json next to each voice file).
// Nothing is guessed: a scene lasts lead + last word end + tail; cues come from the words themselves.

export type Word = { text: string; start: number; end: number };
export type Track = { file: string; words: Word[]; at: number; speaker?: string };
export type SceneDef = { id: string; tracks: Track[] };
export type Scene = SceneDef & { from: number; duration: number };

export const sec = (s: number, fps: number) => Math.round(s * fps);

/** Drop the expression tag; join a spoken URL ("host dot co") back into one caption word. */
export function spoken(ws: Word[]): Word[] {
  const out: Word[] = [];
  for (const w of ws) {
    if (/^\[.*\]$/.test(w.text)) continue;
    const prev = out[out.length - 1];
    const host = out[out.length - 2];
    if (prev && host && /^dot$/i.test(prev.text)) {
      out.splice(-2, 2, { text: `${host.text}.${w.text}`, start: host.start, end: w.end });
      continue;
    }
    out.push(w);
  }
  return out;
}

export const endOf = (ws: Word[]) => (ws.length ? ws[ws.length - 1].end : 0);

export function buildScenes(defs: SceneDef[], fps: number, tailSeconds = 0.5): { scenes: Scene[]; total: number } {
  let t = 0;
  const scenes = defs.map((d) => {
    const last = Math.max(...d.tracks.map((tr) => tr.at + sec(endOf(tr.words), fps)));
    const s = { ...d, from: t, duration: last + sec(tailSeconds, fps) };
    t += s.duration;
    return s;
  });
  return { scenes, total: t };
}

/** Frame inside the scene when the word starting with `needle` is spoken (nth occurrence, 0-based). */
export function at(track: Track, needle: string, fps: number, offsetFrames = 0, nth = 0): number {
  const n = needle.toLowerCase();
  let seen = 0;
  for (const w of track.words) {
    if (w.text.toLowerCase().replace(/^[^a-z0-9]+/, "").startsWith(n)) {
      if (seen === nth) return track.at + sec(w.start, fps) + offsetFrames;
      seen++;
    }
  }
  // Not found: fall back to the track start, and say so. The render tool collects these lines into its result.
  if (typeof console !== "undefined") console.warn(`[cue-miss] "${needle}" (occurrence ${nth}) not in ${track.file}; using the track start`);
  return track.at + offsetFrames;
}

/** Absolute frame windows in which someone speaks, for ducking a music bed. */
export function voiceWindows(scenes: Scene[], fps: number): [number, number][] {
  return scenes.flatMap((s) => s.tracks.map((tr) => [s.from + tr.at, s.from + tr.at + sec(endOf(tr.words), fps)] as [number, number]));
}

/** Bed volume for a frame: `high` outside speech, `low` inside, ramped over `ramp` frames. */
export function duck(frame: number, windows: [number, number][], high: number, low: number, ramp = 8): number {
  let near = 0;
  for (const [a, b] of windows) {
    const d = frame < a ? a - frame : frame > b ? frame - b : 0;
    near = Math.max(near, 1 - Math.min(d, ramp) / ramp);
  }
  return high - (high - low) * near;
}
