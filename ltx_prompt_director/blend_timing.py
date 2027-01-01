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
    """A pair of overlapping frames occupies one slot on the playback clock."""
    return playback_overlap(transition)


def blend_frames(seconds, maximum=None, cut=False):
    if cut:return 0
    requested = max(0, round(float(seconds) * FPS))
    if maximum is None:
        return requested
    ceiling = max(0, math.floor(float(maximum) * FPS + 1e-4))
    return min(requested, ceiling)


def blend_seconds(seconds, maximum=None, cut=False):
    return blend_frames(seconds, maximum, cut) / FPS



def blend_frame_halves(seconds, side):
    """Return outgoing and incoming shares of one overlap."""
    half, extra = divmod(max(0, round(float(seconds) * FPS)), 2)
    if side == 'source':
        return half + extra, half
    return half, half + extra


def blend_sample_indices(output_frames, outgoing_frames, incoming_frames):
    """Map the blend's existing output slots to the two bounded sample ranges."""
    for index in range(output_frames):
        yield index * outgoing_frames // output_frames, index * incoming_frames // output_frames


def conditioning_edge_frames(seconds, boundary, side, *, variant='fl2va'):
    """Split one overlap once, before any encoder-specific grid padding."""
    outgoing, incoming = blend_frame_halves(seconds, side)
    budget = outgoing if boundary == 'outgoing' else incoming
    if variant == 'ref2va':
        return budget
    # A short blend still uses its real frames. Longer windows fit complete
    # H3 temporal blocks without extending past the available half-window.
    if budget < DEFAULT_FRAMES:
        return budget
    return 5 + 17 * ((budget - 5) // 17)


def group_transition(options, previous, previous_group, maximum, fallback=None):
    """Resolve one join identically in the editor and at job dispatch."""
    from .timeline_alignment import alignment_sources_current

    mode = options.get('blend', 'perceptual_crossfade')
    side = options.get('blendSide', 'source')
    length = blend_seconds(options.get('blendLength', DEFAULT_SECONDS))
    alignment = options.get('playbackAlignment') or fallback or {}
    source, destination = previous.get('clip') or {}, options.get('clip') or {}
    join = dict(blend=mode, side=side, overlap=blend_seconds(length, maximum, cut=mode == 'cut'))
    # Earlier projects stored twice the matched window. Only honor the match
    # while its media, trims and original control setting are still current.
    if (alignment and alignment.get('blendLength') == length
            and alignment.get('blendSide') == side
            and alignment.get('sourceDigest') == source.get('mediaDigest')
            and alignment.get('destinationDigest') == destination.get('mediaDigest')
            and alignment_sources_current(alignment, source, destination, previous_group)):
        frames = blend_frames(alignment['frames'] / FPS, maximum)
        join.update(playback_frames=frames, source_end_frame=alignment['source_end_frame'],
                    overlap=0. if mode == 'cut' else frames / FPS)
    return join
