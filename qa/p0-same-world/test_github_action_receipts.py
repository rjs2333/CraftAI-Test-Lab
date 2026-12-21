"""Regression: only distinct completed original SDK delivery actions can be published as evidence."""
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

SPEC=importlib.util.spec_from_file_location("p0_workflow",Path(__file__).with_name("run-github.py"))
RUNNER=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RUNNER)

class ActionsProof(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name)
        self.product=self.base/"product.jar"
        self.witness=self.base/"witness.jar"
        self.bundle=self.base/"p0-native-bundle.json"
        self.proof=self.base/"p0-native-actions.json"
        for file in (self.product,self.witness):
            file.write_bytes(bytes(file.name,"ascii"))
        self.bundle.write_text(json.dumps({"observation":[],"diagnosis_lua":[]}))
        self.out=self.base/"report.json"
        self.rows=[
            {"action":a,"state":s,"quantity":q,"callback":f"qa-p0-native-{i+4}","tick":100+i*50,
             "native_owner_replied": i%2==0} for i,(a,s,q) in enumerate([
                ("TAKE_READY","taken",2),("DEPOSIT","blocked",6),("FEED_FRESH","fed",1),
                ("TAKE_READY","taken",2),("DEPOSIT","completed",8)
            ])
        ]

    def export(self):
        return RUNNER.artifact({"score":"accept"},self.bundle,self.product,self.witness,self.out,"exact-candidate")

    def test_five_real_shape_rows_are_preserved(self):
        self.proof.write_text(json.dumps(self.rows))
        self.export()
        got=json.loads(self.out.read_text())
        self.assertEqual(self.rows,got["native_delivery_actions"])
        self.assertFalse(got["model_called"])

    def test_missing_duplicate_and_unfinished_never_create_report(self):
        cases=[self.rows[:4], [self.rows[0],self.rows[1],self.rows[2],
                 self.rows[3]|{"callback":self.rows[0]["callback"]},self.rows[4]],
               [*self.rows[:4],self.rows[4]|{"quantity":6}]]
        with self.assertRaisesRegex(ValueError,"missing_native_action_proof"):
            self.export()
        for rows in cases:
            self.proof.write_text(json.dumps(rows))
            with self.assertRaisesRegex(ValueError,"invalid_native_action_proof"):
                self.export()
            self.assertFalse(self.out.exists())

if __name__=="__main__":
    unittest.main()
