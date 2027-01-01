"""Capability-based artwork tools for automatically requested timeline frames.

ChatGPT-plan OAuth does not include image-generation tool access.
A configured Gemini API key enables Nano Banana; a conventional OpenAI API
key enables GPT Image. This module never accepts OAuth access tokens.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
from io import BytesIO
import os
from pathlib import Path
from uuid import uuid4

import requests
from . import gemini_transport
from PIL import Image, UnidentifiedImageError


# Persist these exact IDs in Settings independently of the chosen text model.
# "auto" retains the historical preferred-provider behavior for upgrades.
# Explicit selections never silently switch to a different billed model.
IMAGE_MODEL_CHOICES = (
    ("Automatic (use configured image API)", "auto"),
    ("Local · Flux 2 Klein", "local:flux2"),
    ("Local · MiniMax H3-Image", "local:h3_image"),
    ("Local · Pony Realism v2.2", "local:pony"),
    ("Gemini · Nano Banana 3", "gemini:gemini-nano-banana-3"),
    ("Gemini · Nano Banana 2.1", "gemini:gemini-nano-banana-2.1"),
    ("Gemini · Flash Lite Image (fast)", "gemini:gemini-3.1-flash-lite-image"),
    ("Gemini · Flash Image", "gemini:gemini-3.1-flash-image"),
    ("Gemini · Pro Image", "gemini:gemini-3-pro-image"),
    ("OpenAI · GPT Image 2.5 Flare", "openai:gpt-image-2.5-flare"),
    ("OpenAI · GPT Image 2.5 Sunburst", "openai:gpt-image-2.5-sunburst"),
    ("OpenAI · GPT Image 2", "openai:gpt-image-2"),
    ("OpenAI · GPT Image 1", "openai:gpt-image-1"),
    ("OpenAI · GPT Image 1 mini", "openai:gpt-image-1-mini"),
)
DEFAULT_IMAGE_MODELS = {
    "gemini": "gemini-3.1-flash-lite-image",
    "openai": "gpt-image-2.5-flare",
}
IMAGE_MODEL_IDS = {value for _label, value in IMAGE_MODEL_CHOICES}


@dataclass(frozen=True)
class ArtworkTool:
    provider: str
    model: str
    api_key: str
    config: dict | None = None

    @property
    def label(self) -> str:
        return {"gemini": "Google Gemini / Nano Banana", "openai": "OpenAI API / GPT Image",
                "local": "Local MiniMax H3-Image" if self.model == "h3_image" else "Local Pony Realism" if self.model == "pony" else "Local Flux 2 Klein"}.get(self.provider, self.provider)


def available_artwork_tools(
    keys: dict[str, object], preferred: str = "", selected: str = "auto"
) -> list[ArtworkTool]:
    """Resolve configured image-capable API tools, never ChatGPT plan OAuth.

    Automatic mode keeps existing provider priority. An explicit model is
    authoritative: absent credentials leave the artwork pending rather than
    silently sending a chargeable request through another provider.
    """
    if selected != "auto":
        if selected not in IMAGE_MODEL_IDS:
            return []
        provider, model = selected.split(":", 1)
        if provider == "local":
            config = keys.get("local")
            if not isinstance(config, dict):
                return []
            config = dict(config)
            if model in ("pony", "h3_image"):
                config['image_variant'] = model
            elif config.get('flux_variant') in ('4b','9b'):
                config['image_variant'] = config['flux_variant']
            elif config.get('image_variant') in ('pony','h3_image'):
                config['image_variant'] = '9b' if '9b' in str(config.get('image_model','')).lower() else '4b'
            return [ArtworkTool("local", model, "", config)]
        key = str(keys.get(provider) or "").strip()
        return [ArtworkTool(provider, model, key)] if key else []

    # ChatGPT OAuth is intentionally NOT an image-generation credential.
    priority = (preferred, "openai" if preferred == "gemini" else "gemini") if (
        preferred in DEFAULT_IMAGE_MODELS
    ) else ("gemini", "openai")
    return [
        ArtworkTool(provider, DEFAULT_IMAGE_MODELS[provider], str(keys.get(provider)).strip())
        for provider in priority if str(keys.get(provider) or "").strip()
    ]


class ArtworkAPIError(RuntimeError):
    """A human-readable image-provider failure; no API keys or image payloads."""


def _check_image_response(response, tool: ArtworkTool) -> None:
    """Show the actual provider JSON error instead of '400 Bad Request for URL'.

    Do not log response bodies or request JSON: both may contain private
    reference artwork or bearer credentials.
    """
    try:
        response.raise_for_status()
        return
    except requests.HTTPError as error:
        try:
            body = response.json()
        except (ValueError, TypeError):
            body = {}
        details = body.get("error") if isinstance(body, dict) else None
        if not isinstance(details, dict):
            details = {}
        message = str(details.get("message") or "").strip()
        code = str(details.get("code") or details.get("status") or "").strip()
        parameter = str(details.get("param") or "").strip()
        status = getattr(response, "status_code", "") or getattr(
            getattr(error, "response", None), "status_code", ""
        )
        readable = message or "The provider rejected this image-generation request."
        readable = readable.replace(tool.api_key, "[redacted]") if tool.api_key else readable
        # Provider errors may be verbose; do not expose entire unknown bodies.
        readable = readable[:850]
        context = f" {code}" if code else ""
        if parameter:
            context += f" (parameter: {parameter[:70]})"
        raise ArtworkAPIError(
            f"{tool.provider.title()} image model {tool.model}: "
            f"HTTP {status or 'error'}{context} — {readable}"
        ) from error


def _png_payload(payload: bytes) -> bytes:
    if not payload or len(payload) > 35 * 1024 * 1024:
        raise ValueError("Generated image is empty or too large.")
    try:
        with Image.open(BytesIO(payload)) as image:
            image.load()
            if image.format == "PNG":
                return payload
            result = BytesIO()
            image.convert("RGB").save(result, format="PNG")
            return result.getvalue()
    except (UnidentifiedImageError, OSError, ValueError) as error:
        raise ValueError("Image tool did not return a usable image.") from error


def _decode(value: str) -> bytes:
    return _png_payload(base64.b64decode(value, validate=True))


def _source_png(path: str) -> bytes:
    """Read a genuine local image, bounded for model inline/multipart inputs."""
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"Artwork source image is missing: {source.name}")
    if source.stat().st_size > 100 * 1024 * 1024:
        raise ValueError("Source image is too large to process (100 MB limit).")
    result = BytesIO()
    with Image.open(source) as image:
        image.load()
        if image.width * image.height > 50_000_000:
            raise ValueError("Source image dimensions are too large to edit.")
        image.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
        image.convert("RGB").save(result, format="PNG")
    return result.getvalue()


def _reference_bytes(reference: dict) -> bytes:
    """Decode a trusted project visual reference, never an AI-supplied URL."""
    if reference.get("path"):
        return _source_png(str(reference["path"]))
    encoded = str(reference.get("image") or "")
    if not encoded.startswith(("data:image/png;base64,", "data:image/jpeg;base64,",
                               "data:image/webp;base64,")):
        raise ValueError("Reference artwork is not a supported inline image.")
    raw = base64.b64decode(encoded.split(",", 1)[1], validate=True)
    if len(raw) > 30 * 1024 * 1024:
        raise ValueError("Reference artwork exceeds the 30 MB input limit.")
    with Image.open(BytesIO(raw)) as source:
        source.load()
        if source.width * source.height > 50_000_000:
            raise ValueError("Reference image dimensions are too large.")
        # Seven 2K PNGs can exhaust multipart or Gemini inline limits.
        # Project originals remain untouched; provider references are reduced.
        source.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
        output = BytesIO()
        source.convert("RGB").save(output, format="PNG")
        return output.getvalue()


def _image_inputs(source_path: str, references: list[dict] | None) -> list[tuple[str, bytes]]:
    """Keep the edit target FIRST, then named continuity/reference artwork."""
    result = []
    if source_path:
        result.append(("SOURCE IMAGE — edit this frame", _source_png(source_path)))
    for record in (references or [])[:7]:
        label = str(record.get("label") or "Reference image")[:150]
        result.append((label, _reference_bytes(record)))
    return result


def _referenced_prompt(prompt: str, images, source_path: str, *, h3=False) -> str:
    if not images:
        return prompt
    if h3:
        details = "\n".join(f"<Picture {i}>: {label}" for i, (label, _) in enumerate(images, 1))
        task = ("Edit <Picture 1> only. Use the other pictures as labeled guides." if source_path else
                "Create a new frame. Use the pictures as labeled guides for identity, style and continuity.")
        return f"{task}\n{details}\n\n{prompt}"
    details = "\n".join(f"Image {index}: {label}" for index, (label, _) in enumerate(images, 1))
    direction = (
        "Image 1 is the primary editing target; modify ONLY that frame and use the "
        "remaining images for their labeled reference/continuity roles."
        if source_path else
        "Create a new frame using the images as labeled identity, composition, "
        "style or timeline-continuity guides, not as extra subjects to insert."
    )
    return f"{prompt}\n\nVISUAL INPUTS IN ORDER:\n{details}\n{direction}"


def _report_artwork(prompt, pictures, details):
    from .local_generation import LOCAL_PROGRESS
    notify = LOCAL_PROGRESS.get()
    if notify:
        from .artwork_activity import report
        report(notify, prompt, pictures, details)


def _openai_image(
    prompt: str, tool: ArtworkTool, source_path: str = "",
    references: list[dict] | None = None,
) -> bytes:
    images = _image_inputs(source_path, references)
    prompt = _referenced_prompt(prompt, images, source_path)
    _report_artwork(prompt, images, "1536 × 1024")
    if images:
        # Image edits support one or multiple images. They are also used to
        # generate NEW images from existing artwork references.
        files = (
            {"image": ("source.png", images[0][1], "image/png")}
            if len(images) == 1 else
            [("image[]", (f"reference-{i}.png", data, "image/png"))
             for i, (_, data) in enumerate(images, 1)]
        )
        response = requests.post(
            "https://api.openai.com/v1/images/edits",
            headers={"Authorization": "Bearer " + tool.api_key},
            data={"model": tool.model, "size": "1536x1024", "n": "1",
                  "prompt": prompt},
            files=files,
            timeout=240,
        )
    else:
        response = requests.post(
            "https://api.openai.com/v1/images/generations",
            headers={"Authorization": "Bearer " + tool.api_key,
                     "Content-Type": "application/json"},
            json={"model": tool.model, "size": "1536x1024", "n": 1, "prompt": prompt},
            timeout=240,
        )
    _check_image_response(response, tool)
    return _decode(response.json()["data"][0]["b64_json"])


def _gemini_image(
    prompt: str, tool: ArtworkTool, source_path: str = "",
    references: list[dict] | None = None,
) -> bytes:
    """Gemini image generation with named timeline and project artwork inputs."""
    images = _image_inputs(source_path, references)
    prompt = _referenced_prompt(prompt, images, source_path)
    _report_artwork(prompt, images, "16:9")
    parts = [{"text": prompt}]
    for _, data in images:
        parts.append({"inlineData": {"mimeType": "image/png",
                                     "data": base64.b64encode(data).decode("ascii")}})
    response = gemini_transport.post(
        gemini_transport.model_url(tool.model) + ":generateContent",
        headers={"x-goog-api-key": tool.api_key,
                 "Content-Type": "application/json"},
        json={
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "responseModalities": ["IMAGE"],
                # generateContent accepts native ImageConfig with string
                # aspectRatio, NOT responseFormat.image's enum-valued fields.
                # Flash Lite only produces 1K, so omit redundant imageSize.
                "imageConfig": {"aspectRatio": "16:9"},
            },
        },
        timeout=240,
    )
    _check_image_response(response, tool)
    for candidate in response.json().get("candidates", []):
        for part in (candidate.get("content") or {}).get("parts", []):
            image = part.get("inlineData") or part.get("inline_data") or {}
            if image.get("data") and not part.get("thought"):
                return _decode(image["data"])
    raise ValueError("Gemini Flash Lite returned no image data.")


def render_artwork(records: list[dict], tool: ArtworkTool) -> dict[str, str]:
    """Render an already approved batch on a background worker.

    No UI confirmation here: approval is always collected BEFORE calling it.
    """
    from .project_paths import work_directory
    root = work_directory('image')
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    output = {}
    for entry in records[:4]:
        from .local_generation import LOCAL_CANCEL, LOCAL_PROGRESS
        notify = LOCAL_PROGRESS.get()
        cancel=LOCAL_CANCEL.get()
        if cancel is not None and cancel.is_set():raise RuntimeError('Render cancelled')
        if not entry.get("artworkPrompt"):
            continue
        prompt = entry["artworkPrompt"]
        source_path = str(entry.get("sourceImage") or "")
        references = list(entry.get("referenceImages") or [])
        if source_path:
            prompt = ("Edit the provided SOURCE IMAGE. Preserve the original "
                      "scene, composition, characters, camera viewpoint and "
                      "lighting except for the following requested changes: " + prompt)
        if tool.provider == "local":
            from .local_generation import generate_image
            data = generate_image(prompt, tool.config or {}, source_path, references)
        else:
            if notify:
                notify(dict(kind='progress', message='Generating image…'))
            data = (_gemini_image(prompt, tool, source_path, references) if tool.provider == "gemini"
                    else _openai_image(prompt, tool, source_path, references))
        if cancel is not None and cancel.is_set():raise RuntimeError('Render cancelled')
        path = root / (uuid4().hex + ".png")
        if notify:
            notify(dict(kind='progress', message='Saving output…'))
        path.write_bytes(data)
        output[entry["id"]] = str(path)
    return output
