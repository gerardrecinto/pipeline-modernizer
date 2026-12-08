"""Bump an image tag in a kustomize overlay. The deploy stage commits this and Argo CD syncs it."""
import re


def bump(text, image, tag):
    """Set newTag for `image` in a kustomization's images list. Raises KeyError if the image is absent."""
    pattern = re.compile(r"(-\s*name:\s*" + re.escape(image) + r"\s*\n(?:\s+\w+:.*\n)*?\s+newTag:\s*)(\S+)")
    new, n = pattern.subn(lambda m: m.group(1) + tag, text)
    if n == 0:
        raise KeyError(f"image {image} with a newTag is not in this kustomization")
    return new
