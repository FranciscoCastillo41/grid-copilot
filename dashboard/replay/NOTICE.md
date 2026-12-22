# The recording

`recording.json` holds the alarms this project's detector and alert service raised on the five test files of HAI
21.03, the start and end of the twelve labelled attacks in the last one, and the readings inside those alarms. For the
alarms that play it also holds the score and the top three tags second by second, from 10 minutes before to 5 minutes
after, and every tag once in ten seconds, rounded to four digits, for the plant diagram. The detector (ADR 0029) was
built with these attacks in view, so its catches here are not a blind test. Made by `just record-replay`; not edited by hand.
`drafts.json` holds example explanations prepared in advance. They are not the output of the copilot's model, which has
not run on this data.

Source: HAI dataset, <https://github.com/icsdataset/hai> (commit `2a814ce`), by the Affiliated Institute of ETRI.
Licence: [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). `recording.json` is derived from that data
and is shared under the same licence.
