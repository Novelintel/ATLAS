import unittest
from unittest import mock

from base import Base, begin
from atlas import studio
from atlas.store import settings


def setUpModule():
    begin()


def fill(key, size=5):
    place = studio.folder(key)
    place.mkdir(parents=True, exist_ok=True)
    for _, name in studio.PACKS[key]["files"].values():
        (place / name.split("/")[-1]).write_bytes(b"x" * size)
    (place / "ready").write_text("{}")


class StudioTests(Base):
    def tearDown(self):
        for key in studio.PACKS:
            studio.remove(key)
        settings.set("image_model", "")
        settings.set("video_model", "")
        super().tearDown()

    def command(self, kind, **more):
        seen = []

        def start(command, **_):
            seen.extend(command)
            raise ValueError("stop here")
        with mock.patch.object(studio, "spawn", start), mock.patch.object(studio.runtime, "diffusion_installed", lambda: {"binary": "sd", "libraries": ""}), mock.patch.object(studio.engine, "borrow"), mock.patch.object(studio.engine, "give_back"):
            with self.assertRaisesRegex(ValueError, "stop here"):
                studio.create(kind, "a red house", None, **more)
        return seen

    def test_choosing_a_model(self):
        with self.assertRaises(ValueError):
            studio.use("dreamshaper-8")
        fill("z-image-turbo")
        fill("dreamshaper-8")
        self.assertEqual(studio.active("image"), "z-image-turbo")
        studio.use("dreamshaper-8")
        self.assertEqual([item["id"] for item in studio.view() if item["active"]], ["dreamshaper-8"])
        studio.remove("dreamshaper-8")
        self.assertEqual(studio.active("image"), "z-image-turbo")

    def test_every_model_builds_its_command(self):
        for key, pack in studio.PACKS.items():
            with self.subTest(key):
                fill(key)
                studio.use(key)
                command = self.command(pack["kind"], shape="wide")
                for option, (_, name) in pack["files"].items():
                    self.assertEqual(command[command.index(option) + 1], str(studio.folder(key) / name.split("/")[-1]))
                wide, high = (int(command[command.index(option) + 1]) for option in ("-W", "-H"))
                self.assertTrue(wide > high and wide % 16 == high % 16 == 0)
                self.assertEqual(pack["options"][0], "--steps")
                if pack["kind"] == "video":
                    self.assertEqual((int(command[command.index("--video-frames") + 1]) - 1) % 4, 0)

    def test_changing_a_picture(self):
        fill("flux2-klein-4b")
        studio.use("flux2-klein-4b")
        self.assertIn("-r", self.command("image", source="/a.png"))
        fill("z-image-turbo")
        studio.use("z-image-turbo")
        self.assertIn("-i", self.command("image", source="/a.png"))

    def test_shared_files_are_loaded_once(self):
        fill("wan-1.3b")
        loaded = []

        def fetch(url, target, size, *_):
            loaded.append(target.name)
            target.write_bytes(b"y" * size)
        job = mock.Mock()
        wanted = [(repo, name, 5, "") for repo, name in studio.PACKS["wan22-5b"]["files"].values()]
        with mock.patch.object(studio, "current", lambda key: wanted), mock.patch.object(studio.runtime, "ensure_diffusion"), mock.patch.object(studio.net, "fetch", fetch):
            studio.fetcher("wan22-5b")(job)
        self.assertEqual(sorted(loaded), ["Wan2.2-TI2V-5B-Q4_K_M.gguf", "Wan2.2_VAE.safetensors"])
        studio.remove("wan-1.3b")
        self.assertEqual((studio.folder("wan22-5b") / "umt5-xxl-encoder-Q4_K_M.gguf").read_bytes(), b"xxxxx")
        self.assertEqual(studio.active("video"), "wan22-5b")


if __name__ == "__main__":
    unittest.main()
