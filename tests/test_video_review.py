import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tara.video_review import VideoReviewError, _request_pairwise_review, adjacent_frame_batches, anomaly_windows, replace_best_regions, review_video_file, score_for_window, stitch_best_regions


class FrameReviewHelpersTests(unittest.TestCase):
    def test_invalid_batch_sizes_and_video_metadata_return_empty_windows(self):
        self.assertEqual(adjacent_frame_batches(1), [])
        self.assertEqual(adjacent_frame_batches(5, 1), [])
        self.assertEqual(anomaly_windows([{"frame": 1}], fps=0, frame_count=10), [])
        self.assertEqual(anomaly_windows([{"frame": 1}], fps=24, frame_count=0), [])

    def test_adjacent_batches_cover_every_transition_without_gaps(self):
        for frame_count in (2, 3, 4, 5, 8, 13):
            batches = adjacent_frame_batches(frame_count)
            transitions = [pair for batch in batches for pair in zip(batch, batch[1:])]
            self.assertEqual(transitions, list(zip(range(frame_count - 1), range(1, frame_count))))

    def test_anomalies_expand_to_temporal_context_and_merge_overlapping_windows(self):
        windows = anomaly_windows([
            {"frame": 80, "confidence": 0.97, "evidence": "A limb disappears."},
            {"frame": 90, "confidence": 0.99, "evidence": "The subject merges."},
            {"frame": 300, "confidence": 0.98, "evidence": "Subject count changes."},
        ], fps=24, frame_count=721)
        self.assertEqual(len(windows), 2)
        self.assertLessEqual(windows[0]["start_frame"], 9)
        self.assertGreaterEqual(windows[0]["end_frame"], 13)
        self.assertEqual(windows[0]["confidence"], 0.99)
        self.assertEqual(windows[0]["start_frame"], 9)
        self.assertEqual(windows[0]["start_pixel_frame"], 71)
        self.assertGreaterEqual(windows[0]["end_pixel_frame"], 103)
        self.assertLessEqual(windows[1]["start_seconds"], 12.5)

    def test_window_score_and_best_region_replacement_keep_higher_iteration(self):
        window={"start_pixel_frame":10,"end_pixel_frame":20}
        first={"transitions":[{"frame":10,"score":87},{"frame":12,"score":94},{"frame":20,"score":99}],"score":80}
        second={"transitions":[{"frame":10,"score":93},{"frame":12,"score":97}],"score":85}
        self.assertEqual(score_for_window(first,window),87)
        self.assertEqual(score_for_window(second,window),93)
        regions=replace_best_regions([],{**window,"source_path":"iteration-1.mp4","score":93,"iteration":2})
        regions=replace_best_regions(regions,{"start_pixel_frame":14,"end_pixel_frame":22,"source_path":"iteration-2.mp4","score":91,"iteration":3})
        self.assertEqual([(r["start_pixel_frame"],r["end_pixel_frame"],r["source_path"]) for r in regions],[(10,14,"iteration-1.mp4"),(14,22,"iteration-2.mp4")])

    def test_stitch_best_regions_builds_playable_frame_trim_and_concat_command(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);base=root/"base.mp4";take=root/"best.mp4";output=root/"assembled.mp4"
            base.write_bytes(b"base");take.write_bytes(b"retake")
            with mock.patch("tara.video_review.subprocess.run") as run:
                stitch_best_regions(base,[{"start_pixel_frame":8,"end_pixel_frame":16,"source_path":str(take)}],output,32,24,576,320)
            command=run.call_args.args[0]
            graph=command[command.index("-filter_complex")+1]
            self.assertIn("trim=start_frame=0:end_frame=8",graph)
            self.assertIn("trim=start_frame=8:end_frame=16",graph)
            self.assertIn("trim=start_frame=16:end_frame=32",graph)
            self.assertIn("concat=n=3:v=1:a=0",graph)
            self.assertEqual(command[command.index("-map", command.index("-map") + 1) + 1], "3:a?")
            self.assertNotIn("-an", command)
            self.assertEqual(command[command.index("-c:a") + 1], "copy")
            self.assertEqual(command[-1],str(output))


class PairwiseReviewerTests(unittest.TestCase):
    def test_scores_every_valid_adjacent_pair_on_a_zero_to_one_hundred_scale(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths=[Path(temporary)/"0.jpg",Path(temporary)/"1.jpg",Path(temporary)/"2.jpg"]
            for path in paths: path.write_bytes(b"frame")
            content={"transitions":[
                {"pair":4,"character_score":70,"background_score":90,"prompt_match_score":100,"burned_subtitles":False, "object_source_violation": False, "object_source_evidence": "prop path coherent","text_overlay_evidence":"none visible","prompt_match_score":100,"prompt_match_evidence":"No prompt-match detail supplied.","kind":" limb loss ","character_evidence":"foreleg disappears","background_evidence":"sofa remains fixed"},
                {"pair":5,"character_score":98,"background_score":96,"prompt_match_score":100,"burned_subtitles":False, "object_source_violation": False, "object_source_evidence": "prop path coherent","text_overlay_evidence":"none visible","prompt_match_score":100,"prompt_match_evidence":"No prompt-match detail supplied.","kind":"consistent_motion"},
                {"pair":99,"character_score":100,"background_score":100,"prompt_match_score":100,"burned_subtitles":False, "object_source_violation": False, "object_source_evidence": "prop path coherent","text_overlay_evidence":"none visible"},
                {"pair":3,"character_score":100,"background_score":100,"prompt_match_score":100,"burned_subtitles":False, "object_source_violation": False, "object_source_evidence": "prop path coherent","text_overlay_evidence":"none visible"},
                {"pair":"bad","score":100},
                {"pair":6,"score":101},
                None,
            ]}
            response=mock.MagicMock()
            response.__enter__.return_value.read.return_value=json.dumps({"message":{"content":json.dumps(content)}}).encode()
            with mock.patch("tara.model_providers.urllib.request.urlopen",return_value=response) as open_url:
                result=_request_pairwise_review("http://localhost:11434/","qwen3.5:4b","fox",[4,5,6],paths)
            self.assertEqual([(item["frame"], item["score"]) for item in result], [(4, 80), (5, 97)])
            self.assertTrue(all(item["burned_subtitles"] is False for item in result))
            self.assertTrue(all(item["text_overlay_evidence"] == "none visible" for item in result))
            request=open_url.call_args.args[0]
            body=json.loads(request.data)
            self.assertEqual(request.full_url,"http://localhost:11434/api/chat")
            self.assertEqual(len(body["messages"][0]["images"]),3)
            self.assertFalse(body["think"])
            self.assertIn("equally weighted",body["messages"][0]["content"])
            self.assertIn("sofa stays in place",body["messages"][0]["content"])

    def test_missing_transition_is_retried_as_a_single_pair(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths=[Path(temporary)/f"{index}.jpg" for index in range(3)]
            for path in paths:path.write_bytes(b"frame")
            payloads=[
                {"message":{"content":json.dumps({"transitions":[{"pair":0,"character_score":98,"background_score":98,"prompt_match_score":100,"burned_subtitles":False, "object_source_violation": False, "object_source_evidence": "prop path coherent","text_overlay_evidence":"none visible"}]})}},
                {"message":{"content":json.dumps({"transitions":[{"pair":1,"character_score":72,"background_score":72,"prompt_match_score":100,"burned_subtitles":False, "object_source_violation": False, "object_source_evidence": "prop path coherent","text_overlay_evidence":"none visible","character_evidence":"A paw vanishes."}]})}},
            ]
            responses=[]
            for payload in payloads:
                response=mock.MagicMock();response.__enter__.return_value.read.return_value=json.dumps(payload).encode();responses.append(response)
            with mock.patch("tara.model_providers.urllib.request.urlopen",side_effect=responses) as open_url:
                result=_request_pairwise_review("http://localhost","vision","fox",[0,1,2],paths)
            self.assertEqual([item["score"] for item in result],[98,72])
            self.assertEqual(open_url.call_count,2)
            retry_body=json.loads(open_url.call_args.args[0].data)
            self.assertIn("[1, 2]",retry_body["messages"][0]["content"])

    def test_batch_local_pair_indexes_are_mapped_back_to_global_frames(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths=[Path(temporary)/f"{index}.jpg" for index in range(3)]
            for path in paths:path.write_bytes(b"frame")
            response=mock.MagicMock()
            response.__enter__.return_value.read.return_value=json.dumps({"message":{"content":json.dumps({"transitions":[{"pair":0,"character_score":96,"background_score":96,"prompt_match_score":100,"burned_subtitles":False, "object_source_violation": False, "object_source_evidence": "prop path coherent","text_overlay_evidence":"none visible"},{"pair":1,"character_score":94,"background_score":94,"prompt_match_score":100,"burned_subtitles":False, "object_source_violation": False, "object_source_evidence": "prop path coherent","text_overlay_evidence":"none visible"}]})}}).encode()
            with mock.patch("tara.model_providers.urllib.request.urlopen",return_value=response):
                result=_request_pairwise_review("http://localhost","vision","fox",[4,5,6],paths)
            self.assertEqual([(item["frame"],item["score"]) for item in result],[(4,96),(5,94)])

    def test_local_indexes_overlapping_global_indexes_are_not_reviewed_twice(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = [Path(temporary) / f"{i}.jpg" for i in range(4)]
            for path in paths:
                path.write_bytes(b"frame")
            transitions = [{"pair": i, "character_score": 96, "background_score": 96,
                            "prompt_match_score": 100, "burned_subtitles": False, "object_source_violation": False, "object_source_evidence": "prop path coherent",
                            "text_overlay_evidence": "none"} for i in (0, 1, 2, 2)]
            response = mock.MagicMock()
            response.__enter__.return_value.read.return_value = json.dumps(
                {"message": {"content": json.dumps({"transitions": transitions})}}).encode()
            with mock.patch("tara.model_providers.urllib.request.urlopen", return_value=response) as request:
                result = _request_pairwise_review("http://localhost", "vision", "scene", [2, 3, 4, 5], paths)
            self.assertEqual([r["frame"] for r in result], [2, 3, 4])
            self.assertEqual(request.call_count, 1)

    def test_truncated_multi_pair_response_retries_each_pair_individually(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths=[Path(temporary)/f"{index}.jpg" for index in range(3)]
            for path in paths:path.write_bytes(b"frame")
            payloads=[
                {"message":{"content":"{\"transitions\":[truncated"}},
                {"message":{"content":json.dumps({"transitions":[{"pair":0,"character_score":96,"background_score":98,"prompt_match_score":100,"burned_subtitles":False, "object_source_violation": False, "object_source_evidence": "prop path coherent","text_overlay_evidence":"none visible"}]})}},
                {"message":{"content":json.dumps({"transitions":[{"pair":1,"character_score":94,"background_score":96,"prompt_match_score":100,"burned_subtitles":False, "object_source_violation": False, "object_source_evidence": "prop path coherent","text_overlay_evidence":"none visible"}]})}},
            ]
            responses=[]
            for payload in payloads:
                response=mock.MagicMock();response.__enter__.return_value.read.return_value=json.dumps(payload).encode();responses.append(response)
            with mock.patch("tara.model_providers.urllib.request.urlopen",side_effect=responses) as open_url:
                result=_request_pairwise_review("http://localhost","vision","scene",[0,1,2],paths)
            self.assertEqual([(item["frame"],item["score"]) for item in result],[(0,97),(1,95)])
            self.assertEqual(open_url.call_count,3)

    def test_invalid_service_payloads_raise_review_errors(self):
        with tempfile.TemporaryDirectory() as temporary:
            image=Path(temporary)/"frame.jpg"; image.write_bytes(b"frame")
            responses=[b"not-json",json.dumps({"message":{"content":"not-json"}}).encode(),json.dumps({"message":{"content":"[]"}}).encode()]
            for payload in responses:
                response=mock.MagicMock();response.__enter__.return_value.read.return_value=payload
                with mock.patch("tara.model_providers.urllib.request.urlopen",return_value=response):
                    with self.assertRaises(VideoReviewError):
                        _request_pairwise_review("http://localhost","model","scene",[0],[image])
            with mock.patch("tara.model_providers.urllib.request.urlopen",side_effect=TimeoutError("late")):
                with self.assertRaisesRegex(VideoReviewError,"request failed"):
                    _request_pairwise_review("http://localhost","model","scene",[0],[image])
            response=mock.MagicMock();response.__enter__.return_value.read.return_value=json.dumps([]).encode()
            with mock.patch("tara.model_providers.urllib.request.urlopen",return_value=response):
                with self.assertRaisesRegex(VideoReviewError,"response envelope"):
                    _request_pairwise_review("http://localhost","model","scene",[0],[image])
            response=mock.MagicMock();response.__enter__.return_value.read.return_value=json.dumps({"message":{"content":"{\"transitions\":[]}"}}).encode()
            with mock.patch("tara.model_providers.urllib.request.urlopen",return_value=response):
                with self.assertRaisesRegex(VideoReviewError,"skipped 1 adjacent"):
                    _request_pairwise_review("http://localhost","model","scene",[0,1],[image,image])

    def test_reviewer_must_explicitly_report_subtitle_check_and_detected_text_is_a_hard_anomaly(self):
        with tempfile.TemporaryDirectory() as temporary:
            image=Path(temporary)/"frame.jpg"; image.write_bytes(b"frame")
            response=mock.MagicMock()
            response.__enter__.return_value.read.return_value=json.dumps({"message":{"content":json.dumps({"transitions":[{"pair":0,"character_score":99,"background_score":99,"prompt_match_score":100}]})}}).encode()
            with mock.patch("tara.model_providers.urllib.request.urlopen",return_value=response):
                with self.assertRaisesRegex(VideoReviewError,"skipped 1 adjacent"):
                    _request_pairwise_review("http://localhost","model","scene",[0,1],[image,image])


class ReviewVideoFileTests(unittest.TestCase):
    def test_missing_video_or_model_is_rejected(self):
        with self.assertRaisesRegex(VideoReviewError,"generated video"):
            review_video_file(Path("/does/not/exist"),"fox","model","http://localhost")
        with tempfile.NamedTemporaryFile() as video:
            with self.assertRaisesRegex(VideoReviewError,"generated video"):
                review_video_file(Path(video.name),"fox"," ","http://localhost")

    def test_video_without_readable_stream_or_frames_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            video=Path(temporary)/"video.mp4"; video.write_bytes(b"data")
            probe=lambda streams: mock.Mock(stdout=json.dumps({"format":{},"streams":streams}), returncode=0, stderr="")
            with mock.patch("tara.video_review.subprocess.run",return_value=probe([])):
                with self.assertRaisesRegex(VideoReviewError,"no readable video stream"):
                    review_video_file(video,"fox","model","http://localhost")
            with mock.patch("tara.video_review.subprocess.run",side_effect=[probe([{"width":576,"height":320}]),mock.Mock(returncode=0,stderr="")]):
                with self.assertRaisesRegex(VideoReviewError,"enough frames"):
                    review_video_file(video,"fox","model","http://localhost")

    def test_reviews_all_adjacent_transitions_and_uses_configured_score_threshold(self):
        with tempfile.TemporaryDirectory() as temporary:
            video = Path(temporary) / "candidate.mp4"
            video.write_bytes(b"candidate")

            def fake_run(args, **kwargs):
                if args[0] == "ffprobe":
                    return mock.Mock(stdout=json.dumps({
                        "format": {"duration": "0.125"},
                        "streams": [{"width": 576, "height": 320, "r_frame_rate": "24/1", "nb_frames": "4"}],
                    }))
                pattern = Path(args[-1])
                for index in range(1, 5):
                    pattern.parent.joinpath(f"frame-{index:06d}.jpg").write_bytes(b"jpg")
                return mock.Mock(returncode=0, stderr="")

            progress = []
            with mock.patch("tara.video_review.subprocess.run", side_effect=fake_run), mock.patch(
                "tara.video_review._request_pairwise_review",
                return_value=[
                    {"frame": 0, "score": 99, "kind": "normal_motion", "evidence": "Coherent.", "character_score":99,"background_score":99,"prompt_match_score":100,"burned_subtitles":False, "object_source_violation": False, "object_source_evidence": "prop path coherent","text_overlay_evidence":"none visible"},
                    {"frame": 1, "score": 94, "kind": "limb_loss", "evidence": "A front leg disappears.", "character_score":90,"background_score":100,"prompt_match_score":100,"burned_subtitles":False, "object_source_violation": False, "object_source_evidence": "prop path coherent","text_overlay_evidence":"none visible"},
                    {"frame": 2, "score": 97, "kind": "normal_motion", "evidence": "Coherent.", "character_score":97,"background_score":97,"prompt_match_score":100,"burned_subtitles":False, "object_source_violation": False, "object_source_evidence": "prop path coherent","text_overlay_evidence":"none visible"},
                    {"frame": 2, "score": 100, "kind": "normal_motion", "evidence": "Duplicate, higher score must not weaken the conservative result.", "character_score":100,"background_score":100,"prompt_match_score":100,"burned_subtitles":False, "object_source_violation": False, "object_source_evidence": "prop path coherent","text_overlay_evidence":"none visible"},
                ],
            ) as reviewer:
                result = review_video_file(video, "A fox walking", "qwen3.5:4b", "http://127.0.0.1:11434", progress.append, 95)

        self.assertEqual(result["status"], "attention")
        self.assertEqual(result["frames_checked"], 4)
        self.assertEqual(result["transitions_checked"], 3)
        self.assertEqual(result["score"], 94)
        self.assertEqual(result["approval_percent"], 95)
        self.assertEqual(result["anomalies"][0]["frame"], 1)
        self.assertEqual([item["score"] for item in result["transitions"]], [99, 94, 97])
        self.assertEqual(result["repair_windows"][0]["start_frame"], 1)
        self.assertEqual(len(reviewer.call_args.args[3]), 4)
        self.assertTrue(progress[-1].startswith("Reviewing video frames 4/4"))
        self.assertIn("current score 94/100 · approval 95%",progress[-1])

    def test_score_above_threshold_passes_and_invalid_threshold_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            video=Path(temporary)/"candidate.mp4";video.write_bytes(b"video")
            with self.assertRaisesRegex(VideoReviewError,"whole number"):
                review_video_file(video,"fox","model","http://localhost",approval_percent=101)
            def fake_run(args,**kwargs):
                if args[0]=="ffprobe":return mock.Mock(stdout=json.dumps({"format":{"duration":"1"},"streams":[{"width":320,"height":320,"r_frame_rate":"24/1"}]}))
                Path(args[-1]).parent.joinpath("frame-000001.jpg").write_bytes(b"1")
                Path(args[-1]).parent.joinpath("frame-000002.jpg").write_bytes(b"2")
                return mock.Mock(returncode=0, stderr="")
            with mock.patch("tara.video_review.subprocess.run",side_effect=fake_run),mock.patch("tara.video_review._request_pairwise_review",return_value=[{"frame":0,"score":96,"character_score":96,"background_score":96,"prompt_match_score":100,"burned_subtitles":False, "object_source_violation": False, "object_source_evidence": "prop path coherent","text_overlay_evidence":"none visible","evidence":"Coherent"}]):
                result=review_video_file(video,"fox","model","http://localhost",approval_percent=95)
            self.assertEqual(result["status"],"passed")
            self.assertEqual(result["score"],96)

    def test_burned_subtitle_detection_forces_repair_anomaly_even_with_high_visual_scores(self):
        with tempfile.TemporaryDirectory() as temporary:
            video=Path(temporary)/"candidate.mp4";video.write_bytes(b"candidate")
            def fake_run(args,**kwargs):
                if args[0]=="ffprobe":return mock.Mock(stdout=json.dumps({"format":{"duration":"1"},"streams":[{"width":320,"height":320,"r_frame_rate":"24/1"}]}))
                Path(args[-1]).parent.joinpath("frame-000001.jpg").write_bytes(b"1")
                Path(args[-1]).parent.joinpath("frame-000002.jpg").write_bytes(b"2")
                return mock.Mock(returncode=0, stderr="")
            detected={"frame":0,"score":0,"character_score":99,"background_score":99,"prompt_match_score":100,"burned_subtitles":True,"text_overlay_evidence":"Dialogue caption at bottom","evidence":"Burned-in subtitle at bottom."}
            with mock.patch("tara.video_review.subprocess.run",side_effect=fake_run),mock.patch("tara.video_review._request_pairwise_review",return_value=[detected]):
                result=review_video_file(video,"fox","model","http://localhost",approval_percent=95)
            self.assertEqual(result["status"],"attention")
            self.assertTrue(result["anomalies"][0]["burned_subtitles"])
            self.assertTrue(result["repair_windows"])

    def test_invalid_frame_rate_falls_back_and_progress_callback_is_optional(self):
        with tempfile.TemporaryDirectory() as temporary:
            video=Path(temporary)/"candidate.mp4";video.write_bytes(b"candidate")
            def fake_run(args,**kwargs):
                if args[0]=="ffprobe":
                    return mock.Mock(stdout=json.dumps({"format":{"duration":None},"streams":[{"width":320,"height":576,"r_frame_rate":"bad"}]}))
                Path(args[-1]).parent.joinpath("frame-000001.jpg").write_bytes(b"1")
                Path(args[-1]).parent.joinpath("frame-000002.jpg").write_bytes(b"2")
                return mock.Mock(returncode=0, stderr="")
            with mock.patch("tara.video_review.subprocess.run",side_effect=fake_run),mock.patch("tara.video_review._request_pairwise_review",return_value=[{"frame":0,"score":99,"prompt_match_score":100,"burned_subtitles":False, "object_source_violation": False, "object_source_evidence": "prop path coherent"}]):
                result=review_video_file(video,"bird","vision-model","http://localhost")
            self.assertEqual(result["status"],"passed")
            self.assertEqual(result["transitions_checked"],1)
            self.assertEqual(result["duration_seconds"],0)


if __name__ == "__main__":
    unittest.main()
