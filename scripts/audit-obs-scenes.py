"""Render catalog scene HTML files as real local-file Browser Sources in OBS."""

import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import textwrap
import time
import uuid

from PIL import Image, ImageDraw, ImageOps
from websockets.sync.client import connect


def scene_rows(assets, shard, shards):
    rows = json.loads((assets / "catalog.json").read_text(encoding="utf-8"))["assets"]
    scenes = sorted((row for row in rows if row["category"] == "scenes"), key=lambda row: row["path"])
    paths = [item["path"] for item in scenes]
    if len(paths) != len(set(paths)) or not paths:
        raise ValueError("Expected a nonempty, unique scene catalog")
    return [(i, row) for i, row in enumerate(scenes, 1) if (i - 1) % shards == shard]


class OBS:
    def __init__(self, session, settings):
        self.session = session
        hello = json.loads(self.session.recv(timeout=6))

        def hash64(value):
            return base64.b64encode(hashlib.sha256(value.encode()).digest()).decode()

        challenge = hello["d"]["authentication"]
        digest = hash64(hash64(settings["server_password"] + challenge["salt"]) + challenge["challenge"])
        self.session.send(json.dumps({"op": 1, "d": {"rpcVersion": 1, "authentication": digest}}))
        assert json.loads(self.session.recv(timeout=8))["op"] == 2

    def ask(self, name, **data):
        token = uuid.uuid4().hex
        self.session.send(json.dumps({"op": 6, "d": {
            "requestType": name, "requestId": token, "requestData": data,
        }}))
        while True:
            message = json.loads(self.session.recv(timeout=15))
            if message["op"] == 7 and message["d"]["requestId"] == token:
                reply = message["d"]
                if not reply["requestStatus"]["result"]:
                    raise ValueError(f"{name}: {reply['requestStatus']}")
                return reply.get("responseData", {})

    def picture(self, name, w, h):
        reply = self.ask("GetSourceScreenshot", sourceName=name, imageFormat="png", imageWidth=w, imageHeight=h)
        with Image.open(io.BytesIO(base64.b64decode(reply["imageData"].split(",", 1)[1])), formats=["PNG"]) as png:
            return png.convert("RGBA")


def capture_scene(obs, scene, assets, item, output):
    index, row = item
    path = (assets / row["path"]).resolve()
    if not path.is_relative_to(assets) or path.suffix.lower() != ".html" or not path.is_file():
        raise ValueError("Catalog source is not a local HTML file under assets")
    name = f"Scene audit {index:03d}"
    width, height = row["width"], row["height"]
    scale = min(1, 560 / width, 440 / height)
    sw, sh = round(width * scale), round(height * scale)
    obs.ask("CreateInput", sceneName=scene, inputName=name, inputKind="browser_source",
            inputSettings={"is_local_file": True, "local_file": str(path), "width": width, "height": height,
                           "shutdown": True, "restart_when_active": False, "fps_custom": True, "fps": 30},
            sceneItemEnabled=True)
    try:
        settings = obs.ask("GetInputSettings", inputName=name)["inputSettings"]
        if (settings["width"], settings["height"]) != (width, height):
            raise ValueError("OBS did not accept the declared dimensions")
        deadline = time.monotonic() + 8
        time.sleep(.65)
        while True:
            frame = obs.picture(name, sw, sh)
            if frame.size != (sw, sh):
                raise ValueError("Unexpected OBS screenshot dimensions")
            if frame.getchannel("A").getbbox():
                break
            if time.monotonic() >= deadline:
                raise ValueError("No visible frame after 8 seconds")
            time.sleep(.35)
        # Let enter animations finish before saving the representative inspection frame.
        time.sleep(.45)
        frame = obs.picture(name, sw, sh)
        if not frame.getchannel("A").getbbox():
            raise ValueError("Source went transparent after first paint")
        canvas = Image.new("RGBA", frame.size, "#182532")
        canvas.alpha_composite(frame)
        image = canvas.convert("RGB")
        image.save(output / f"scene-{index:03d}.png", optimize=True)
        levels = image.getextrema()
        warning = "near-uniform frame; inspect visually" if max(hi-lo for lo, hi in levels) < 12 else None
        return {"state": "rendered", "warning": warning}
    finally:
        obs.ask("RemoveInput", inputName=name)


def contact_sheets(results, output):
    tile_w, tile_h, count = 288, 210, 20
    for start in range(0, len(results), count):
        group = results[start:start+count]
        image = Image.new("RGB", (tile_w*4, tile_h*((len(group)+3)//4)), "#0b131a")
        draw = ImageDraw.Draw(image)
        for slot, row in enumerate(group):
            x, y = tile_w*(slot%4), tile_h*(slot//4)
            draw.rectangle((x+5, y+5, x+tile_w-6, y+169), fill="#162433")
            if row["state"] == "rendered":
                with Image.open(output/f"scene-{row['index']:03d}.png") as shot:
                    thumb = ImageOps.contain(shot, (tile_w-14, 160))
                    image.paste(thumb, (x+(tile_w-thumb.width)//2, y+7+(160-thumb.height)//2))
            else:
                draw.text((x+15,y+25), "FAILED TO RENDER", fill="#ff8d93")
            label = f"{row['index']:03d} {row['title']}"
            draw.multiline_text((x+8, y+174), "\n".join(textwrap.wrap(label, 41, max_lines=2)),
                                fill="#f1f7fb", spacing=2)
        image.save(output/f"contact-{start//count+1:02d}.png", optimize=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shard", type=int, required=True)
    parser.add_argument("--shards", type=int, default=8)
    parser.add_argument("--inventory", action="store_true")
    args = parser.parse_args()
    if not 0 <= args.shard < args.shards:
        parser.error("Shards are numbered from zero")
    assets = (Path(__file__).resolve().parents[1] / "assets").resolve()
    rows = scene_rows(assets, args.shard, args.shards)
    if args.inventory:
        print(json.dumps([{"index": i, **r} for i,r in rows]))
        return 0
    output = Path(os.environ["OBS_SMOKE_OUTPUT"])
    output.mkdir(parents=True, exist_ok=True)
    cfg = json.loads((Path(os.environ["XDG_CONFIG_HOME"]) /
                      "obs-studio/plugin_config/obs-websocket/config.json").read_text())
    for attempt in range(16):
        try:
            session = connect(f"ws://127.0.0.1:{cfg['server_port']}", proxy=None, open_timeout=2, max_size=12 << 20)
            break
        except OSError:
            if attempt == 15:
                raise
            time.sleep(1)
    results = []
    with session:
        obs = OBS(session, cfg)
        version = obs.ask("GetVersion")["obsVersion"]
        assert "browser_source" in obs.ask("GetInputKindList", unversioned=True)["inputKinds"]
        scene = "Native local-file scene audit"
        obs.ask("CreateScene", sceneName=scene)
        obs.ask("SetCurrentProgramScene", sceneName=scene)
        for index, row in rows:
            try:
                result = capture_scene(obs, scene, assets, (index, row), output)
            except (ValueError, OSError) as exc:
                result = {"state": "failed", "reason": str(exc)}
            results.append({"index": index, "path": row["path"], "title": row["title"],
                            "width": row["width"], "height": row["height"], **result})
            print(f"{index:03d} {result['state']}: {row['path']}", flush=True)
            # Keep a partial report if OBS itself exits mid-shard.
            (output/"results.json").write_text(json.dumps({
                "obs": version, "expected": len(rows), "results": results,
            }, indent=2)+"\n")
    contact_sheets(results, output)
    failed = [row["path"] for row in results if row["state"] != "rendered"]
    print(f"OBS {version}: {len(results)-len(failed)}/{len(rows)} scene sources rendered")
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
