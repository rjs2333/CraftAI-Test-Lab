from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from real_model_runner import ModelLane, choice, snapshot, w
from real_model_isolation import PROOF


class RealModelControl(unittest.TestCase):
    """Offline shape and sequencing controls only. This test never contacts the provider/game."""
    goal_sequence=("start","take","put","feed","take","put")
    native_snapshots=((2,0,0,1),(4,2,0,1),(4,0,2,1),(6,0,0,1),(6,2,0,0),(6,0,2,0))

    @staticmethod
    def response(n, action):
        msg={"role":"assistant","content":None,"tool_calls":[{"id":f"choice-{n}","type":"function",
                "function":{"name":"craftai_delivery","arguments":json.dumps({} if action=="start" else {"action":action})}}]}
        return {"model":"example","usage":{"prompt_tokens":300,"completion_tokens":20},
                "choices":[{"message":msg,"finish_reason":"tool_calls"}]}

    def test_real_runner_protocol_seven_attempts(self):
        with TemporaryDirectory() as base:
            home=Path(base)
            calls=[]
            def transport(host,path,key,body):
                self.assertEqual((host,path,key),("approved.invalid","/v1/chat/completions","synthetic-key"))
                request=json.loads(body)
                calls.append(request)
                n=len(calls)
                if n<=6:
                    self.assertEqual(request["tool_choice"],"auto")
                    self.assertEqual(request["messages"][1]["content"],"把这个箱子的铁粉补到 8 个。")
                    self.assertNotIn("native_callback",body.decode())
                    if n>1:
                        previous=request["messages"][-1]
                        self.assertEqual(previous["tool_call_id"],f"choice-{n-1}")
                    return self.response(n,self.goal_sequence[n-1])
                self.assertNotIn("tools",request)
                self.assertIn("independent Anvil",request["messages"][-1]["content"])
                return {"model":"example","usage":{"prompt_tokens":500,"completion_tokens":40},
                        "choices":[{"message":{"role":"assistant","content":'{"chest_total":8,"companion_deposited":4,"remaining":0,"saved":true}'},
                                    "finish_reason":"stop"}]}
            env={"APPROVED_PRIMARY_URL":"https://approved.invalid/v1","APPROVED_PRIMARY_MODEL":"example",
                 "APPROVED_PRIMARY_KEY":"synthetic-key"}
            lane=ModelLane(home/"stage/game/lane",env,transport=transport)
            lane.lane.mkdir(parents=True)
            (home/"native-isolation-ok").write_bytes(PROOF)
            for i,(stock,machine,bag,feed) in enumerate(self.native_snapshots,1):
                (lane.lane/f"request-{i}.json").write_text(json.dumps({"id":i,"stock":stock,
                      "ready_output":machine,"companion_stock":bag,"companion_feed":feed}))
            lane._run()
            self.assertIsNone(lane.error)
            self.assertEqual(lane.started,6)
            self.assertEqual(len(calls),6)
            with self.assertRaisesRegex(w.Rejected,"model_requires_independent_save"):
                lane.final({"same_world":False,"score":"accept","delivery":{"final":8,"target":8,"companion_deposited":4,"initial":2,"player_added":2}})
            self.assertEqual(len(calls),6)
            self.assertEqual(lane.final({"same_world":True,"score":"accept","delivery":{"final":8,"target":8,"companion_deposited":4,"initial":2,"player_added":2}})["chest_total"],8)
            self.assertEqual(lane.started,7)
            with self.assertRaisesRegex(w.Rejected,"model_final_unqualified"):
                lane.final({"same_world":True,"score":"accept","delivery":{"final":8,"target":8,"companion_deposited":4,"initial":2,"player_added":2}})
            self.assertEqual(len(calls),7)

    def test_old_automatic_feed_loses_fourth_model_round_and_matching_feed_fixes_it(self):
        with TemporaryDirectory() as base:
            for bypass in (True,False):
                home=Path(base)/str(bypass)
                records=[]
                calls=[]
                env={"APPROVED_PRIMARY_URL":"https://approved.invalid/v1","APPROVED_PRIMARY_MODEL":"example",
                     "APPROVED_PRIMARY_KEY":"synthetic-key"}
                def transport(*args):
                    index=len(calls)+1
                    action=self.goal_sequence[index-1]
                    calls.append(action)
                    return self.response(index,action)
                lane=ModelLane(home/"stage/game/lane",env,transport=transport,world_records=records)
                lane.lane.mkdir(parents=True)
                def native_request(index):
                    if index>1:
                        records.append({"index":index-1,"world_receipt":{"state":"known"}})
                    if bypass and index==4:
                        records.append({"index":4,"world_receipt":{"state":"automatically_fed"}})
                    stock,output,bag,feed=self.native_snapshots[index-1]
                    return {"stock":stock,"ready_output":output,"companion_stock":bag,"companion_feed":feed}
                lane._request=native_request
                lane._run()
                if bypass:
                    self.assertEqual((lane.started,len(records)),(3,4))
                    self.assertEqual(lane.error,"previous_world_receipt_missing")
                    self.assertFalse((lane.lane/"response-4.json").exists())
                else:
                    self.assertEqual(tuple(calls),self.goal_sequence)
                    self.assertIsNone(lane.error)
                    commit=json.loads((lane.lane/"response-4.json").read_text())
                    self.assertEqual(commit,{"id":4,"tool":"craftai_delivery","action":"feed"})

    def test_native_product_gateway_requires_the_matching_one_time_feed_decision(self):
        source=Path(__file__).parent/"native/craftai/qa"
        product=(source/"P0ProductRuntime.java").read_text()
        gate=(source/"P0ModelGate.java").read_text()
        self.assertIn("return select(DeliveryAction.FEED_FRESH,stock,ready,carrying,feed);",product)
        self.assertNotIn("return DeliveryAction.FEED_FRESH;",product)
        self.assertIn('!freshFeedRequested && (model==null || model.feedAuthorized())',product)
        self.assertIn('commands==4 && "feed".equals(lastAccepted)',gate)
        self.assertLess(product.index("freshFeedRequested=true;"),product.index('actualWorld("feed"'))

    def test_no_prelaunch_boundary_means_no_provider_post(self):
        with TemporaryDirectory() as base:
            root=Path(base)
            env={"APPROVED_PRIMARY_URL":"https://approved.invalid/v1","APPROVED_PRIMARY_MODEL":"example",
                 "APPROVED_PRIMARY_KEY":"synthetic-key"}
            broker=ModelLane(root/"stage/game/lane",env,transport=lambda *_: self.fail("POST without child proof"))
            broker.lane.mkdir(parents=True)
            (broker.lane/"request-1.json").write_text(
                '{"id":1,"stock":2,"ready_output":0,"companion_stock":0,"companion_feed":1}')
            broker._run()
            self.assertEqual(broker.started,0)
            self.assertIsNotNone(broker.error)

    def test_extra_parameters_do_not_reach_native(self):
        msg=self.response(2,"take")["choices"][0]["message"]
        msg["tool_calls"][0]["function"]["arguments"]='{"action":"take","x":100}'
        with self.assertRaisesRegex(w.Rejected,"invalid_shape"):
            choice(msg,"tool_calls")
        with self.assertRaisesRegex(w.Rejected,"model_snapshot"):
            snapshot({"id":2,"stock":True,"ready_output":2,"companion_stock":0,"companion_feed":1},2)


if __name__=="__main__":
    unittest.main()
