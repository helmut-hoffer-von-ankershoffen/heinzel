// A question this app can't draw, such as one of a newer hz, keeps its trouble to itself: one line stands in its place,
// and the chat, the page and Today around it stay as they are.
import { Component, type ReactNode } from "react";
import { t } from "@/i18n";

export const Unreadable = ({ name }: { name: string }) => (
  <p role="alert" className="rounded-lg border border-border bg-card p-3 text-sm">
    {t("jobs.ask.unreadable", { name })}
  </p>
);

/** `of`: which text it holds; another one under the same card is tried afresh. */
type Props = { name: string; of?: string; children: ReactNode };
type State = { failed: boolean; of?: string };

export class AskBoundary extends Component<Props, State> {
  state: State = { failed: false, of: this.props.of };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  static getDerivedStateFromProps({ of }: Props, state: State): State | null {
    return of === state.of ? null : { failed: false, of };
  }

  componentDidCatch(error: unknown) {
    console.error(error);
  }

  render() {
    return this.state.failed ? <Unreadable name={this.props.name} /> : this.props.children;
  }
}
