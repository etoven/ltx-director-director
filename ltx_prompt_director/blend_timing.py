"""One integer frame grid for MiniMax conditioning and sequence joins."""
import math

FPS = 24
DEFAULT_FRAMES = 22
DEFAULT_SECONDS = DEFAULT_FRAMES / FPS


def playback_overlap(transition):
    """The matched blend window can differ from the generation frame budget."""
    if transition.get('blend') == 'cut':return 0.
    if 'playback_frames' in transition:return max(0,int(transition['playback_frames']))/FPS
    return float(transition.get('overlap',0))


def blend_control_duration(transition):
    """Two-sided editor span: a source tail plus a destination leading window."""
    if transition.get('blend')=='cut':return 0.
    if 'playback_frames' in transition:return 2*playback_overlap(transition)
    return float(transition.get('overlap',0))


def blend_frames(seconds, maximum=None, cut=False):
    if cut:return 0
    requested = max(0, round(float(seconds) * FPS))
    if maximum is None:
        return requested
    ceiling = max(0, math.floor(float(maximum) * FPS + 1e-6))
    return min(requested, ceiling)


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
    return 5 + 17 * ((budget - 5) // 17)
