"""One integer frame grid for MiniMax conditioning and sequence joins."""
import math

FPS = 24
DEFAULT_FRAMES = 22
DEFAULT_SECONDS = DEFAULT_FRAMES / FPS


def blend_frames(seconds, maximum=None, cut=False):
    if cut:return 0
    requested = float(seconds) * FPS
    ceiling = math.floor(float(maximum) * FPS + 1e-6) if maximum is not None else 1440
    if ceiling < 5:return 0
    top = (ceiling - 5) // 17
    candidates = {max(0, min(top, math.floor((requested - 5) / 17))),
                  max(0, min(top, math.ceil((requested - 5) / 17)))}
    return min((17 * k + 5 for k in candidates), key=lambda n: (round(abs(n - requested), 8), n))


def blend_seconds(seconds, maximum=None, cut=False):
    return blend_frames(seconds, maximum, cut) / FPS



def blend_frame_halves(seconds, side):
    """Return outgoing and incoming shares of one overlap."""
    half, extra = divmod(max(0, round(float(seconds) * FPS)), 2)
    if side == 'source':
        return half + extra, half
    return half, half + extra


def matched_blend_span(frame_count, side):
    """Use the conditioned half of the join, keeping source offsets paired."""
    _, incoming = blend_frame_halves(frame_count / FPS, side)
    return (0, incoming) if side == 'source' else (incoming, frame_count)


def blend_sample_indices(output_frames, outgoing_frames, incoming_frames):
    """Map the blend's existing output slots to the two bounded sample ranges."""
    for index in range(output_frames):
        yield index * outgoing_frames // output_frames, index * incoming_frames // output_frames


def conditioning_edge_frames(seconds, boundary, side):
    """Share one blend's frame budget between its two Keyframes groups."""
    outgoing, incoming = blend_frame_halves(seconds, side)
    budget = outgoing if boundary == 'outgoing' else incoming
    # A short blend still uses its real frames. Longer windows fit complete
    # H3 temporal blocks without extending past the available half-window.
    if budget < DEFAULT_FRAMES:
        return budget
    return blend_frames(budget / FPS, budget / FPS)
