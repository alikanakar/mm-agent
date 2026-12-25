// Remotion CLI config for mm-agent. Scenes live in projects/<p>/output/<item>/work/scene/ and are
// passed to the CLI as the entry point; the shared library lives in tools/remotion/mm/, imported as "@/mm/...".
import { Config } from "@remotion/cli/config";
import path from "node:path";

Config.setVideoImageFormat("png");
Config.setOverwriteOutput(true);
// Remotion's downloaded Chrome Headless Shell crashes on this machine ("Target closed"); the system Chrome renders fine.
Config.setBrowserExecutable("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome");
Config.overrideWebpackConfig((cfg) => {
  const root = path.resolve(process.cwd(), "tools/remotion"); // __dirname here is @remotion/cli, not the repo
  const alias = {
    ...(cfg.resolve?.alias ?? {}),
    // "@/..." resolves into tools/remotion; the shared library is "@/mm/...".
    "@/remotion": root,
    "@": root,
  };
  return { ...cfg, resolve: { ...cfg.resolve, alias } };
});
