from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import native_closeout as close
from test_same_world import FIXTURE, replay


NONCE = "aabbccddaabbccdd"
SCOPE = ["craftai-p0-" + NONCE, NONCE]
POS = (-18, -59, 17)
DUST = "mekanism:dust_iron"


class NativeCloseout(unittest.TestCase):
    """Synthetic decoded Anvil/level controls only; not live gameplay evidence."""

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.game = Path(self.tmp.name).resolve()
        self.saved = self.game / "saves" / SCOPE[0]
        self.saved.mkdir(parents=True)
        (self.saved / "session.lock").touch()
        self.frames = [dict(row, scope=SCOPE) for row in replay()[:-1]]
        self.level = dict(LevelName=SCOPE[0], GameType=1, allowCommands=0,
                          WorldGenSettings={"dimensions": {"minecraft:overworld": {
                              "generator": {"type": "minecraft:flat"}}}})
        self.tile = dict(zip("xyz", POS, strict=True), id="minecraft:chest", Items=[
            dict(Slot=0, id=DUST, count=3),
            dict(Slot=12, id=DUST, count=5),
            dict(Slot=13, id=DUST, count=1, components={"minecraft:custom_name": "ignored variant"}),
            dict(Slot=14, id="minecraft:diamond", count=20),
        ])
        self.block = "minecraft:chest"

    def score(self, **changes):
        def region(world, cx, cz):
            self.assertEqual((world, cx, cz), (self.saved, -2, 1))
            return {"block_entities": [self.tile, dict(self.tile, x=POS[0]+1)]}

        def nbt(path):
            self.assertEqual(path, self.saved / "level.dat")
            return {"Data": self.level}

        callbacks = dict(nbt=nbt, region=region, named_block=lambda *_: self.block,
                         not_locked=lambda lock: lock == self.saved / "session.lock")
        return close.checked_report(FIXTURE, self.game, NONCE, POS, self.frames,
                                    changes.pop("status", 0), **(callbacks | changes))

    def test_independent_saved_stock(self):
        self.assertEqual(self.score()["delivery"]["final"], 8)

    def test_unclean_or_unlocked_or_alternate_save_cannot_pass(self):
        for kwargs, label in [(dict(status=1), "client_did_not_exit_cleanly"),
                              (dict(not_locked=lambda _: False), "native_world_closed")]:
            with self.subTest(label=label), self.assertRaisesRegex(close.oracle.InvalidTrace, label):
                self.score(**kwargs)
        (self.saved.parent / "other").mkdir()
        with self.assertRaisesRegex(close.oracle.InvalidTrace, "native_world_closed"):
            self.score()

    def test_wrong_native_data_cannot_pass(self):
        primary = deepcopy(self.tile["Items"])
        for change, label in [
            (lambda: self.tile["Items"][0].update(count=2), "save_closeout"),
            (lambda: self.tile["Items"][1].update(Slot=0), "saved_chest_slot"),
            (lambda: self.tile.update(id="minecraft:barrel"), "saved_chest_entity"),
            (lambda: setattr(self, "block", "minecraft:barrel"), "saved_chest_block"),
        ]:
            self.tile.update(id="minecraft:chest", Items=deepcopy(primary))
            self.block = "minecraft:chest"
            change()
            with self.subTest(label=label), self.assertRaisesRegex(close.oracle.InvalidTrace, label):
                self.score()


if __name__ == "__main__":
    unittest.main()
