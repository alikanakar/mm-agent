// Word-level captions from voice timing files: one chunk at a time (a sentence, at most `maxWords`),
// spoken words in the accent colour, upcoming words dimmed. Every visual value is a prop; no defaults beyond layout.
import React from "react";
import { useCurrentFrame, useVideoConfig } from "remotion";
import type { Track, Word } from "@/remotion/lib/voice-timeline";

type Chunk = { words: Word[]; start: number; end: number };

function chunks(words: Word[], max: number): Chunk[] {
  const out: Chunk[] = [];
  let cur: Word[] = [];
  for (const w of words) {
    cur.push(w);
    if (cur.length >= max || /[.?!:]$/.test(w.text)) {
      out.push({ words: cur, start: cur[0].start, end: cur[cur.length - 1].end });
      cur = [];
    }
  }
  if (cur.length) out.push({ words: cur, start: cur[0].start, end: cur[cur.length - 1].end });
  return out;
}

export type WordCaptionsProps = {
  tracks: Track[];
  /** Top edge of the caption row in px. */
  y: number;
  maxWidth: number;
  fontFamily: string;
  fontSize: number;
  fontWeight: number;
  color: string;
  accentColor: string;
  background: string;
  radius: number;
  maxWords?: number;
  /** Words to always show in the accent colour, e.g. the key noun of a beat. */
  keywords?: string[];
  /** Style override per speaker id, e.g. a counterpart's line on a dark pill. */
  speakerStyles?: Record<string, { color: string; accentColor: string; background: string }>;
};

export const WordCaptions: React.FC<WordCaptionsProps> = ({ tracks, y, maxWidth, fontFamily, fontSize, fontWeight, color, accentColor, background, radius, maxWords = 6, keywords = [], speakerStyles = {} }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const keys = keywords.map((k) => k.toLowerCase());
  for (const tr of tracks) {
    const local = frame - tr.at;
    const ch = chunks(tr.words, maxWords).find((c) => local >= c.start * fps - 3 && local <= c.end * fps + 8);
    if (!ch) continue;
    const st = (tr.speaker && speakerStyles[tr.speaker]) || { color, accentColor, background };
    return (
      <div style={{ position: "absolute", left: 0, right: 0, top: y, display: "flex", justifyContent: "center", pointerEvents: "none" }}>
        <div style={{ background: st.background, color: st.color, borderRadius: radius, padding: "0.35em 0.8em", fontFamily, fontSize, fontWeight, lineHeight: 1.25, maxWidth, display: "flex", flexWrap: "wrap", justifyContent: "center", gap: "0.3em", boxShadow: "0 2px 10px rgba(11,15,30,0.08)" }}>
          {ch.words.map((w, i) => {
            const on = local >= w.start * fps;
            const key = keys.some((k) => w.text.toLowerCase().replace(/[^a-z0-9]/g, "").startsWith(k));
            return (
              <span key={i} style={{ color: on && key ? st.accentColor : st.color, opacity: on ? 1 : 0.4 }}>
                {w.text}
              </span>
            );
          })}
        </div>
      </div>
    );
  }
  return null;
};
