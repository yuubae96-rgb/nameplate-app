"""Independently color each prepared reference using the existing image API."""
import argparse
import base64
from functools import lru_cache
import hashlib
import io
import json
import math
import os
from pathlib import Path
import tempfile
from urllib.request import Request, urlopen

from PIL import Image, ImageOps

ENDPOINT = "https://vnnvuxccazkdzwqjmntz.supabase.co/functions/v1/youtube-video-maker-safe"
PROMPT = (
    "Colorize only. Preserve exact geometry, crop, faces, objects, lettering, shadows "
    "and film texture. Use natural skin and plausible period colors. Keep each person's "
    "clothes and each object's colors consistent. Avoid bleeding, orange skin and invented detail."
)
RATIOS = {"1:1": 1, "4:3": 4/3, "3:4": 3/4, "16:9": 16/9, "9:16": 9/16}


def atomic_write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            output.write(data)
            output.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


@lru_cache(maxsize=1)
def vertex_session():
    from google.auth import default
    from google.auth.transport.requests import AuthorizedSession

    credentials, _ = default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    return AuthorizedSession(credentials)


def request_image(endpoint, jpeg, ratio):
    encoded = base64.b64encode(jpeg).decode()
    if endpoint.startswith("https://aiplatform.googleapis.com/"):
        response = vertex_session().post(endpoint, json={
            "contents": [{"role": "user", "parts": [
                {"text": PROMPT},
                {"inlineData": {"mimeType": "image/jpeg", "data": encoded}},
            ]}],
            "generationConfig": {
                "responseModalities": ["IMAGE"],
                "imageConfig": {"aspectRatio": ratio},
            },
        }, timeout=180)
        response.raise_for_status()
        for candidate in response.json().get("candidates", []):
            for part in candidate.get("content", {}).get("parts", []):
                inline = part.get("inlineData", {})
                if not part.get("thought") and inline.get("mimeType", "").startswith("image/"):
                    return inline.get("data")
        return None

    request = Request(endpoint, data=json.dumps({
        "action": "generateImage", "prompt": PROMPT, "aspectRatio": ratio,
        "sceneReference": "data:image/jpeg;base64," + encoded, "refineMode": True,
    }).encode(), headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=180) as response:
        return json.load(response).get("data")


def generate(source, endpoint):
    with Image.open(io.BytesIO(source)) as original:
        image = original.convert("RGB")
    image.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
    ratio = min(RATIOS, key=lambda key: abs(math.log(image.width / image.height / RATIOS[key])))
    # Pad to the requested aspect ratio so recovering the crop preserves geometry.
    width = max(image.width, round(image.height * RATIOS[ratio]))
    height = max(image.height, round(image.width / RATIOS[ratio]))
    padded = ImageOps.pad(image, (width, height), color="black")
    encoded = io.BytesIO()
    padded.save(encoded, format="JPEG", quality=95)
    data = request_image(endpoint, encoded.getvalue(), ratio)
    if not isinstance(data, str) or not data:
        raise ValueError("Image service did not return a colored image")
    with Image.open(io.BytesIO(base64.b64decode(data, validate=True))) as returned:
        if abs(math.log(returned.width / returned.height / RATIOS[ratio])) > 0.08:
            raise ValueError("Image service returned an incompatible aspect ratio")
        aligned = returned.convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
    x, y = (width - image.width) // 2, (height - image.height) // 2
    output = io.BytesIO()
    aligned.crop((x, y, x + image.width, y + image.height)).save(output, format="PNG")
    return output.getvalue()


def color_references(manifest_path, output, endpoint):
    output.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    results = []
    for index, shot in enumerate(manifest["shots"]):
        references = []
        for reference in shot["references"]:
            source = (manifest_path.parent / reference["image"]).read_bytes()
            # Include the request parameters so changed settings never reuse old results.
            digest = hashlib.sha256(source + json.dumps([reference["frame"], endpoint, PROMPT, RATIOS]).encode()).hexdigest()
            name = f"shot-{index:04d}-frame-{reference['frame']:08d}-{digest[:16]}.png"
            target = output / name
            if not target.exists():
                atomic_write(target, generate(source, endpoint))
            references.append({"frame": reference["frame"], "image": name})
            print(f"Reference ready: shot {index + 1}, frame {reference['frame']}", flush=True)
        results.append({"start": shot["start"], "end_exclusive": shot["end_exclusive"], "references": references})
    result = {"stage": "ai_references_generated", "shots": results}
    atomic_write(output / "manifest.json", (json.dumps(result, indent=2) + "\n").encode())
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    color_references(args.manifest, args.output, os.getenv("MIRAI_IMAGE_ENDPOINT", ENDPOINT))
