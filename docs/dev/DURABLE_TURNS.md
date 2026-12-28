# Durable turn engine

The first engine slice implements one bounded Pydantic turn with typed output and per-node checkpoints
([ADR 0050](../adr/0050-pydantic-ai-runs-a-turn-a-coding-agent-is-a-handoff.md),
[ADR 0067](../adr/0067-hz-owns-sessions-across-pydantic-and-native-cli-turns.md)). It is an internal foundation: the
session application service supplies durable storage and effective grants. This slice alone adds no chat command,
schedule, external write, native CLI route or subscription bridge.

`run_turn` accepts an already policy-checked `Model`, instructions, turn identity, limits, optional saved
`Conversation` and a checkpoint sink. It builds a fresh `Agent`, executes the graph one node at a time, and calls
the sink after each completed node. Checkpoints include their format and engine pin, context hash, node and step,
and terminal typed status and outcome. Model messages and usage serialize through the pinned
`ConversationTypeAdapter`; they belong in a private turn body. The spine stores metadata and its body hash.

The sink must save and fsync the body, then append the corresponding checkpoint before returning. A sink failure
stops the turn and escapes to the caller. It never becomes a successful or ordinary model-failure result. Before
resuming, the service must verify the body against the saved hash. The engine does not guess that a missing or
altered body is safe to replay.

Resume uses an explicitly validated `EngineCheckpoint`, including its terminal result; a bare Conversation is
history, not proof that a graph step completed. A crash after the final checkpoint therefore returns the saved
outcome without a second model call, even when the caller never saved a separate result. A changed identity,
instructions, contract context, model or limit refuses that continuation. Starting a new turn keeps portable visible
messages but resets its usage baseline; resuming the same turn preserves usage. This is not a general exactly-once
graph or external-effect guarantee. Adding executable tools requires the replay policy and effect ledger before
claiming recovery across their boundaries.

The closed `Outcome` contains a short report, optional draft, lessons, proposed contract amendment, question and
summary. Unknown fields and coercion of truthy numbers into postconditions are refused. A draft names its contract
version and every checked postcondition. A mismatched version fails; an unmet postcondition skips placement. A
question ends the turn in `waiting`, with no live model process. Neither a draft nor an amendment authorizes an
effect: the application service still checks the approved contract and uses its proposal and effect gate.

Request, output-token, total-token and time limits are mandatory. A cost bound also requires an adapter that reports
priced usage; adapter policy must refuse a hard monetary limit it cannot enforce. The engine preserves the response
and billed usage when the library raises a token or cost limit before completing its normal response append.
Request counts and usage travel in `Conversation` across continuation. Model validation retries consume the same
limits. An unpriced response under a requested cost bound ends `budget`, never `completed`, and retained unpriced
usage refuses a capped continuation before another request. Preflight pricing still belongs to the adapter: the
engine cannot know an omitted response price before that response arrives. A timeout saves completed state;
external task cancellation saves its available snapshot and re-raises the
cancellation so task groups and shutdown retain their semantics.

A person's own chat turn runs through `run_long_turn` (`_long_turn.py`), which always ends with an answer. The work
gets one request and one minute less than the turn has. When a bound ends it, the model gets that request, without any
tool, to say what is done and what is left; when the token cap, a failing provider or an invalid answer rules that
out, hz writes the closing answer from its own record of the turn. The reply's `status` and `ending` say why it ended
early, and the next message works at once. The person sets the bounds in `[heinzel]`: `chat_requests` (40),
`chat_minutes` (10) and `chat_history_kb` (48). One model request may take four minutes, a turn may make four tool
calls per request, and the same call with the same arguments five times in a row ends the work. The cap of 1M tokens
on a plugin's model is no setting. Until a tool has run nothing can be uncertain, so whatever ends such a turn, a
changed access included, is said in its answer. Once one has, a turn whose access, model or owner changed still ends
without an answer. Schedules and drafts keep the limits they were approved with.

A person stops an answer with the button in the place of Send, with Escape, or with `stop-chat-turn` (`_turn_stop.py`,
`_stop_now.py`), from the moment the message is accepted. The wish is one record in the control journal, so it never
waits for the turn's lock and reaches a turn in any process: one in the same process hears of it at once, any other
looks for it five times a second. A message whose turn has not begun, because hz still prepares it or because it waits,
gets its end from the Stop itself; the turn looks for one under the journal's lock before it starts, so no AI is asked
for it. A turn that has begun begins nothing new, drops the model request and every read, and closes with what was
written, marked as stopped. Claude Code gets 0.05 seconds to end by itself, since it takes more than two when it is only
asked to. A change that has begun is waited for, 60 seconds at most; one that never comes back is named in the answer as
unknown and never repeated. `stop-chat-turn` returns the ended answer, or names the change that ends first, and the next
message waits for it. Whoever may write in the conversation may stop it, an agent may not. A web server that stops or
restarts ends its turns the same way, but it waits two seconds at most for a change, since a server that quits is gone
after five.

A turn that hz was cut off in goes on when it had only looked (`_go_on.py`). The record of each call says whether its
tool only reads, as the tool declares (`looks` in `interactive.tool`). When all of them do, asking for the answer again
takes the turn up from its last kept step, `interactive.went-on` counts it, and a call that was cut off is told as cut
off. That holds five times and for a day; the numbers of calls and steps go on, and so does what it is bound by because
of what it had read. `chat-turn-state` says `goes_on`, and the page then asks by itself, three times when hz never comes
to begin. Each time has the limits of a whole turn. A turn that ends because hz restarts in order leaves no answer when a
page waits for it, and goes on the same way. One call that may have changed something, or an outside tool without an end,
and the person decides.

What a person writes while their Heinzel works (`when_busy: steer`) reaches it at its next step (`_steer.py`). Before
each request to the AI the turn reads what is new in the control journal. Under the journal's lock it gives such a
message a short reply of its own, whose `heard_in` names the turn, and puts the words behind the results of the calls
that have ended. Each accepted message so keeps exactly one end. The stream says `heard`. A message with files, one
that a link brought, and one that came after the last request wait for their own turn.

A page asks for the answer to each message that waits. Four seconds after an answer has ended, when no page has asked,
hz begins the next one itself (`_next_in_line.py`), with the rights of the call that asked for the last, and as one that
nobody watches (ADR 0193). So what was typed before a phone was put away is answered. After a Stop it begins nothing
that was written before: the person says what comes next. After each start hz looks once for messages of the last day
that wait first in their chat and have no answer under way, and takes them up in the same way (`_taken_up.py`), as the
owner of this hz. An answer hz was cut off in goes on in that way too when no page has asked for it, unless it had read
something of the person's data: they may have allowed that for this once.

What such a turn sends stays within bounds too (`_turn_bounds.py`). Above 160 KB of messages every tool result but the
newest becomes one line at once: what was called, whether it worked and how large its answer was. Only a look-up is
offered again; the line of a change says that it is done, and a proposal keeps its own words. That beginning then
stays the same, word for word, until the next such step, so a provider's prompt cache holds in between. A request the
model still refuses for its size is shortened once more and sent once more. Checkpoints keep every result whole.

Earlier messages go to the model word for word as long as they fit into `chat_history_kb`. When they no longer do, the
turn's own model sums up all but the newest half first, in one request without tools (`_turn_summary.py`). The summary
is kept as `interactive.summary` in the control journal, private like the messages, and later turns send it in front
of the messages that follow it, as data and never as a word of hz. The next one is due only when those outgrow the
room again; it reads the last summary and what came since. The saved conversation is not touched (ADR 0122). A summary
begins with what is still open and gets a quarter of the room, so the turn asks for no more characters than fit into
that in the conversation's own script; one that is cut all the same says that something is missing. It may take a
minute, its tokens count against the turn's cap, and if it fails the newest messages go alone and the next four turns
do not ask again. An answer that ended early is followed by the names of the steps it had made, so "Go on" need not
begin anew.

While a turn works, `chat-turn-state` says which step it is at, what that step does and for how long the turn has run;
`chat-turn-steps` lists every step (`_turn_progress.py`). The words are each operation's own title, looked up when they
are read: the journal keeps names and outcomes only, never arguments (ADR 0162).

The shared session models describe one stable hz-owned identity, message pagination, durable inbox requests and
acknowledgements, question revisions, versioned contract artifacts, exact action previews and personal appearance.
Heads must use one application service, never make their own transcript or infer recipients from role labels.
Unspecified personal hat, shirt and beard values preserve the installed palette and age-derived defaults.
Approval proofs are private execution inputs, absent from snapshots and renderer blocks.

The tests use `FunctionModel`, with model requests globally disabled. They cover typed retries, postconditions,
checkpoints, exact serialization, caps across continuation, timeout, external cancellation and checkpoint failures.
No test calls a paid model. The exact `pydantic-ai-slim` pin is deliberate: changing the dependency requires
reviewing and passing these serialization and behavior fixtures.
