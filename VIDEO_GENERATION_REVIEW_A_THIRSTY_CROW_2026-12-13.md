# Video generation review: A Thirsty Crow

Date: 13 December 2026 (Asia/Kolkata)  
Result: video export succeeded; automatic local visual review was unavailable; manual visual inspection found substantial content issues.

## Code-flow issues fixed before the rerun

- The previous run failed after rendering because `review_video_file()` called `re.search()` without importing `re`. Added the missing import in `tara/video_review.py`.
- Pipeline phase updates could move backward, making “Load video model” appear to uncheck. Phase state now advances monotonically.
- Model loading had been reported as active for the entire renderer process. It now completes at the first render/denoise progress event (or process exit when no such event arrives).
- Frame-count progress and render ETA were carried into VAE decode even though rendering had ended. Decode now clears that stale estimate and reports the ETA as unavailable until a meaningful estimate exists. The frontend accepts a null frame estimate and displays the unavailable state.
- Built, installed, signature-verified, and relaunched `/Applications/Tara.app`. The macOS build succeeded; notarization was skipped because Apple notarization credentials were not configured.
- No tests were run.

## Rerun facts

- Saved project: **A Thirsty Crow**, in the **Recent** library.
- Export: [A-Thirsty-Crow-5ed06137.mp4](/Volumes/Projects/TaraSI/generated-items/videos/A-Thirsty-Crow-5ed06137.mp4)
- Container: MP4; H.264 video at 1024×576, 24 fps, 145 frames, approximately 6.04 seconds; AAC stereo audio at 48 kHz.
- Project settings shown in Tara: Cinematic, Landscape 16:9, 576p, 24 fps, 6 seconds; cast listed as Narrator and Crow.
- Total generation time in the run log: **660.753 seconds** (~11m01s). LTX render: **659.422 seconds**; model-load phase: **2.220 seconds**; export finalization: **0.478 seconds**.
- Render steps observed: prompt encoding (~62 seconds); an 8-step denoising pass (observed through 6/8); a higher-resolution 3-step denoising pass; VAE tiled decode; then the app moved to review and export. UI progress reached 68% during refinement, 75% on decode, and 78% on review before completion.
- The higher-resolution pass showed an inaccurate, nearly flat remaining-time estimate around 1m32s for several minutes. During decode, the corrected UI cleared the stale ETA and frame estimate. It then showed 145/145 rendered frames when review began.
- The preparation and model-load checklist items stayed complete while frame generation ran; the earlier model-load regression did not recur.
- Tara's automatic visual reviewer was configured as `llama.cpp:ggml-org--SmolVLM-256M-Instruct-GGUF-q8_0`, but its local request failed immediately with **connection refused**. The run log records `quality_status: unavailable`, no score, and 0 transitions checked. Tara still exported the video and reported completion. The `audio_score: 100` in that record is not evidence that the narration was listened to or understood.

## Manual visual inspection

I reviewed the generated video in Tara's player at the opening, around 2 seconds, around 4 seconds, and at the end. These are visible issues, not automated reviewer scores:

1. **Wrong aspect ratio:** the video is landscape 16:9 although the original story request specified 9:16.
2. **Requested setting was lost:** the brief asked for the crow to travel through jungle and hills, but the saved plan and final prompt place it in a dry grassy/arid field. The inspected footage looks like barren open land.
3. **Unintended crowd:** the frame around 2 seconds shows many human figures gathered around the pot. The prompt says the cast is closed, prohibits crowds and background people, and allows only the crow.
4. **Story beats are missing or unclear:** the plan opens with a cast introduction rather than showing the thirsty crow searching. The inspected footage shows a crow flying over a dry, open landscape. The low water level, pebble dropping/rising water, and drinking from the pot are not clearly shown in the sampled frames. The pot/crow/crowd at the 2-second frame appears as a blended or ghosted composite.
5. **Garbled burned-in captions:** sampled captions contain malformed, unreadable words. The project says subtitles were not requested, and the prompt explicitly says “No subtitles,” but caption-like text is burned into the picture. There is no selectable subtitle track in the output metadata.
6. **The moral is absent:** the five planned narration lines end with the crow quenching its thirst and flying away; none states a moral such as using wit and perseverance to solve a problem.
7. **The complete fable is compressed into six seconds:** four shots are allocated 1.5s, 1.5s, 2s, and 1s. This leaves little time to make the search, unreachable water, repeated pebble drops, rising water, drinking, and moral readable.
8. **Visual style and continuity:** the inspected video appears live-action-like/softly blurred rather than the requested polished stylized 3D. The crow's sampled close-up is soft and distorted. I did not inspect every frame, so this is limited to the reviewed samples.

The brief requested a calm male narrator. The saved file contains an AAC stereo audio stream and the plan specifies calm narration, but this inspection did not establish the voice's gender or tone acoustically. Those remain unverified.

## Overall assessment

The generation pipeline now gets through render and export without the prior missing-`re` failure, and its stage checklist behaves monotonically. The generated file is present and playable. However, automated frame review did not run because its local model endpoint refused the connection, and the exported video has major visual/prompt mismatches (aspect ratio, extra people, unreadable captions, incomplete story, and no explicit moral). The run therefore succeeded as an export, but it did **not** succeed as a faithful result for the requested story.
