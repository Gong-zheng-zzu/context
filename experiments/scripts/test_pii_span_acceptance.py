import unittest
from pii_span_acceptance import score, metrics

class SpanAcceptanceTests(unittest.TestCase):
    def test_strict_type_and_boundary(self):
        self.assertEqual({"tp":0,"fp":2,"fn":1},score([("email",1,4)],[{"type":"email","start":1,"end":3,"mapped":True},{"type":"phone","start":1,"end":4,"mapped":True}]))
    def test_unmappable_predictions_count_as_fp(self):
        self.assertEqual({"tp":0,"fp":2,"fn":1},score([("phone",0,5)],[{"type":"phone","start":-1,"end":-1,"mapped":False}]*2))
    def test_no_denominator_is_not_perfect(self):
        self.assertIsNone(metrics({"tp":0,"fp":0,"fn":0})["f1"])
    def test_duplicate_span_deduplicated(self):
        self.assertEqual({"tp":1,"fp":0,"fn":0},score([("email",0,2)],[{"type":"email","start":0,"end":2,"mapped":True}]*2))

if __name__=="__main__": unittest.main()
