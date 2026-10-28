// Placeholder root for the remotion-ui CLI, which patches a Root.tsx when it installs a composition.
// mm-agent does not render from here: every item's work/scene/index.tsx is its own entry point.
import { registerRoot } from "remotion";

const Root = () => null;

registerRoot(Root);
