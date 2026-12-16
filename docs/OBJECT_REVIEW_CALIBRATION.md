# Object review calibration

Use short windows from real exports, including clear unexplained appearances,
visible pickups, handoffs, occlusions and objects held from the first frame.
Ask people to label each window independently before inspecting model results.
Record disagreement as a separate origin and exclude it from human metrics.

Create a local JSON file with rows like:

```json
[{"path":"/path/to/export.mp4","start":0.8,"end":1.7,
  "label":"violation","origin":"human","human_score":20,
  "brief":"A child picks up a red ball."}]
```

`label` is `violation` or `coherent`; `human_score` is optional (0–100).
Use `origin` to distinguish human labels from assistant observations and
constructed controls. Keep private clips and label files outside the repository.

Run from the repository root with the local vision model available:

```sh
PYTHONPATH=. .venv/bin/python scripts/calibrate_object_review.py /path/to/labels.json
```

The report compares adjacent-pair and contextual verdicts, gives confusion
counts by origin, and reports score error and exploratory thresholds where
numeric ratings exist. Uncertain verdicts are reported separately. Use separate
held-out human labels before changing production thresholds; a single clip
cannot establish general accuracy. The script decodes and reviews locally.

For explicit human object labels, the report also fits a monotone coherence
estimate and measures Brier error with each clip held out in turn. Origins
must contain `human`; weak overall ratings and assistant labels are excluded.
The mapping is withheld until each class has at least five distinct clips.
The mapping is exploratory and is not automatically applied to Tara.

## Public reference labels

[RP-Bench](https://huggingface.co/datasets/RoboProbe/RPBench) provides human
object persistence labels and onset frames. Its annotations are CC BY 4.0;
credit RoboProbe when using them. The RoboMIND source videos used in our sample
are Apache 2.0. Other sources have different terms; see the benchmark's
[license](https://huggingface.co/datasets/RoboProbe/RPBench/blob/main/LICENSE.md).
Use the onset frame to select a window for positive examples. A zero persistence
label describes the whole clip. Robot manipulation is a different domain from
Tara's character animation, so validate any thresholds on human rated Tara clips
before using them for automatic approval.
