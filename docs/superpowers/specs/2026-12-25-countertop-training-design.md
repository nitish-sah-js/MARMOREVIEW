# Countertop training: the dataset and the first fine-tune

Date: 2026-12-25. Status: approved by Nitish on 2026-12-25.

## Intent

The label model misses the countertop in 4 of our 12 benchmark kitchens and finds about half in a
fifth (`docs/flaws.md` 5.5; 94 % of the countertop's wrong pixels are already wrong in the label
model's output). Two sets of rules failed on them. Nitish will upload about 100 kitchen photos,
correct them by hand in the app, and the label model is trained on them.

**Decided by Nitish:** countertop first, depth later; his own uploads, edited by hand; about 100
photos. Everything marked *(call)* is a proposal made here.

**Not goals:** replacing MoGe; a new editor; training from sellers' rooms; settling the ADE20K
licence question (a lawyer's; the dataset stays usable with another base model).

**It has failed if** more countertops are found but floors or walls get worse, tile appears on
tables and window sills, or the result is judged on kitchens it was trained on.

## Approaches

1. **Train now on the 7 trainable kitchens.** Only 2 are fully missed ones: proves little.
2. **Fix the export, collect about 100 kitchens, fine-tune the current label model** (**this one**).
3. **A separate countertop model on a commercially clean base.** More work and more photos. The
   dataset below is the same, so this stays open.

## What is wrong today (measured 2026-12-25)

- `export_training.py` writes one sample per *fix*, not per room. In the two fully missed kitchens
  outside the holdout (`6d5a1b02722a48d3`, `cf4c7cb817204e06`) the 4 wall samples label 98-100 % of
  the true countertop as something else, against 3 countertop samples.
- One of those 3 samples (a countertop saved a second time) ignores 80 % of the countertop: pixels
  the scan called OBJECT are left out unless an add loop drew them.
- `finetune_labeler.py` trains on the "sum" folding; the app labels with "top1", where only each
  query's best class counts.

## 1. What Nitish does, per photo (works today, no new code)

1. Signed in as the admin, upload the photo.
2. In *Fix a surface*, correct **every** surface: floor, walls, countertop. The countertop is its
   top and its front edge, without the sink, the hob or things standing on it.
3. *Menu* -> **This room is correct**. Only rooms saved this way are used. After a later fix, *Save again*.

Which photos: at least half with bare concrete or stone slabs, the ones the model misses. One photo
per kitchen where possible; several photos of one kitchen must be named, so they stay on one side of
the split. Only photos we have the right to train on.

## 2. The export: one sample per finished room

- New mode `--finished`: reads `storage/benchmark/rooms/*`, one sample per room.
- The label map: the corrected floor, then walls, then countertop on top where they overlap. A pixel
  the scan called floor / wall / countertop that the person left out is ignored (255). The rest keeps
  the scan's own label (object, ceiling, other). *(call)*
- Checked on the 24 non-holdout benchmark rooms: all 24 merge; on average 9.5 % of a photo is ignored.
- A room fixed again after it was saved is reported by name, not silently used.
- The 17 non-kitchen rooms among those 24 are included, so floors and walls are not forgotten. *(call)*
- The old per-fix export stays as it is. The depth points saved with a room are never exported:
  they are MoGe's output.

## 3. The split

- About 20 of the new kitchens are test rooms, about 80 are for training. *(call)*
- Drawn once, at random with a fixed seed, before the first training run, balanced between kitchens
  the scan found and kitchens it missed; written to `scripts/countertop_holdout.json`.
- The export, the fine-tune and the benchmark read it beside the old holdout, which does not change.

## 4. The training

- The loss must reward the *best class* being a countertop, as the app decides, not only the summed
  score. "top1" picks a class with a hard choice that gives no gradient across classes, so the
  switch is not a one-word change: the plan settles the exact loss, and a small test must show a
  "cabinet" region turning into "countertop" under the app's own labelling. *(call)*
- Image backbone frozen, on the 6 GB GPU with the server stopped. The script says this fits; it has
  never been run on real data.

## 5. The order

1. Build the export, the split and the loss, with tests.
2. A trial run on the 24 rooms we have: proves the pipeline runs, not that the model is better.
3. After Nitish's first 20 kitchens: export them and look at every label map, before the other 80.
4. All photos in: draw the split, train, judge.

## 6. When the new model is used

Judged by `scripts/benchmark.py` on the test kitchens and the old holdout, old model against new. All
of these, else the app keeps today's model *(call)*:

- more of the missed test kitchens have their countertop found (IoU at least 0.6);
- no test kitchen that worked before drops below 0.6;
- no new countertop in a room that has none;
- mean floor IoU and mean wall IoU each fall by no more than 0.01, in each of the two sets.

Added after the review of the code *(call)*: the countertops that worked before may lose at most 0.05
of their mean IoU (ten falling from 0.95 to 0.61 passed the rules above), and a test room fixed again
after it was saved must be saved again first.

About 20 test kitchens show a large gain, not a small one; the report gives the counts, not only a
percentage. Going back is unsetting `MARBLE_LABEL_MODEL`.
