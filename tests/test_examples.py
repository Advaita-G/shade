"""Approved work reaches the agent before it starts something similar, and only then."""

from types import SimpleNamespace

from shade import cli, db, examples
from tests.test_live import LiveFixture


class ExamplesTest(LiveFixture):
    def setUp(self):
        super().setUp()
        self.page = self.path / "bakery.html"
        self.page.write_text("<h1>Bread</h1>")
        examples.add(self.con, str(self.page), "landing page, one large photo and clear type")

    def test_similar_work_gets_it_once_in_a_chat(self):
        first = self.ask_host("Make a landing page for a gym")
        self.assertIn("bakery.html", first)
        self.assertIn("Do not reuse its main idea", first)
        self.assertNotIn("bakery.html", self.ask_host("Make the landing headline bigger"))

    def test_other_work_and_weak_words_get_nothing(self):
        for request in ("Fix the login bug", "Build a new page", "hello"):
            self.assertEqual(examples.closest(self.con, request), [], request)

    def test_plural_matches_and_missing_files_do_not(self):
        self.assertTrue(examples.closest(self.con, "two landing pages please"))
        self.page.unlink()
        self.assertEqual(examples.closest(self.con, "Make a landing page"), [])

    def test_private_vague_or_missing_examples_are_refused(self):
        secret = self.path / ".env"
        secret.write_text("x")
        for path, about in ((secret, "landing page"), (self.page, "good page"), (self.path / "no.html", "landing page"), (self.page, "see https://x.com")):
            with self.assertRaises(ValueError):
                examples.add(self.con, str(path), about)

    def test_an_excluded_folder_is_not_sent(self):
        db.state_put(self.con, db.exclusion(self.root), True)
        self.assertEqual(examples.closest(self.con, "Make a landing page"), [])

    def test_forget_removes_the_example(self):
        cli.cmd_forget(SimpleNamespace(connection=self.con, repo=self.root))
        self.assertEqual(examples.load(self.con), [])
