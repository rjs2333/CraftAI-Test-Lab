"""No HTTP here; inject the published primary transport contract."""
import json
from pathlib import Path
import tempfile
import unittest

from provider_lane import Lane, BODY_CAP, w
from real_model_isolation import PROOF


class Provider(unittest.TestCase):
    def test_offline_driver_excludes_recipe_until_actual_lookup(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp); game=home/"game";game.mkdir()
            (home/"native-isolation-ok").write_bytes(PROOF)
            calls=[]
            want=[{"action":"inspect"},{"action":"lookup","item":"alltheores:dirty_iron_dust"},
                  {"action":"feed","item":"alltheores:dirty_iron_dust","count":8},
                  {"action":"take","item":"alltheores:iron_dust","count":6},
                  {"action":"put","item":"alltheores:iron_dust","count":6},
                  {"action":"inspect"},{"action":"inspect"}]
            def fake(host, url, key, body):
                self.assertLessEqual(len(body), BODY_CAP)
                self.assertEqual(host,"example.invalid")
                self.assertNotIn("4→3".encode(),body)
                self.assertNotIn(b"recipe-facts",body)
                messages=w.parse(body)["messages"]
                self.assertEqual(messages[1]["content"],"用眼前这台机器做六份铁粉，放到旁边这个箱子里，剩下的原料留着。")
                n=len(calls)
                if n<2:
                    self.assertNotIn(b"alltheores:processing/iron/dust/from_dirty_dust",body)
                else:
                    self.assertIn(b"alltheores:processing/iron/dust/from_dirty_dust",body)
                calls.append(w.parse(body))
                return {"model":"model-test","usage":{"prompt_tokens":500,"completion_tokens":20},
                        "choices":[{"finish_reason":"tool_calls","message":{"role":"assistant","content":None,"tool_calls":[{
                            "id":str(n),"type":"function","function":{"name":"bench","arguments":json.dumps(want[n])}}]}}]}
            lane=Lane(home,game,{"APPROVED_PRIMARY_URL":"https://example.invalid/v1","APPROVED_PRIMARY_MODEL":"model-test",
                                 "APPROVED_PRIMARY_KEY":"fake-token-only"},transport=fake)
            lane.path.mkdir()
            for n in range(1,8):
                state={"machine":"Mekanism Enrichment Chamber","energy":20000,"bag":{"alltheores:dirty_iron_dust":8},
                       "input":0,"output":{},"chest":0}
                if n==1: res={}
                elif n==3:
                    res={"source":"live_recipe_manager","call":"call2","type":"mekanism:enriching",
                         "linked_input_tag":"c:dirty_dusts/iron","recipe":"alltheores:processing/iron/dust/from_dirty_dust",
                         "input_per":4,"output":"alltheores:iron_dust","output_per":3}
                else: res={"status":"observed"}
                w.save(lane.path/f"request-{n}.json",w.canonical({"id":n,"state":state,"last_result":res}))
            lane.loop()
            self.assertIsNone(lane.error)
            self.assertEqual(lane.attempts,7)
            self.assertEqual(len(calls),7)
            self.assertEqual([n for n,_ in lane.calls],list(range(1,8)))

    def test_missing_isolation_does_not_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp)
            lane=Lane(home,home,{"APPROVED_PRIMARY_URL":"https://example.invalid","APPROVED_PRIMARY_MODEL":"model-test",
                                 "APPROVED_PRIMARY_KEY":"fake-token-only"},transport=lambda *_:self.fail("real call possible"))
            lane.path.mkdir()
            w.save(lane.path/"request-1.json",b"{}")
            lane.loop()
            self.assertEqual(lane.attempts,0)
            self.assertEqual(lane.error,"cross_provider_not_isolated")
