import unittest

from uae_einvoice.validators import is_valid_tin, is_valid_trn, tin_from_trn


class TestIdentifiers(unittest.TestCase):
	def test_trn(self):
		# Values from the PINT AE 1.0.4 examples.
		self.assertTrue(is_valid_trn("135790246801003"))
		self.assertTrue(is_valid_trn("100000000000003"))
		for bad in (
			"",
			None,
			"235790246801003",
			"135790246801004",
			"13579024680100",
			"1357902468010030",
			"13579024680100A",
		):
			self.assertFalse(is_valid_trn(bad), bad)

	def test_tin(self):
		self.assertTrue(is_valid_tin("1357902468"))
		for bad in ("", None, "2357902468", "135790246", "13579024680"):
			self.assertFalse(is_valid_tin(bad), bad)

	def test_tin_from_trn(self):
		self.assertEqual(tin_from_trn("135790246801003"), "1357902468")
