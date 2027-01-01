"""Read-only guidance shared by the three native prompt panels."""

from html import escape


def guide_html(scope):
    overview, example = {
        'global': ('Describe the sequence-wide direction, including changes you want applied across shots.',
                   'Keep the same lighting and location throughout. Let the tension build through slower camera motion.'),
        'segment': ('Describe the selected shot. State the visible action, framing, camera motion and audible details.',
                    'The camera pushes in slowly as a hand reaches for the glass. The fingertips tap the rim.'),
        'unified': ('Write the production summary, define referenced subjects, and describe the shots, soundscape and music.',
                    'A close shot follows the hand as it tips the glass. The glass scrapes across the table and shatters.'),
    }[scope]
    return (
        f'<h2>{scope.title()} Prompt Writing Guide</h2>'
        f'<p>{escape(overview)}</p><p><b>Example</b><br/>{escape(example)}</p>'
        '<h3>MiniMax reference labels</h3>'
        '<p>Use <b>&lt;Subject N&gt;</b> for a defined subject, <b>&lt;Picture N&gt;</b> for a reference image, '
        'and <b>&lt;Video N&gt;</b> for a reference video. Use the numbers assigned in the current project.</p>'
        '<p>Reserve <b>(Sn)</b> for a vocal source. Use an explicit assignment such as '
        '<b>&lt;Subject 3&gt; (S1)</b> to associate the voice with a subject. The numbers may differ.</p>'
        '<p>In Unified or Segment, hover over a label to see its source definition and linked reference thumbnails. '
        'Hovering a vocal ID follows its explicit assignment.</p>'
        '<p>Examples in blank Unified fields disappear when you type. They stay out of your draft and model requests.</p>'
    )
