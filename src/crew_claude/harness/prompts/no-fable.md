# No Fable in this session

The user started this session with `crew-claude --no-fable`, and no request of it goes to a Fable model. The model
table above holds for this session: the levels and agents stay as they are, and `runs.jsonl` records the models
that ran. When the user asks for Fable, say that this session has none and that a start without `--no-fable` has
it, and start no agent for that request until they decide.
