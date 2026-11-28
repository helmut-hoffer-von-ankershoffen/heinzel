# Service composition ownership

`ServiceSet` supplies instances or lazy factories through the existing kernel resolver. Instances win over
factories; factory results live in one kernel and an explicit `bind` replaces that kernel's resolved value.
The original constructor and default behavior remain available.

Core owns prompt validation, preset handling, scripted prompts, silent progress and event emission in
`services/core/_prompter.py` and `_progress.py`. Historical kernel imports re-export the same objects, including
class serialization names. Composition imports the implementations directly. Heads still own rendering and input.
Secrets remain unkeyed, never preset or retained as answers, and scripted transcripts redact them.

## Exceptions that may only shrink

- `_compose._current_user` stays lazy and reads trusted user configuration. Moving identity requires preserving
  its home-relative state selection and proving that project configuration cannot redirect identity storage.
- Credentials and approval remain with their existing owners. Extraction needs explicit storage and approval
  ports with equivalent caller authority; generic host overrides must not manufacture that authority.
- Local web runtime stays in place: origin replacement and session registration share a lock and revocation
  callback. Moving it needs concurrent registration/revocation parity, not merely endpoint model parity.
- Installation composition remains with the installation lane; session storage retains its existing service owner.

Do not expand these exceptions to add new business behavior to kernel facades. The identity/parity tests check
exports, serialized class paths, kernel-local defaults, lazy factories, instance precedence and later rebinding.
