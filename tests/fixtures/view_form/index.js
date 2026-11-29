// A fixture view for tests/e2e/view_form_submit_test.py: one text field sent to a private mutation through the
// view SDK's `submit(action, values)`. The app shows the call, asks, and settles the promise with the result, or
// rejects it when the person cancels. No bundler: React comes from the SDK.
export default function createView(sdk) {
  const h = sdk.React.createElement;
  const { useState, useId } = sdk.React;
  return function FormDemo({ submit }) {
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
    return h(
      "section",
      { "aria-labelledby": `${id}-title` },
      h("h2", { id: `${id}-title` }, "Form demo"),
      h(
        "form",
        { onSubmit: send },
        h("label", { htmlFor: `${id}-text` }, "Message"),
        h("input", { id: `${id}-text`, value: text, onChange: (event) => setText(event.target.value) }),
        h(sdk.Button, { type: "submit", disabled: !text.trim() }, "Send"),
      ),
      h("p", { role: "status" }, outcome),
    );
  };
}
