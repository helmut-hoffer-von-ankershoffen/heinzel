// The menu bar page's error boundaries (owner report of 2026-12-08, 0.9.77: "The calendar and widgets did not draw").
// Without them one exception while rendering, e.g. an answer of an unexpected shape arriving after the page said
// "ready", unmounts the whole page: the column is blank and the host can only say that nothing drew. A part that fails
// now says so in its own place and the others keep drawing; a failure outside the parts tells the host why
// (`{ type: "failed" }`), so its card names the error and "Try again" loads the page afresh.
import { Component, type ErrorInfo, type ReactNode } from "react";
import { t } from "@/i18n";
import { postToHost } from "./menuBarHost";

/** The error as one short line: its name and message, never a stack. */
export function failureText(error: unknown): string {
  const text = error instanceof Error ? `${error.name}: ${error.message}` : String(error);
  return text.replace(/\s+/g, " ").trim().slice(0, 300);
}

/** `report`: the host is told (its card then names the error and offers Try again); `main`: the page's own root. */
type Props = { name: string; report?: boolean; main?: boolean; children: ReactNode };
type State = { failure: string | null };

/** One part of the page (`name`) that keeps a rendering error to itself and says so in its place. */
export class MenuBarBoundary extends Component<Props, State> {
  state: State = { failure: null };

  static getDerivedStateFromError(error: unknown): State {
    return { failure: failureText(error) };
  }

  componentDidCatch(error: unknown, _info: ErrorInfo) {
    console.error(error);
    if (this.props.report) postToHost({ type: "failed", message: failureText(error) });
  }

  render() {
    const { failure } = this.state;
    if (failure === null) return this.props.children;
    const text = t("calendar.window.partFailed", { part: this.props.name, reason: failure });
    const part = (
      <section
        aria-label={this.props.name}
        data-failed={this.props.name}
        className="rounded-xl border border-border bg-card p-3 text-sm"
      >
        <p role="alert">{text}</p>
      </section>
    );
    return this.props.main ? <main className="p-3 text-ui text-foreground">{part}</main> : part;
  }
}
