// Keeps the rest of the app alive when the 3D view cannot start (no WebGL, or its file did not download).
import { Component, type ReactNode } from "react";

export class SceneGuard extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="empty" role="status">
        <p>The 3D view could not start here. The machine list and alerts still work.</p>
        <button className="btn" onClick={() => window.location.reload()}>
          Try again
        </button>
      </div>
    );
  }
}
