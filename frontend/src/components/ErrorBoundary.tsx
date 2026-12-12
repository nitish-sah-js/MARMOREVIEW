import { Component, type ErrorInfo, type ReactNode } from "react";

interface Props {
  children: ReactNode;
  /** What the button does (the tests' own; the page reloads). */
  onReload?: () => void;
}

/**
 * Catches a component that throws while it renders. Without it React takes the whole
 * page down and the customer is left with a blank screen; with it the page says so
 * and offers a reload. The room's link is in the address bar, so a reload brings the
 * room back as it was.
 */
export class ErrorBoundary extends Component<Props, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error("the page failed to render", error, info.componentStack);
  }

  render(): ReactNode {
    if (!this.state.failed) return this.props.children;
    const reload = this.props.onReload ?? (() => window.location.reload());
    return (
      <main>
        <p className="error" role="alert">
          Something went wrong. Reload to pick up where you were.
        </p>
        <button type="button" onClick={reload}>
          Reload
        </button>
      </main>
    );
  }
}
