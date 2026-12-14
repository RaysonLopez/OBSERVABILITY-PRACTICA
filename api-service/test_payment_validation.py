import unittest

from payment_validation import parse_payment


class PaymentValidationTests(unittest.TestCase):
    def test_valid(self):
        for value in (1.25, "1.25", "125e-2"):
            with self.subTest(value=value):
                self.assertEqual(parse_payment({"concepto": " Luz ", "monto": value}),
                                 ("Luz", 1.25))

    def test_invalid_shape_or_concept(self):
        for body in (None, [1], "text", {}, {"concepto": 9, "monto": 1},
                     {"concepto": " ", "monto": 1}):
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, "datos_invalidos"):
                parse_payment(body)

    def test_invalid_amount(self):
        for value in (0, -1, True, None, "abc", "NaN", "sNaN", "Infinity",
                      "-Infinity", "1e400", "1e-400", [], {}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_payment({"concepto": "Luz", "monto": value})
