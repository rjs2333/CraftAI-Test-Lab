"""Offline boundary tests; optional actual registered World entry against a deterministic native simulator."""
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest

from real_model_isolation import PROOF
from world_model_runner import WorldError,WorldLane,atomic,load


class WorldProof(unittest.TestCase):
    def test_parse_requires_both_world_and_actual_sdk_acknowledgements(self):
        raw={"receipt":"CWM1|fed|true|101|1|0|1|1|0","callback":"qa-p0-native-1","owner_replied":False}
        view={"production":{"actionReceipt":{"action":"feed","outcome":"applied","quantity":1}}}
        self.assertEqual(WorldLane.movement("feed",view,raw)["quantity"],1)
        with self.assertRaisesRegex(WorldError,"world_action_not_proven"):
            WorldLane.movement("feed",view,None)
        with TemporaryDirectory() as tmp:
            fifo=Path(tmp)/"not-receipt.json"
            os.mkfifo(fifo)
            with self.assertRaisesRegex(WorldError,"file_receipt"):
                load(fifo)

    @unittest.skipUnless(os.environ.get("CRAFTAI_TEST_WORLD"),"published World checkout optional in offline-only tests")
    def test_actual_registered_world_broker_with_native_protocol_simulator(self):
        root=Path(os.environ["CRAFTAI_TEST_WORLD"]).resolve()
        with TemporaryDirectory() as base:
            home=Path(base)/"mount"
            game=home/"stage/game";game.mkdir(parents=True)
            (home/"native-isolation-ok").write_bytes(PROOF)
            lane=WorldLane(home,game,root)
            lane.start()
            self.addCleanup(lane.end)
            dims=["craftai-p0-fixture","owner","companion","minecraft:overworld","craftai-p0-fixture"]
            ident=hashlib.sha256(json.dumps([dims,1],separators=(",",":")).encode()).hexdigest()
            pos=[12,64,-3]; machine=[14,64,-3]
            atomic(lane.lane/"context.json",dict(zip(("world","owner","companion","dimension","session"),dims))|
                    {"chest":pos,"machine":machine,"order":ident,"goal":"把这个箱子的铁粉补到 8 个。",
                     "tick":100,"owner_pos":[13,64,-3]})
            native_count=0; action_index=0
            actions=("start","take","put","feed","take","put")
            stock=2; bag=0; output=2; ore=1; input=0; puts=0; writes=[]
            item,feed="mekanism:dust_iron","minecraft:iron_ore"
            deadline=time.monotonic()+10
            for action_index,action in enumerate(actions,1):
                if action_index==2:stock=4
                if action_index==5:input=0;output=2
                atomic(lane.lane/f"world-{action_index}.json",{"index":action_index,"action":action})
                result=lane.lane/f"world-r-{action_index}.json"
                while not result.exists() and time.monotonic()<deadline:
                    src=lane.lane/f"lua-{native_count+1}.json"
                    if not src.exists():time.sleep(.01);continue
                    query=load(src)["lua"];native_count+=1
                    tick=100+native_count
                    if query.startswith("local r=workshop.delivery.take"):
                        writes.append("take")
                        bag+=output;output=0
                        reply=["CWM1","taken","true",tick,2,2,0,0,bag]
                    elif query.startswith("local r=workshop.delivery.feed"):
                        writes.append("feed")
                        ore=0;input=1
                        reply=["CWM1","fed","true",tick,1,0,1,1,0]
                    elif query.startswith("local r=workshop.delivery."):
                        if query.startswith("local r=workshop.delivery.advance"):
                            writes.append("put")
                            puts+=1;stock+=bag;bag=0
                        reason="completion_readback" if stock==8 else "single_deposit_done" if puts else ""
                        state="completed" if stock==8 else "blocked" if puts else "working"
                        reply=["CWD1",ident,state,item,stock,8-stock,-1,"false",0,reason]
                    elif query.startswith("local r=workshop.production.observe"):
                        reply=["CWV1",item,"observed",stock,"observed",tick,
                               "progress_recorded" if input else "no_progress_recorded",1 if input else 0,
                               20,feed if input else "",input,item if output else "",output,1000,10,
                               "not_reported","not_reported"]
                    elif query.startswith("local g=workshop.bag.gap"):
                        n=bag if item in query else ore
                        reply=["CW1","observed",n,1,max(0,1-n),tick]
                    elif query.startswith("numen.gui.close"):reply=["CWMENU","closed"]
                    elif query.startswith("numen.use.block"):reply=["CWMENU","attempted"]
                    else:self.fail(query)
                    atomic(lane.lane/f"lua-r-{native_count}.json",{"index":native_count,"ok":True,
                            "receipt":"|".join(map(str,reply)), "callback":f"qa-p0-native-{native_count}",
                            "owner_replied":False})
                self.assertTrue(result.exists(),(lane.error,action, native_count))
                self.assertTrue(load(result)["ok"],(lane.error,action,native_count))
            self.assertEqual(writes,["take","put","feed","take","put"])
            self.assertEqual(stock,8)
            lane.end()


if __name__=="__main__":
    unittest.main()
