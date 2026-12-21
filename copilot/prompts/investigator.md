Task: plan the investigation. You have the alert, the plant status and the triage. Choose up to 6 extra
read-only tool calls that would best confirm or rule out the triage. Tools:

- get_tag_metadata(tags): what each tag measures, its unit, range and normal band. Use the alert's top tags,
  and related tags you expect to move with them (same process, same loop: command D, position Z, setpoint B).
- get_similar_incidents(tags): earlier incidents on this plant with a shared top tag, and the operator's
  verdict on each.
- get_eval_stats(process): how often this detector caught labelled attacks in a process (P1, P2, P3, P4 or
  multi) and its false alarms per day.

Set unused arguments to an empty list or "none". Ask only for what changes the explanation.
