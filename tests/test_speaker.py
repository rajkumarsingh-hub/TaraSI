import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

from tara.speaker import embedding_from_wav, model_status


def make_wav(path, seconds=3):
    with wave.open(str(path),"wb") as output:
        output.setnchannels(1);output.setsampwidth(2);output.setframerate(16_000)
        output.writeframes(b"\0\0"*(16_000*seconds))


class SpeakerTests(unittest.TestCase):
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
