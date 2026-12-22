Task: write the explanation the operator will read. Use only the data blocks below; each has a source id
(T1, T2, ...). Fill every field:

- summary: at most three sentences and 600 characters: what is abnormal, where, and how sure we are.
- processes and tags: the processes and up to 8 tag names the explanation is about, each once.
- evidence: up to 8 short claims of at most 300 characters, each citing the source ids whose data holds its
  numbers.
- cause: the class, your confidence (low, medium or high) and the reasoning in a sentence or two, at most 400
  characters. The triage is a first guess; change it if the evidence says otherwise.
- priority: high, medium or low.
- checks: up to 5 things the operator can check, each at most 200 characters and starting with Check,
  Compare, Confirm, Inspect, Review, Verify, Watch, Ask, Look or Escalate. Never an action on the plant. If the
  cause is possible_cyberattack, one check starts "Escalate to OT security" and names the evidence to hand over;
  never judge whether an incident is reportable under a regulation, that is the security team's call.
- similar incidents: if get_similar_incidents found earlier alarms, say how they ended (the operator's
  verdict) and how close the match is (which tags they share); if it found none, do not invent any.
- rule_out: what observation would rule the cause out, or for unknown, what data would resolve it. At most 400
  characters.
