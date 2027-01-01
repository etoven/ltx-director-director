"""Display-only examples based on the bundled production prompt skills."""


def section_example(span, engine):
    field = span['name']
    scope = span['scope']
    if scope == 'subjects':
        return 'Example: <Subject 1> is the white dog in <Picture 2>, with thick fur and pointed ears.'
    if scope == 'segments':
        if engine == 'minimax_references':
            return 'Example: The camera pushes closer as <Subject 2> lunges toward the cookie.'
        return 'Example: A close shot follows a hand as it reaches for the glass and tips it off the table.'
    examples = {
        'reference_definitions': '<Audio 1> supplies the voice timbre for <Subject 3>.',
        'retention': '<Subject 1> is fully preserved from <Picture 1>, including its brick wall and orange sofa.',
        'sound': 'Fingertips tap the glass. It scrapes across the table and shatters on the floor.',
        'music': 'A low electronic pulse ends abruptly when the glass breaks.',
        'global_prompt': ('A three-shot café scene follows a dog lunging for a cookie, retaining the original location.'
                          if engine == 'minimax_references' else
                          'A cinematic close-up follows a glass as it falls and breaks on the floor.'),
    }
    return 'Example: ' + examples.get(field, 'Describe the ' + field.replace('_', ' ') + ' for this scene.')
