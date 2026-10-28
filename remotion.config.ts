// Remotion CLI config for mm-agent. Scenes live in projects/<p>/output/<item>/work/scene/ and are
// passed to the CLI as the entry point; shared components (remotion-ui copies) live in tools/remotion/{primitives,scenes,compositions,lib,hooks}, imported as "@/...".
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
    // remotion-ui writes imports as "@/remotion/<kind>/..." and "@/compositions/..."; both resolve into tools/remotion.
    "@/remotion": root,
    "@": root,
  };
  return { ...cfg, resolve: { ...cfg.resolve, alias } };
});
