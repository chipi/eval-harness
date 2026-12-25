# ADR-0034 — A judge sees an output as its reader does

**Status:** Accepted (owner, 2026-12-21)
**Date:** 2026-12-21
**Detail:** [ADR-0001](ADR-0001-judge-scorers.md) (the judge protocol), [RFC-023](../rfc/RFC-023-labels-and-references.md) (sheets filled elsewhere)

## Context

`evh scorer judge` sent a judge each arm's stored output as it was stored. A system whose output is a structure the
product renders (eval's summary cup, 2026-12-21: `{"title": …, "bullets": […]}`, sometimes cut mid-bullet or missing its
closing `]}`, which the product's parser repairs) had its judges read the raw structure, while its readers read the
rendered title and bullets. The judge and the reader judged different objects. A person judging the same outputs in a
blind sheet (`evh sheet export --fill pick|scores`) read the raw structure too.

## Decision

**An adapter may define `judge_view(output) -> str`**: the output as its reader sees it. Where an output is shown to
someone judging it, it is shown through the view of the adapter the run recorded:

- `evh scorer judge` reads each arm's outputs through it (`read_outputs`), so the judges' messages hold the view;
- a blind sheet's columns hold the view, and its key hashes that text, so `evh sheet import` checks the cell a person
  judged.

A view that raises or gives no text is refused (`invalid-file`), naming the run and the item: a judge shown the stored
output in its place would judge another object than the rest of the set. An adapter with no `judge_view`, or one that
cannot be imported here, shows the output as stored, as before.

**The judging set's identity holds the view.** A set already hashes each arm's outputs as the judge is shown them
(`outputs_sha256`), so a view gives the set another id and its verdicts are never mixed with verdicts on the stored
text. The arm also records `judge_view: true`; a set of outputs judged as stored records nothing new and keeps its id.
The view's code is not hashed: an edit that leaves every view's text the same judges nothing again.

**Everything else reads the stored output.** A metric (`score`, `evh run rescore`), a label made from a run's outputs
(`evh label from-run`), a label sheet and the decision a sheet shows (`decision(output)`) are about what the system
returned, not how it is read.

## Amended 2026-12-25

The commands are written as they are typed now: `evh scorer judge` was `judge-score`.

## Consequences

- An adapter that adds `judge_view` gets new judging sets for its arms on the next `evh scorer judge`, and pays for their
  verdicts once; those already stored stay, under their old sets.
- A judge's validation against people is unchanged: it is measured on the source's outputs, not a run's.
- Not done: the view in the inspector's and the Workbench's sheet columns, which still show the decision or the stored
  output.
