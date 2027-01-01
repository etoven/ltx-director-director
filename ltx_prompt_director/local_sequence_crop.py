"""Sequence framing metadata shared with the standalone render worker."""


def valid_crop(value):
    if isinstance(value, (tuple, list)) and len(value) == 6 and all(type(n) is int for n in value):
        x, y, r, b, w, h = value
        if 0 <= x < r <= w and 0 <= y < b <= h:
            return tuple(value)
    return None


def crop_for(options, ident):
    """Apply track framing within the strip crop, sampling the original only once."""
    local = valid_crop((options.get('strip_crops') or {}).get(str(ident)))
    track = valid_crop(options.get('track_crop'))
    if not local or not track:
        return local or track
    x, y, r, b, w, h = local
    l, t, right, bottom = box_for(track, r-x, b-y)
    return x+l, y+t, x+right, y+bottom, w, h


def box_for(crop, width, height):
    """Store original pixels. Apply the same relative center and zoom on other sources."""
    x, y, r, b, w, h = crop
    if (width, height) == (w, h):
        return x, y, r, b
    scale = min(width / w, height / h)
    cw = max(1, round((r-x)*scale))
    ch = max(1, round((b-y)*scale))
    left = min(width-cw, max(0, round((x+r)*width/(2*w)-cw/2)))
    top = min(height-ch, max(0, round((y+b)*height/(2*h)-ch/2)))
    return left, top, left+cw, top+ch


def inherit_crop(options, source, destination):
    crops = options.get('strip_crops', {})
    if source in crops:
        options['strip_crops'] = {**crops, destination: crops[source]}
