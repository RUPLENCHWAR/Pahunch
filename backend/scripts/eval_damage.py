"""Camera damage-check accuracy, including truck-cab conditions.

Photos:
  ~/pahunch-eval/photos/real/       damaged_*.jpg / good_*.jpg   (taken by the team on a phone)
  ~/pahunch-eval/photos/synthetic/  damaged_*.png / good_*.png   (made by `--generate` with an image model; labelled synthetic)
Each photo is also degraded the way a driver's photo often is in a truck cab: motion blur (vibration), low light with
sensor noise, glare, heavy JPEG compression, and a far/small shot. Every version goes through the same Gemini check the
app uses (app/agent/vision.py). Accuracy, precision, recall and "asked to retake" are reported per source and condition.

  python scripts/eval_damage.py --generate 12      # make 12 damaged + 12 good synthetic photos (once)
  python scripts/eval_damage.py --out ~/eval_damage.json
"""

import argparse
import asyncio
import io
import json
import os
import random
import statistics
import time
from pathlib import Path

from PIL import Image, ImageEnhance, ImageFilter

ROOT = Path(os.path.expanduser("~/pahunch-eval/photos"))
IMAGE_MODELS = ["imagen-4.0-fast-generate-001", "imagen-4.0-generate-001", "imagen-3.0-fast-generate-001", "imagen-3.0-generate-002"]

DAMAGED = [
    "a crushed brown cardboard carton of packaged atta flour, one corner caved in, on a shop floor, phone photo",
    "a torn 10 kg flour sack with flour spilling out, inside a delivery truck, phone photo",
    "a dented metal edible-oil tin leaking oil onto a wooden floor, phone photo",
    "a water-soaked cardboard carton with dark wet patches and sagging sides, in a small kirana shop, phone photo",
    "a stack of soap cartons where the top carton is ripped open and boxes are falling out, phone photo",
    "a cardboard box of glass bottles, one bottle broken, liquid stain on the box, phone photo",
    "a sugar sack with a long tear and sugar on the ground next to a delivery tempo, phone photo",
    "a squashed carton with tape burst open and packets visible, on a truck floor, phone photo",
    "two cartons, one badly crushed and one fine, close-up phone photo in a warehouse",
    "a wet and torn carton of biscuits at a shop counter, phone photo",
    "a metal tin with a deep dent and a puncture, on a steel shelf, phone photo",
    "a carton crushed flat under a heavier box in the back of a truck, phone photo",
]
GOOD = [
    "a sealed brown cardboard carton of packaged atta flour on a shop floor, clean and undamaged, phone photo",
    "a neat stack of sealed soap cartons inside a delivery truck, phone photo",
    "a shiny undamaged metal edible-oil tin on a wooden floor, phone photo",
    "an intact 10 kg flour sack, stitched and clean, on a shop counter, phone photo",
    "three sealed cartons with intact tape in a small kirana shop, phone photo",
    "a sealed box of glass bottles, undamaged, on a warehouse shelf, phone photo",
    "an unopened sugar sack next to a delivery tempo, phone photo",
    "a clean sealed carton of biscuits at a shop counter, phone photo",
    "a pallet of undamaged cartons wrapped in plastic film, phone photo",
    "an undamaged metal tin on a steel shelf, phone photo",
    "a sealed carton in the back of a truck, corners sharp, phone photo",
    "two intact cartons side by side on a tiled floor, phone photo",
]


def generate(n: int) -> None:
    from google import genai
    from google.genai import types

    client = genai.Client(vertexai=True, project=os.environ.get("PAHUNCH_GCP_PROJECT", "pahunch-ai"), location="us-central1")
    out = ROOT / "synthetic"
    out.mkdir(parents=True, exist_ok=True)
    model = None
    for label, prompts in (("damaged", DAMAGED[:n]), ("good", GOOD[:n])):
        for i, prompt in enumerate(prompts):
            path = out / f"{label}_{i:02d}.png"
            if path.exists():
                continue
            for m in ([model] if model else IMAGE_MODELS):
                try:
                    r = client.models.generate_images(model=m, prompt=prompt, config=types.GenerateImagesConfig(number_of_images=1))
                    path.write_bytes(r.generated_images[0].image.image_bytes)
                    model = m
                    print("generated", path.name, "with", m, flush=True)
                    break
                except Exception as e:  # noqa: BLE001
                    print("model", m, "failed:", repr(e)[:160], flush=True)
            else:
                raise SystemExit("No image model worked – check the model list above")
    (out / "MODEL.txt").write_text(f"synthetic, generated with {model}\n")


# ---------------------------------------------------------------- truck-cab conditions
def _jpeg(img: Image.Image, q: int = 85) -> bytes:
    b = io.BytesIO()
    img.convert("RGB").save(b, "JPEG", quality=q)
    return b.getvalue()


def motion_blur(img: Image.Image) -> Image.Image:
    """Horizontal shake: squeeze the width and stretch it back (a strong sideways smear), plus a slight overall blur."""
    w, h = img.size
    smear = img.convert("RGB").resize((max(1, w // 12), h), Image.BILINEAR).resize((w, h), Image.BILINEAR)
    return smear.filter(ImageFilter.GaussianBlur(1.5))


def low_light(img: Image.Image, seed: int) -> Image.Image:
    dark = ImageEnhance.Brightness(img.convert("RGB")).enhance(0.25)
    rnd = random.Random(seed)
    px = dark.load()
    w, h = dark.size
    for _ in range(w * h // 8):
        x, y = rnd.randrange(w), rnd.randrange(h)
        r, g, b = px[x, y]
        n = rnd.randint(-25, 25)
        px[x, y] = (max(0, min(255, r + n)), max(0, min(255, g + n)), max(0, min(255, b + n)))
    return dark


def glare(img: Image.Image) -> Image.Image:
    base = img.convert("RGB")
    w, h = base.size
    overlay = Image.new("RGB", (w, h), (255, 255, 240))
    mask = Image.radial_gradient("L").resize((w // 2, h // 2)).point(lambda v: 255 - v)
    full = Image.new("L", (w, h), 0)
    full.paste(mask, (w // 6, h // 8))
    return Image.composite(overlay, base, full.point(lambda v: int(v * 0.85)))


def far(img: Image.Image) -> Image.Image:
    w, h = img.size
    small = img.convert("RGB").resize((w // 4, h // 4))
    canvas = Image.new("RGB", (w, h), (120, 110, 100))
    canvas.paste(small, (w // 3, h // 3))
    return canvas


CONDITIONS = {
    "original": lambda im, s: _jpeg(im),
    "motion_blur": lambda im, s: _jpeg(motion_blur(im)),
    "low_light": lambda im, s: _jpeg(low_light(im, s)),
    "glare": lambda im, s: _jpeg(glare(im)),
    "jpeg_q15": lambda im, s: _jpeg(im, 15),
    "far_away": lambda im, s: _jpeg(far(im)),
}


async def evaluate(out: str, limit_conditions: list[str]) -> None:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from app.agent.vision import GeminiDamageChecker
    from app.config import get_settings

    checker = GeminiDamageChecker(get_settings())
    photos = [(src, p) for src in ("real", "synthetic") for p in sorted((ROOT / src).glob("*"))
              if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp") and p.name.split("_")[0] in ("damaged", "good")]
    if not photos:
        raise SystemExit(f"No photos in {ROOT}/real or {ROOT}/synthetic")
    runs = []
    sem = asyncio.Semaphore(4)

    async def one(src: str, path: Path, cond: str, seed: int) -> None:
        img = Image.open(path)
        img.thumbnail((1280, 1280))
        data = CONDITIONS[cond](img, seed)
        truth = path.name.startswith("damaged")
        async with sem:
            try:
                r = await checker.check(data, "image/jpeg")
                v = r.verdict
                retake = v.image_quality != "good" or v.confidence < 0.5
                runs.append({"source": src, "photo": path.name, "condition": cond, "truth_damaged": truth,
                             "said_damaged": v.is_damaged, "confidence": v.confidence, "quality": v.image_quality,
                             "retake": retake, "latency_ms": r.latency_ms, "model": r.model})
            except Exception as e:  # noqa: BLE001
                runs.append({"source": src, "photo": path.name, "condition": cond, "truth_damaged": truth, "error": repr(e)[:160]})

    await asyncio.gather(*(one(src, p, c, i) for i, (src, p) in enumerate(photos) for c in limit_conditions))

    def stats(rs: list[dict]) -> dict:
        ok = [r for r in rs if "error" not in r]
        decided = [r for r in ok if not r["retake"]]
        tp = sum(r["truth_damaged"] and r["said_damaged"] for r in decided)
        tn = sum(not r["truth_damaged"] and not r["said_damaged"] for r in decided)
        fp = sum(not r["truth_damaged"] and r["said_damaged"] for r in decided)
        fn = sum(r["truth_damaged"] and not r["said_damaged"] for r in decided)
        lat = [r["latency_ms"] for r in ok]
        return {"photos": len(rs), "errors": len(rs) - len(ok), "asked_retake": len(ok) - len(decided),
                "accuracy_when_decided": round((tp + tn) / len(decided), 3) if decided else None,
                "precision": round(tp / (tp + fp), 3) if tp + fp else None, "recall": round(tp / (tp + fn), 3) if tp + fn else None,
                "false_positives": fp, "false_negatives": fn,
                "latency_p50_ms": int(statistics.median(lat)) if lat else None}

    summary = {f"{src}/{cond}": stats([r for r in runs if r["source"] == src and r["condition"] == cond])
               for src in ("real", "synthetic") for cond in limit_conditions
               if any(r["source"] == src and r["condition"] == cond for r in runs)}
    model_note = (ROOT / "synthetic" / "MODEL.txt").read_text().strip() if (ROOT / "synthetic" / "MODEL.txt").exists() else ""
    report = {"measured_at": time.strftime("%Y-%m-%d %H:%M:%S %Z"), "checker_model": checker.model,
              "synthetic_note": model_note, "summary": summary, "runs": runs}
    Path(out).write_text(json.dumps(report, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--generate", type=int, default=0)
    ap.add_argument("--conditions", default=",".join(CONDITIONS))
    ap.add_argument("--out", default=os.path.expanduser("~/eval_damage.json"))
    a = ap.parse_args()
    if a.generate:
        generate(a.generate)
    else:
        asyncio.run(evaluate(a.out, a.conditions.split(",")))
