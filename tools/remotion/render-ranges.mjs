// One render process: open one browser, render a list of frame ranges from a pre-made bundle, one segment file per range.
// Called by tools/render.py, several at once. Arguments: one JSON object.
//   {serveUrl, composition, out, gl, props, ranges: [[a,b],...], crf, probe}
// probe:true prints the composition's duration and fps and exits.
// Prints one JSON line per event: {probe}, {done:[a,b], seconds}, {misses:[...]} and exits 0; errors exit 1 with {error}.
import { openBrowser, renderMedia, selectComposition } from "@remotion/renderer";

const args = JSON.parse(process.argv[2]);
const pad = (n) => String(n).padStart(6, "0");
const chromiumOptions = args.gl ? { gl: args.gl } : {};
const say = (o) => process.stdout.write(JSON.stringify(o) + "\n");

try {
  const browser = await openBrowser("chrome", { chromiumOptions });
  // several processes load the same bundle at once, so the root may take longer than the default 30 s to appear
  const timeoutInMilliseconds = args.timeoutMs ?? 180000;
  const composition = await selectComposition({ serveUrl: args.serveUrl, id: args.composition, inputProps: args.props || {}, puppeteerInstance: browser, chromiumOptions, timeoutInMilliseconds });
  if (args.probe) {
    say({ probe: { durationInFrames: composition.durationInFrames, fps: composition.fps, width: composition.width, height: composition.height } });
    await browser.close({ silent: true });
    process.exit(0);
  }
  const misses = new Set();
  for (const [a, b] of args.ranges) {
    const t0 = Date.now();
    await renderMedia({
      composition,
      serveUrl: args.serveUrl,
      codec: "h264",
      crf: args.crf ?? 18,
      imageFormat: "jpeg",
      muted: true,
      frameRange: [a, b],
      inputProps: args.props || {},
      outputLocation: `${args.out}/${pad(a)}-${pad(b)}.mp4`,
      puppeteerInstance: browser,
      chromiumOptions,
      timeoutInMilliseconds,
      onBrowserLog: (log) => { if (/\[cue-miss\]/.test(log.text)) misses.add(log.text.trim()); },
    });
    say({ done: [a, b], seconds: Math.round((Date.now() - t0) / 100) / 10 });
  }
  await browser.close({ silent: true });
  say({ misses: [...misses] });
  process.exit(0);
} catch (e) {
  say({ error: String(e && e.stack ? e.stack.split("\n").slice(0, 6).join(" | ") : e) });
  process.exit(1);
}
