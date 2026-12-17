import React from "react";

// Any render error shows this card instead of a blank white page.
export default class ErrorBoundary extends React.Component {
  state = { error: null };

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    console.error("VoltBay page error:", error, info?.componentStack);
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="card" style={{ maxWidth: 480, margin: "15vh auto", padding: 24, textAlign: "center" }}>
        <h3>😕 Something went wrong on this page.</h3>
        <p className="muted">Your chats are safe.</p>
        <button onClick={() => location.reload()}>🔄 Reload</button>
      </div>
    );
  }
}
