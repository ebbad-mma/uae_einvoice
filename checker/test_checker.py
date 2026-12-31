import io
import re
import unittest
from pathlib import Path

from app import MAX_BYTES, app, check
from lxml import etree

SAMPLES = Path(__file__).parent / "samples"
CORRECT = (SAMPLES / "correct.xml").read_bytes()
MISTAKES = (SAMPLES / "with_mistakes.xml").read_bytes()


def rules(xml):
	return {p["rule"] for p in check(xml)["problems"]}


class TestChecker(unittest.TestCase):
	def setUp(self):
		self.client = app.test_client()

	def send(self, content, name="invoice.xml"):
		return self.client.post("/", data={"file": (io.BytesIO(content), name)})

	def test_samples(self):
		self.assertTrue(check(CORRECT)["passed"])
		self.assertEqual(
			rules(MISTAKES), {"ibr-co-15", "ibr-co-16", "ibr-127-ae", "ibr-132-ae", "emirate-code"}
		)
		for name in ("correct", "mistakes"):
			self.assertEqual(self.client.get(f"/sample/{name}").status_code, 200)
		self.assertEqual(self.client.get("/sample/other").status_code, 404)

	def test_place_of_a_mistake(self):
		places = {p["rule"]: p["where"] for p in check(MISTAKES)["problems"]}
		self.assertRegex(places["ibr-132-ae"][0], r"^Buyer, line \d+")
		self.assertRegex(places["emirate-code"][0], r"^Seller, line \d+")
		second_line = CORRECT.replace(b"<cbc:Name>Installation</cbc:Name>", b"")
		self.assertRegex(check(second_line)["problems"][0]["where"][0], r"^Line 2, line \d+")

	def test_paste_and_upload(self):
		self.assertIn(b"No mistakes found", self.send(CORRECT).data)
		self.assertIn(b"No mistakes found", self.client.post("/", data={"xml": CORRECT.decode()}).data)

	def test_bad_uploads(self):
		self.assertEqual(self.client.post("/", data={}).status_code, 400)
		self.assertEqual(self.send(b"").status_code, 400)
		self.assertEqual(self.send(b"x" * (MAX_BYTES + 1)).status_code, 413)
		self.assertEqual(self.send(b"x" * (3 * MAX_BYTES)).status_code, 413)
		for content in (b"%PDF-1.4", b"\x00\xff", b"<html/>", b"<!DOCTYPE a [<!ENTITY b 'c'>]><a>&b;</a>"):
			response = self.send(content)
			self.assertEqual(response.status_code, 200)
			self.assertIn(b"to fix", response.data)

	def test_content_is_escaped(self):
		script = CORRECT.replace(b"Sample Buyer LLC", b"&lt;script&gt;alert(1)&lt;/script&gt;")
		response = self.send(script, "<img src=x>.xml")
		self.assertNotIn(b"<script>alert", response.data)
		self.assertNotIn(b"<img", response.data)

	def test_every_missing_field_is_explained(self):
		"""Take each element out in turn: never a crash, never field codes in the explanation."""
		total = len(list(etree.fromstring(CORRECT).iter()))
		for index in range(1, total):
			root = etree.fromstring(CORRECT)
			node = list(root.iter())[index]
			node.getparent().remove(node)
			for problem in check(etree.tostring(root))["problems"]:
				self.assertNotRegex(problem["help"], re.compile(r"\b(ib[tg]|btae)-", re.I), problem["rule"])


if __name__ == "__main__":
	unittest.main()
