import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path
from unittest import mock

from tara.speaker import SherpaOnnxSpeakerEmbeddingProvider, embedding_from_wav, model_status


def make_wav(path, seconds=3):
    with wave.open(str(path),"wb") as output:
        output.setnchannels(1);output.setsampwidth(2);output.setframerate(16_000)
        output.writeframes(b"\0\0"*(16_000*seconds))


class SpeakerTests(unittest.TestCase):
    def test_optional_runtime_path_is_added_for_packaged_speaker_checks(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            runtime = root / "runtime"
            runtime.mkdir()
            with mock.patch("tara.speaker.DATA_DIR", root), mock.patch.object(sys, "path", list(sys.path)):
                model_status("")
                self.assertEqual(sys.path[0], str(runtime.resolve()))

    def test_default_speaker_provider_uses_existing_local_engine(self):
        provider = SherpaOnnxSpeakerEmbeddingProvider()
        with mock.patch("tara.speaker.model_status", return_value={"model_available": True}) as status_call:
            self.assertEqual(provider.model_status("speaker.onnx"), {"model_available": True})
        status_call.assert_called_once_with("speaker.onnx")

    def test_chat_service_uses_injected_provider_for_voice_matching(self):
        from tara.config import Settings
        from tara.service import ChatService

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            model = root / "speaker.onnx"
            model.touch()
            fake_wav = root / "sample.wav"
            fake_wav.touch()
            provider = mock.Mock()
            provider.model_status.return_value = {
                "runtime_available": True, "numpy_available": True,
                "model_available": True, "model_path": str(model),
            }
            provider.embedding_from_wav.return_value = [0.2, 0.8]
            memory = mock.Mock()
            memory.default_speaker_profile.return_value = None
            memory.identify_speaker.return_value = ({"id": "profile-1"}, "en", 0.9)
            settings = Settings(root / "config.json", {
                "speaker_verification_model": str(model),
                "speaker_verification_model_sha256": "model-hash",
                "speaker_match_threshold": 0.52,
            })
            with mock.patch("tara.service.DATA_DIR", root), \
                 mock.patch("tara.service.provider_for_model", return_value=mock.sentinel.model), \
                 mock.patch("tara.service.VideoProjects"), \
                 mock.patch("tara.service.Memory", return_value=memory), \
                 mock.patch("tara.service._file_sha256", return_value="model-hash"):
                service = ChatService(settings, speaker_provider=provider)
                self.assertEqual(service.identify_voice(fake_wav), {
                    "profile": {"id": "profile-1"}, "language": "en",
                })
            provider.model_status.assert_called_once_with(str(model))
            provider.embedding_from_wav.assert_called_once_with(fake_wav, str(model))

    def test_chat_service_uses_injected_provider_for_voice_enrollment(self):
        from tara.config import Settings
        from tara.service import ChatService

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            model = root / "speaker.onnx"
            model.touch()
            fake_wav = root / "sample.wav"
            fake_wav.touch()
            provider = mock.Mock()
            provider.embedding_from_wav.return_value = [0.6, 0.8]
            memory = mock.Mock()
            memory.default_speaker_profile.return_value = None
            memory.add_speaker_sample.return_value = {"complete": True}
            settings = Settings(root / "config.json", {
                "speaker_verification_model": str(model),
                "speaker_verification_model_sha256": "model-hash",
            })
            with mock.patch("tara.service.DATA_DIR", root), \
                 mock.patch("tara.service.provider_for_model", return_value=mock.sentinel.model), \
                 mock.patch("tara.service.VideoProjects"), \
                 mock.patch("tara.service.Memory", return_value=memory), \
                 mock.patch("tara.service._file_sha256", return_value="model-hash"):
                service = ChatService(settings, speaker_provider=provider)
                service._enrollment_tokens["enrollment-token"] = (
                    "profile-1", "en", "model-hash", time.monotonic() + 60, True, True,
                )
                result = service.enroll_voice_sample(fake_wav, "profile-1", "en", "enrollment-token")
            provider.embedding_from_wav.assert_called_once_with(fake_wav, str(model))
            memory.add_speaker_sample.assert_called_once_with("profile-1", "en", [0.6, 0.8], "model-hash", required_samples=3)
            self.assertTrue(result["needs_save"])
            self.assertTrue(result["needs_name"])

    def test_model_status_reports_runtime_numpy_and_model_independently(self):
        with tempfile.TemporaryDirectory() as temp:
            model=Path(temp)/"speaker.onnx";model.touch()
            with mock.patch.dict(sys.modules,{"sherpa_onnx":None,"numpy":None}):
                status=model_status(str(model))
            self.assertFalse(status["runtime_available"])
            self.assertFalse(status["numpy_available"])
            self.assertTrue(status["model_available"])
            self.assertEqual(status["model_path"],str(model))
            self.assertFalse(model_status("")["model_available"])

    def test_missing_dependencies_invalid_model_and_bad_audio_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);wav_path=root/"sample.wav";make_wav(wav_path,1)
            with mock.patch.dict(sys.modules,{"sherpa_onnx":None,"numpy":None}):
                with self.assertRaisesRegex(RuntimeError,"runtime sherpa-onnx"):
                    embedding_from_wav(wav_path,str(root/"model.onnx"))
            with mock.patch.dict(sys.modules,{"sherpa_onnx":object(),"numpy":object()}):
                with self.assertRaisesRegex(RuntimeError,"Choose an installed ONNX"):
                    embedding_from_wav(wav_path,str(root/"missing.onnx"))
                model=root/"speaker.onnx";model.touch()
                with self.assertRaisesRegex(ValueError,"at least two seconds"):
                    embedding_from_wav(wav_path,str(model))

    def test_embedding_validates_audio_format_and_model(self):
        class Numpy:
            float32="float32"
            @staticmethod
            def asarray(_pcm,dtype): return Samples()
        class Samples:
            def __truediv__(self,value): return [0.1,0.2]
        class ExtractorConfig:
            def __init__(self,**kwargs): self.kwargs=kwargs
            def validate(self): return True
        class Stream:
            def accept_waveform(self,**_kwargs): pass
            def input_finished(self): pass
        class Extractor:
            def __init__(self,_config): pass
            def create_stream(self): return Stream()
            def is_ready(self,_stream): return True
            def compute(self,_stream): return [3,4]
        sherpa=type("Sherpa",(),{"SpeakerEmbeddingExtractorConfig":ExtractorConfig,"SpeakerEmbeddingExtractor":Extractor})
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);model=root/"speaker.onnx";model.touch();good=root/"good.wav";make_wav(good,3)
            with mock.patch.dict(sys.modules,{"sherpa_onnx":sherpa,"numpy":Numpy}):
                self.assertEqual(embedding_from_wav(good,str(model)),[0.6,0.8])
                bad=root/"stereo.wav"
                with wave.open(str(bad),"wb") as output:
                    output.setnchannels(2);output.setsampwidth(2);output.setframerate(16_000);output.writeframes(b"\0\0"*64_000)
                with self.assertRaisesRegex(ValueError,"16 kHz, mono"):
                    embedding_from_wav(bad,str(model))

    def test_unloadable_model_is_reported(self):
        class Samples:
            def __truediv__(self,_value): return [0.1]
        class Numpy:
            float32="float32"
            @staticmethod
            def asarray(_pcm,dtype): return Samples()
        class Config:
            def __init__(self,**_kwargs): pass
            def validate(self): return False
        sherpa=type("Sherpa",(),{"SpeakerEmbeddingExtractorConfig":Config})
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);wav_path=root/"sample.wav";model=root/"speaker.onnx";model.touch();make_wav(wav_path)
            with mock.patch.dict(sys.modules,{"sherpa_onnx":sherpa,"numpy":Numpy}):
                with self.assertRaisesRegex(RuntimeError,"could not be loaded"):
                    embedding_from_wav(wav_path,str(model))

    def test_empty_extraction_is_reported(self):
        class Samples:
            def __truediv__(self,_value): return [0.1]
        class Numpy:
            float32="float32"
            @staticmethod
            def asarray(_pcm,dtype): return Samples()
        class Config:
            def __init__(self,**_kwargs): pass
            def validate(self): return True
        class Stream:
            def accept_waveform(self,**_kwargs): pass
            def input_finished(self): pass
        class Extractor:
            def __init__(self,_config): pass
            def create_stream(self): return Stream()
            def is_ready(self,_stream): return False
        sherpa=type("Sherpa",(),{"SpeakerEmbeddingExtractorConfig":Config,"SpeakerEmbeddingExtractor":Extractor})
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);wav_path=root/"sample.wav";model=root/"speaker.onnx";model.touch();make_wav(wav_path)
            with mock.patch.dict(sys.modules,{"sherpa_onnx":sherpa,"numpy":Numpy}):
                with self.assertRaisesRegex(ValueError,"longer phrase"):
                    embedding_from_wav(wav_path,str(model))


if __name__=="__main__":unittest.main()
