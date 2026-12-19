import { Component, lazy, Suspense, type ComponentProps, type ReactNode } from "react";
import { ErrorState, Loading } from "./ui";

/**
 * Shows a short message and a Reload button when something under it fails to render, most likely a
 * chunk that didn't load (lecture wifi, or the app was redeployed while the page was open),
 * instead of leaving a blank screen.
 */
class LoadBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    if (this.state.failed)
      return <ErrorState message="This part of the page didn't load." retryLabel="Reload" onRetry={() => window.location.reload()} />;
    return this.props.children;
  }
}

/** Code that loads on demand: the loading state while it arrives, the Reload message if it can't. */
export function Lazy({ children, label }: { children: ReactNode; label?: string }) {
  return (
    <LoadBoundary>
      <Suspense fallback={<Loading label={label} />}>{children}</Suspense>
    </LoadBoundary>
  );
}

// CodeMirror is most of the app's weight. These load it on first use, so the join and login screens stay light.
const CodeEditorImpl = lazy(() => import("./CodeEditor").then((m) => ({ default: m.CodeEditor })));
const GapEditorImpl = lazy(() => import("./GapEditor").then((m) => ({ default: m.GapEditor })));

export function CodeEditor(props: ComponentProps<typeof CodeEditorImpl>) {
  return (
    <Lazy label="Loading the editor">
      <CodeEditorImpl {...props} />
    </Lazy>
  );
}

export function GapEditor(props: ComponentProps<typeof GapEditorImpl>) {
  return (
    <Lazy label="Loading the editor">
      <GapEditorImpl {...props} />
    </Lazy>
  );
}
