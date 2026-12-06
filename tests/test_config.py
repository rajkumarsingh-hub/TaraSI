import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tara import config
from tara.config import Settings


class ConfigTests(unittest.TestCase):
    def test_settings_defaults_and_output_directory_fallbacks(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); output=root/"exports"
            settings=Settings(root/"config.json",{"folders":[{"path":str(output),"access":"read-write"}],"output_directories":{"videos":str(output/"Tara Videos")}})
            self.assertEqual(settings.name,"Tara")
            self.assertEqual(settings.model,"qwen3.5:9b")
            self.assertEqual(settings.context_window,262144)
            self.assertEqual(settings.ollama_host,"http://127.0.0.1:11434")
            self.assertEqual(settings.voice_name,"Tara")
            self.assertEqual(settings.voice_rate,178)
            self.assertTrue(settings.confirm_destructive)
            self.assertEqual(settings.output_path("videos","clip.mp4"),output/"Tara Videos"/"clip.mp4")
            self.assertIsNone(settings.output_path("unknown","clip"))
            self.assertEqual(settings.output_directories["videos"],str(output/"Tara Videos"))

    def test_settings_explicit_values_and_save(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); path=root/"config.json"
            settings=Settings(path,{"name":"R","model":"local","context_window":"4096","ollama_host":"http://localhost:11434/","voice":{"voice":"Alex","rate":210},"confirm_destructive":False,"output_directories":{"videos":str(root/"video")}})
            self.assertEqual((settings.name,settings.model,settings.context_window),("R","local",4096))
            self.assertEqual(settings.ollama_host,"http://localhost:11434")
            self.assertEqual(settings.voice_name,"Alex")
            self.assertEqual(settings.voice_rate,210)
            self.assertFalse(settings.confirm_destructive)
            settings.save()
            self.assertEqual(json.loads(path.read_text())["name"],"R")

    def test_set_folder_adds_updates_and_rejects_invalid_access(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); settings=Settings(root/"config.json",{})
            folder=root/"docs"; folder.mkdir()
            resolved=settings.set_folder(str(folder),"read-only")
            self.assertEqual(resolved,str(folder.resolve()))
            settings.set_folder(str(folder),"read-write")
            self.assertEqual(len(settings.folders),1)
            self.assertEqual(settings.folders[0]["access"],"read-write")
            with self.assertRaisesRegex(ValueError,"access must"):
                settings.set_folder(str(folder),"admin")

    def test_load_reads_config_override(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"custom.json";path.write_text('{"name":"Custom"}')
            with mock.patch.dict(os.environ,{"TARA_CONFIG":str(path)}):
                result=config.load()
            self.assertEqual(result.path,path)
            self.assertEqual(result.name,"Custom")

    def test_load_creates_missing_override_from_example(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); path=root/"new.json"; example=root/"example.json"
            example.write_text(json.dumps({"folders":[{"path":"~/Documents","access":"read-only"}]}))
            with mock.patch.dict(os.environ,{"TARA_CONFIG":str(path)}), mock.patch.object(config,"EXAMPLE",example), mock.patch.object(config.sys,"frozen",False,create=True):
                result=config.load()
            self.assertTrue(path.exists())
            self.assertEqual(result.folders[0]["path"],str(Path("~/Documents").expanduser()))

    def test_frozen_load_uses_private_data_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            data=Path(temp); path=data/"config.json";path.write_text('{"name":"Packaged"}')
            with mock.patch.object(config,"DATA_DIR",data), mock.patch.object(config.sys,"frozen",True,create=True):
                result=config.load()
            self.assertEqual(result.path,path)
            self.assertEqual(result.name,"Packaged")


if __name__=="__main__":unittest.main()
