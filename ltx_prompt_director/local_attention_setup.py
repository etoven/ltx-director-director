"""Managed SageAttention dependency for Director's private CUDA engine."""
import os
from pathlib import Path
import subprocess
import sys
from .local_protocol import progress

SAGE_VERSION='2.2.0'
SAGE_REVISION='eb615cf6cf4d221338033340ee2de1c37fbdba4a'
SAGE_SHA256='c4966635a950e1e1350840f801959e09c8c9db28984464cb34f240bef8688bd1'
SAGE_SOURCE=f'sageattention @ https://github.com/thu-ml/SageAttention/archive/{SAGE_REVISION}.zip#sha256={SAGE_SHA256}'


def sage_required(profile):
    return profile.get('device','cuda')=='cuda' and bool(profile.get('video_sage_attention',True))


def sage_import_command():
    return ('from importlib.metadata import version; from sageattention import sageattn; '
            f'assert version("sageattention")=={SAGE_VERSION!r}, "SageAttention version mismatch"; '
            'assert callable(sageattn); print("SageAttention dependency import passed")')


def install_sage_attention(python,root,profile):
    if not sage_required(profile):return
    # Import/build in a GPU-hidden child: dependency repair must not allocate a
    # second CUDA context while another Director worker is rendering.
    env=dict(os.environ,CUDA_VISIBLE_DEVICES='',MAX_JOBS='1',EXT_PARALLEL='1')
    ready=subprocess.run([python,'-c',sage_import_command()],env=env,capture_output=True,text=True)
    if ready.returncode==0:
        progress('SageAttention '+SAGE_VERSION+' is installed and importable.');return
    try:
        result=subprocess.run(['nvidia-smi','--query-gpu=compute_cap','--format=csv,noheader'],
                              capture_output=True,text=True,check=True,timeout=8)
        archs=sorted({line.strip() for line in result.stdout.splitlines() if line.strip()})
        if not archs or any(float(arch)<8 for arch in archs):
            raise ValueError('SageAttention requires a supported Ampere or newer GPU; disable it for this engine.')
    except (OSError,subprocess.SubprocessError) as error:
        raise RuntimeError('Cannot identify the CUDA architecture for SageAttention installation.') from error
    env['TORCH_CUDA_ARCH_LIST']=';'.join(archs)
    env['NVCC_APPEND_FLAGS']=env.get('NVCC_APPEND_FLAGS','')+' --threads=1'
    command=[python,'-m','pip','--isolated','--cache-dir',str(Path(root)/'.cache/pip'),'install','--no-deps']
    progress('Installing SageAttention build dependencies…')
    subprocess.run([*command,'wheel','ninja','packaging'],env=env,check=True,stdout=sys.stderr)
    progress('Installing pinned SageAttention '+SAGE_VERSION+' for CUDA '+','.join(archs)+' (one build job)…')
    subprocess.run([*command,'--no-build-isolation','--force-reinstall','--no-cache-dir',SAGE_SOURCE],env=env,check=True,stdout=sys.stderr)
    subprocess.run([python,'-c',sage_import_command()],env=env,check=True,stdout=sys.stderr)
    progress('SageAttention '+SAGE_VERSION+' installed and import-verified.')
