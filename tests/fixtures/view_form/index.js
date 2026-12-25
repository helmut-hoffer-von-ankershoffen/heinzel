// A fixture view for tests/e2e/view_form_submit_test.py: one text field sent to a private mutation through the
// view SDK's `submit(action, values)`. The app shows the call, asks, and settles the promise with the result, or
// rejects it when the person cancels. A note under it saves on a click, or on the key its button names (K); the button
// says with "…" when that press would ask first.
// No bundler: React comes from the SDK.
export default function createView(sdk) {
  const h = sdk.React.createElement;
  const { useState, useId } = sdk.React;
  return function FormDemo({ submit, pressDoes }) {
    const id = useId();
    const [text, setText] = useState("");
    const [outcome, setOutcome] = useState("");
    const send = async (event) => {
      event.preventDefault();
      try {
        const result = await submit("send", { text });
        setOutcome(`Result: ${JSON.stringify(result)}`);
      } catch (error) {
        setOutcome(`Rejected: ${error?.message ?? "unknown"}`);
      }
    };
    const keep = async () => {
      try {
        const result = await submit("keep", { text: "The note" });
        setOutcome(`Kept: ${JSON.stringify(result)}`);
      } catch (error) {
        setOutcome(`Rejected: ${error?.message ?? "unknown"}`);
      }
    };
    const words = pressDoes("keep") === "asks" ? "Keep it…" : "Keep it";
    const key = (event) => event.key === "k" && !event.target.closest("input") && void keep();
    return h(
      "section",
      { "aria-labelledby": `${id}-title`, onKeyDown: key },
      h("h2", { id: `${id}-title` }, "Form demo"),
      h(
        "form",
        { onSubmit: send },
        h("label", { htmlFor: `${id}-text` }, "Message"),
        h("input", { id: `${id}-text`, value: text, onChange: (event) => setText(event.target.value) }),
        h(sdk.Button, { type: "submit", disabled: !text.trim() }, "Send"),
      ),
      h("p", { tabIndex: -1 }, "The note"),
      h(sdk.Button, { type: "button", "aria-keyshortcuts": "K", onClick: keep }, words),
      h("p", { role: "status" }, outcome),
    );
  };
}
