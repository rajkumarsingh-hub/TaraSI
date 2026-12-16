# Parallel video generation

## Current behavior

Category Videos offers Current flow and Parallel generation. Both retain separate
exports. Parallel generation uses the frozen project plan, durable leases,
resource admission and explicit recovery. Scene concurrency requires a
successful qualification on the local runtime and sufficient measured memory.
Otherwise Tara uses full clip rendering. Review and export follow the renderer;
required adjacent pairs and approval remain mandatory.

## Performance evaluation

Use **Run both flows** on a saved sample of at most six seconds. The comparison
runs sequentially and reports timings, execution mode and review results.
Qualify scene scheduling on the target hardware before drawing conclusions
about parallel scenes. Review scheduling separately probes two requests when
memory permits and retains serial execution if the probe is slower. Model
scores and memory estimates are approximate.

For an offline experiment, run:

```sh
.venv/bin/python scripts/benchmark_frame_metrics.py /path/to/video.mp4
```

This measures global luminance SSIM on 32×32 adjacent thumbnails. It can reveal
large visual changes, but cannot establish object provenance, identity or prompt
compliance. Compare its timings and flagged frames against human and vision
reviews on representative clips before considering any scheduling use. It does
not change approval or skip review.

## Remaining work

- Repeat qualified scene comparisons across representative projects and
  hardware; assess end to end time, memory, joins and human judged quality.
- Evaluate model residency and two pointer scheduling after collecting baselines.
- Calibrate visual scores and any thumbnail signals against labeled defects.
- Verify lip sync separately on the target runtime.

The [historical checkpoint log](docs/history/PARALLEL_VIDEO_GENERATION_STRATEGY.md)
contains the original contracts and implementation history.
