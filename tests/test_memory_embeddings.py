"""Embeddings plumbing tests: injected vectors only, no model involved."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tara.memory import Memory
from tara.memory_embeddings import cosine_similarity, pack_vector, unpack_vector, validate_vector


class FakeProvider:
    """Deterministic stand-in: maps known phrases to fixed vectors."""

    model_id = "fake-test-model"

    def __init__(self, mapping):
        self.mapping = mapping
        self.calls = []

    def embed(self, text):
        self.calls.append(text)
        for phrase, vector in self.mapping.items():
            if phrase in text:
                return list(vector)
        return [0.0, 0.0, 1.0]


class VectorHelperTests(unittest.TestCase):
    def test_pack_unpack_round_trip_and_malformed_blob(self):
        blob = pack_vector([1.0, -0.5, 0.25])
        self.assertEqual(unpack_vector(blob, 3), [1.0, -0.5, 0.25])
        self.assertIsNone(unpack_vector(blob, 2))
        self.assertIsNone(unpack_vector(b"\x00\x01", 3))

    def test_cosine_and_dimension_mismatch(self):
        self.assertAlmostEqual(cosine_similarity([1, 0], [1, 0]), 1.0)
        self.assertAlmostEqual(cosine_similarity([1, 0], [0, 1]), 0.0)
        self.assertAlmostEqual(cosine_similarity([2, 0], [1, 0]), 1.0)
        self.assertIsNone(cosine_similarity([1, 0], [1, 0, 0]))
        self.assertIsNone(cosine_similarity([0, 0], [1, 0]))

    def test_validate_rejects_bad_vectors(self):
        for bad in ([], [0.0, 0.0], [float("nan")], [float("inf")], ["x"], [True], "abc"):
            with self.assertRaises(ValueError):
                validate_vector(bad)


class EmbeddingStorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.memory = Memory(Path(self.tmp.name) / "memory.sqlite")

    def tearDown(self):
        self.memory.close()
        self.tmp.cleanup()

    def test_store_and_cosine_ranking(self):
        cat = self.memory.remember("The cat sleeps on the mat.")
        dog = self.memory.remember("The dog runs in the park.")
        tax = self.memory.remember("Quarterly tax filing is due.")
        self.assertTrue(self.memory.store_embedding("teaching", cat, [1.0, 0.0, 0.0], model_id="m1"))
        self.memory.store_embedding("teaching", dog, [0.8, 0.6, 0.0], model_id="m1")
        self.memory.store_embedding("teaching", tax, [0.0, 0.0, 1.0], model_id="m1")

        hits = self.memory.embedding_search([1.0, 0.0, 0.0], limit=3, model_id="m1")
        self.assertEqual([hit["id"] for hit in hits], [cat, dog, tax])
        self.assertAlmostEqual(hits[0]["score"], 1.0)
        self.assertAlmostEqual(hits[1]["score"], 0.8)
        self.assertAlmostEqual(hits[2]["score"], 0.0)
        self.assertEqual(hits[0]["kind"], "teaching")
        self.assertIn("cat", hits[0]["text"])

        # min_score and limit are honoured; other models are invisible.
        self.assertEqual(
            [hit["id"] for hit in self.memory.embedding_search([1, 0, 0], model_id="m1", min_score=0.5)],
            [cat, dog],
        )
        self.assertEqual(self.memory.embedding_search([1, 0, 0], model_id="other"), [])

    def test_episode_vectors_and_conversation_scope(self):
        first = self.memory.add_episode("book a flight", [], "Booked.", conversation_id="c1")
        second = self.memory.add_episode("book a hotel", [], "Booked.", conversation_id="c2")
        self.memory.store_embedding("episode", first, [1.0, 0.0], model_id="m1")
        self.memory.store_embedding("episode", second, [0.9, 0.1], model_id="m1")
        hits = self.memory.embedding_search([1, 0], model_id="m1", conversation_id="c2")
        self.assertEqual([hit["id"] for hit in hits], [second])
        self.assertEqual(hits[0]["user_text"], "book a hotel")

    def test_dimension_mismatch_rejected_on_store_and_skipped_on_search(self):
        one = self.memory.remember("First fact.")
        two = self.memory.remember("Second fact.")
        self.memory.store_embedding("teaching", one, [1.0, 0.0, 0.0], model_id="m1")
        with self.assertRaisesRegex(ValueError, "dimension"):
            self.memory.store_embedding("teaching", two, [1.0, 0.0], model_id="m1")
        # A mismatched row that somehow exists (e.g. written by hand) is
        # skipped at search time instead of failing recall.
        self.memory._db.execute(
            "insert into memory_embeddings(kind,item_id,model_id,dimension,vector,created_at) "
            "values('teaching',?,'m1',2,?,0)",
            (two, pack_vector([1.0, 0.0])),
        )
        self.memory._db.commit()
        hits = self.memory.embedding_search([1, 0, 0], model_id="m1")
        self.assertEqual([hit["id"] for hit in hits], [one])
        # The reverse also holds: a 2-dim query skips the 3-dim row.
        hits = self.memory.embedding_search([1, 0], model_id="m1")
        self.assertEqual([hit["id"] for hit in hits], [two])

    def test_store_validation_and_clear(self):
        item = self.memory.remember("A fact.")
        with self.assertRaises(ValueError):
            self.memory.store_embedding("bogus", item, [1.0], model_id="m1")
        with self.assertRaises(ValueError):
            self.memory.store_embedding("teaching", 9999, [1.0], model_id="m1")
        with self.assertRaises(ValueError):
            self.memory.store_embedding("teaching", item, [0.0, 0.0], model_id="m1")
        self.memory.store_embedding("teaching", item, [1.0, 0.0], model_id="m1")
        self.memory.store_embedding("teaching", item, [1.0, 0.0], model_id="m2")
        self.assertEqual(self.memory.clear_embeddings(model_id="m1"), 1)
        self.assertEqual(len(self.memory.embedding_search([1, 0], model_id="m2")), 1)
        self.assertEqual(self.memory.clear_embeddings(), 1)
        self.assertEqual(self.memory.embedding_search([1, 0], model_id="m2"), [])

    def test_vectors_removed_when_source_changes_or_is_deleted(self):
        item = self.memory.remember("Old wording.")
        self.memory.store_embedding("teaching", item, [1.0, 0.0], model_id="m1")
        self.assertTrue(self.memory.update_teaching(item, "New wording."))
        self.assertEqual(self.memory.embedding_search([1, 0], model_id="m1"), [])

        self.memory.store_embedding("teaching", item, [1.0, 0.0], model_id="m1")
        self.assertTrue(self.memory.delete_teaching(item))
        self.assertEqual(self.memory.embedding_search([1, 0], model_id="m1"), [])

        episode = self.memory.add_episode("do a thing", [], "Done.", conversation_id="c1")
        self.memory.store_embedding("episode", episode, [1.0, 0.0], model_id="m1")
        self.memory.delete_episode(episode, "c1")
        self.assertEqual(self.memory.embedding_search([1, 0], model_id="m1"), [])


class FlagBehaviourTests(unittest.TestCase):
    def test_flag_off_relevant_memories_is_keyword_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider = FakeProvider({"zebra": [1.0, 0.0]})
            memory = Memory(Path(tmp) / "memory.sqlite", embedding_provider=provider)
            self.assertFalse(memory.embeddings_enabled)
            item = memory.remember("The zebra grazes quietly.")
            memory.remember("Quarterly tax filing is due.")
            # Even with a vector stored explicitly, flag-off recall must
            # not use it or call the provider: keyword behaviour only.
            memory.store_embedding("teaching", item, [1.0, 0.0], model_id="fake-test-model")
            hits = memory.relevant_memories("tax filing")
            self.assertEqual([hit["text"] for hit in hits], ["Quarterly tax filing is due."])
            self.assertEqual(provider.calls, [])
            # remember() did not auto-embed either.
            self.assertEqual(memory.backfill_embeddings(), {"embedded": 0, "failed": 0, "remaining": 0})
            memory.close()

    def test_flag_on_without_provider_changes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            memory = Memory(Path(tmp) / "memory.sqlite", embeddings_enabled=True)
            self.assertTrue(memory.embeddings_enabled)
            memory.remember("Call me Raj, and keep answers short.")
            hits = memory.relevant_memories("keep answers short")
            self.assertEqual(hits[0]["text"], "Call me Raj, and keep answers short.")
            memory.close()

    def test_env_flag_enables(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"TARA_MEMORY_EMBEDDINGS": "1"}):
            memory = Memory(Path(tmp) / "memory.sqlite")
            self.assertTrue(memory.embeddings_enabled)
            memory.close()

    def test_flag_on_semantic_first_then_keyword_fill(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider = FakeProvider({
                "feline": [1.0, 0.0, 0.0],
                "cat": [1.0, 0.0, 0.0],
                "tax": [0.0, 1.0, 0.0],
            })
            memory = Memory(
                Path(tmp) / "memory.sqlite",
                embeddings_enabled=True,
                embedding_provider=provider,
            )
            memory.remember("The cat sleeps on the mat.")       # auto-embedded
            memory.remember("Quarterly tax filing is due.")    # auto-embedded
            # Paraphrase with no shared keywords still recalls via cosine.
            hits = memory.relevant_memories("feline", limit=1)
            self.assertEqual(hits, [{"kind": "teaching", "text": "The cat sleeps on the mat."}])
            # Remaining slots fill from keyword results, deduped.
            hits = memory.relevant_memories("feline tax", limit=2)
            self.assertEqual(
                [hit["text"] for hit in hits],
                ["The cat sleeps on the mat.", "Quarterly tax filing is due."],
            )
            memory.close()

    def test_provider_failure_never_breaks_writes_or_recall(self):
        class BrokenProvider:
            model_id = "broken"

            def embed(self, text):
                raise RuntimeError("model unavailable")

        with tempfile.TemporaryDirectory() as tmp:
            memory = Memory(
                Path(tmp) / "memory.sqlite",
                embeddings_enabled=True,
                embedding_provider=BrokenProvider(),
            )
            memory.remember("Call me Raj, and keep answers short.")
            hits = memory.relevant_memories("keep answers short")
            self.assertEqual(hits[0]["text"], "Call me Raj, and keep answers short.")
            self.assertEqual(memory.backfill_embeddings()["failed"], 1)
            memory.close()

    def test_backfill_embeds_existing_rows_in_batches(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "memory.sqlite"
            memory = Memory(path)
            memory.remember("The cat sleeps.")
            memory.add_episode("feed the cat", [], "Fed.", conversation_id="c1")
            memory.close()

            provider = FakeProvider({"cat": [1.0, 0.0]})
            memory = Memory(path, embeddings_enabled=True, embedding_provider=provider)
            self.assertEqual(memory.backfill_embeddings(limit=1),
                             {"embedded": 1, "failed": 0, "remaining": 1})
            self.assertEqual(memory.backfill_embeddings(),
                             {"embedded": 1, "failed": 0, "remaining": 0})
            self.assertEqual(memory.backfill_embeddings(),
                             {"embedded": 0, "failed": 0, "remaining": 0})
            hits = memory.embedding_search([1.0, 0.0], limit=5)
            self.assertEqual({hit["kind"] for hit in hits}, {"teaching", "episode"})
            memory.close()

    def test_tauri_mode_is_noop_and_keeps_broker_keyword_recall(self):
        calls = []

        def fake_request(domain, operation, payload):
            calls.append(operation)
            if operation == "initialize":
                return {"ok": True, "fts_available": True}
            if operation == "relevant_memories":
                return {"ok": True, "items": [{"kind": "teaching", "text": "from rust"}]}
            return {"ok": True, "items": []}

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"TARA_TAURI_WORKER": "1"}), \
                mock.patch("tara.broker_client.request_storage_operation", side_effect=fake_request):
            provider = FakeProvider({"x": [1.0]})
            memory = Memory(
                Path(tmp) / "memory.sqlite",
                embeddings_enabled=True,
                embedding_provider=provider,
            )
            self.assertFalse(memory.embeddings_enabled)
            self.assertFalse(memory.store_embedding("teaching", 1, [1.0], model_id="m1"))
            self.assertEqual(memory.embedding_search([1.0], model_id="m1"), [])
            self.assertEqual(memory.clear_embeddings(), 0)
            self.assertEqual(memory.backfill_embeddings(), {"embedded": 0, "failed": 0, "remaining": 0})
            hits = memory.relevant_memories("anything")
            self.assertEqual(hits, [{"kind": "teaching", "text": "from rust"}])
            # No embedding operation was ever sent to the broker.
            self.assertEqual(calls, ["initialize", "relevant_memories"])
            memory.close()


if __name__ == "__main__":
    unittest.main()
