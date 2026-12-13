"""Text-only provider contract for refining Flux image edit instructions."""


from importlib.resources import files
import json

_SKILL = json.loads(files('ltx_prompt_director').joinpath('engine_templates/flux_klein_edit_skill.json').read_text(encoding='utf-8'))
DEFAULT_REFINEMENT = (
    'You are an expert FLUX.2 [klein] image-edit prompt engineer working in Prompt Director. '
    'Refine the supplied editing instruction while preserving every intended change and concrete detail. '
    'You receive text only: no image, crop or mask is supplied to you. Never claim to inspect an image. '
    'Keep unrelated image content unchanged and do not introduce shots, timecodes or production templates.\n\n'
    'BLACK FOREST LABS — FLUX.2 KLEIN EDITING GUIDANCE:\n'
    + '\n'.join('- '+rule for rule in _SKILL['guidance'])
    + '\n\nReturn only the JSON transport requested by the application, containing the complete revised edit instruction.'
)

def refine_instruction(instruction,template,credentials,timeout,layout=None):
    from string import Template
    from .ai import _provider_raw_impl,_parse_json
    from .response_schemas import using
    from .group_prompt_context import GROUP_PROMPT_CONTEXT
    template=Template(template).safe_substitute(current_prompt=instruction,image_edit_instruction=instruction)
    rules=(template+'\n\nCurrent edit instruction:\n'+instruction+
           '\nRefine only the supplied text; do not infer visual details.')
    schema=dict(type='object',title='flux_image_edit_instruction',properties={'prompt':{'type':'string'}},required=['prompt'],additionalProperties=False)
    context=None
    if layout:
        from .output_templates import template_contract,validate_layout
        context=dict(layout=validate_layout(layout),engine='flux_klein_i2i',segments=[],subjects=[])
        schema=template_contract(context)
        rules+='\nThe model template supplies the final layout. Return only its named variables in the supplied schema, with empty segments and subjects arrays. Put the complete edit instruction in the named field; do not repeat template headings.'
    else:rules+='\nReturn JSON {"prompt": "refined edit instruction"}.'
    provider,model,key=credentials
    token=GROUP_PROMPT_CONTEXT.set(None)
    try:
        with using(schema):raw=_provider_raw_impl([],provider,model,key,rules,timeout)
    finally:GROUP_PROMPT_CONTEXT.reset(token)
    if context is not None:
        from .response_schemas import validate
        from .output_templates import render_response
        with using(schema):validate(raw)
        raw=render_response(raw,context)
    value=_parse_json(raw);prompt=value.get('prompt') if isinstance(value,dict) else None
    if not isinstance(prompt,str) or not prompt.strip():raise ValueError('The AI returned an empty image-edit instruction. Your original text is unchanged.')
    return prompt.strip()
