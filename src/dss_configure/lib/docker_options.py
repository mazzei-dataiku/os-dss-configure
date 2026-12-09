"""Typed GPU controls plus validated DSS argument tokens, never shell text."""
from pathlib import Path
import re

from dss_configure.lib.config import ConfigureError

GPU_FIELDS = {'with_cuda', 'cuda_version', 'with_xgboost_gpu_support'}
# Arity of supported additional DSS options. All customize source=build.
VALUE_OPTIONS = {'--build-from-image': 1, '--system-packages': 1,
                 '--http-proxy': 1, '--https-proxy': 1, '--no-proxy': 1,
                 '--dockerfile-prepend': 1, '--dockerfile-append': 1,
                 '--cran-mirror': 1, '--docker-build-opt': 1, '--copy-to-buildenv': 2}
FILE_OPTIONS = {'--dockerfile-prepend', '--dockerfile-append', '--copy-to-buildenv'}


def parse_additional(items):
    if not isinstance(items, list) or any(not isinstance(item, str) or not item or '\x00' in item or '\n' in item or '\r' in item for item in items):
        raise ConfigureError('additional_args must be a JSON array of nonempty argument tokens, without line breaks or NUL characters.')
    groups = []
    seen = set()
    python_seen = set()
    index = 0
    while index < len(items):
        token = items[index]
        flag, equals, attached = token.partition('=')
        python = re.fullmatch(r'--(?:with|without)-py(3[0-9]{1,2})', flag)
        if python:
            if equals or python[1] in python_seen:
                raise ConfigureError('Python flags must be standalone and cannot duplicate/conflict for the same version.')
            python_seen.add(python[1])
            groups.append((flag, []))
            index += 1
            continue
        if flag not in VALUE_OPTIONS:
            raise ConfigureError('Unsupported additional_args option. Core type/mode/source/builder/tag and R/GPU options are managed by JSON fields; cleanup, push, and arbitrary commands are not accepted.')
        arity = VALUE_OPTIONS[flag]
        if flag in seen and flag not in ('--docker-build-opt', '--copy-to-buildenv'):
            raise ConfigureError('An additional build option was supplied more than once.')
        seen.add(flag)
        if equals:
            if arity != 1 or not attached:
                raise ConfigureError('Use separate SOURCE and DEST tokens for --copy-to-buildenv.')
            values = [attached]
            consumed = 1
        else:
            values = items[index + 1:index + 1 + arity]
            if len(values) != arity or any(value.startswith('--') for value in values):
                raise ConfigureError('An additional build option is missing a value. For Docker options beginning with --, use --docker-build-opt=--no-cache syntax.')
            consumed = 1 + arity
        if flag == '--docker-build-opt':
            option = values[0]
            if not (option in ('--pull', '--no-cache') or re.fullmatch(r'--progress=(?:auto|plain|tty)', option)
                    or re.fullmatch(r'--network=(?:default|host|none)', option)
                    or re.fullmatch(r'--(?:build-arg|label)=[A-Za-z_][A-Za-z0-9_.-]*=.*', option)):
                raise ConfigureError('Docker build options are limited to pull/no-cache, progress, network, and explicit build-arg/label assignments. Tag/output/push/file/secret overrides are not supported.')
        if flag in FILE_OPTIONS:
            source = Path(values[0])
            if not source.is_absolute():
                raise ConfigureError('Dockerfile fragment/copy source paths must be absolute to avoid ambiguity with the DSS working directory.')
            if flag == '--copy-to-buildenv' and (Path(values[1]).is_absolute() or '..' in Path(values[1]).parts):
                raise ConfigureError('Copy-to-buildenv destination must remain relative to the build context.')
        groups.append((flag, values))
        index += consumed
    return groups


def build_options(body, source=None):
    for field in ('with_cuda', 'with_xgboost_gpu_support'):
        if field in body and type(body[field]) is not bool:
            raise ConfigureError(field + ' must be a boolean when supplied.')
    cuda = body.get('with_cuda')
    cuda_version = body.get('cuda_version')
    if 'cuda_version' in body and (not isinstance(cuda_version, str) or not re.fullmatch(r'[0-9]+\.[0-9]+', cuda_version)):
        raise ConfigureError('cuda_version must be a version string such as 11.8.')
    if cuda_version is not None and cuda is not True:
        raise ConfigureError('cuda_version requires with_cuda: true.')
    if body.get('with_xgboost_gpu_support') is True and cuda is not True:
        raise ConfigureError('XGBoost GPU support requires with_cuda: true.')
    groups = parse_additional(body.get('additional_args', []))
    if source == 'cdn' and (groups or GPU_FIELDS & set(body)):
        raise ConfigureError('GPU/Python/additional customization requires source build. CDN mode consumes the published base as provided.')
    args = []
    flags = set()
    if cuda is not None:
        flag = '--with-cuda' if cuda else '--without-cuda'
        args.append(flag)
        flags.add(flag)
    if cuda_version is not None:
        args += ['--cuda-version', cuda_version]
        flags.add('--cuda-version')
    if body.get('with_xgboost_gpu_support') is False:
        args.append('--without-xgboost-gpu-support')
        flags.add('--without-xgboost-gpu-support')
    # True uses DSS's documented CUDA-enabled XGBoost default; there is no
    # positive --with-xgboost-gpu-support CLI flag.
    for flag, values in groups:
        flags.add(flag)
    args += body.get('additional_args', [])
    return args, flags, groups


def validate_capabilities(help_text, required, body):
    advertised = set(re.findall(r'--[A-Za-z0-9][A-Za-z0-9-]*', help_text))
    missing = sorted(set(required) - advertised)
    if missing:
        raise ConfigureError('Installed DSS build-base-image help does not advertise all requested flags (missing: ' + ', '.join(missing) + '); no archive loaded or image built.')
    if 'cuda_version' in body:
        choices = re.search(r'--cuda-version\s+\{([^}]+)\}', help_text)
        if choices and body['cuda_version'] not in {choice.strip() for choice in choices[1].split(',')}:
            raise ConfigureError('Requested CUDA version is not advertised by this DSS release.')


def validate_input_files(groups):
    for flag, values in groups:
        if flag in FILE_OPTIONS:
            path = Path(values[0])
            if not path.exists() or (flag != '--copy-to-buildenv' and not path.is_file()):
                raise ConfigureError('An additional build input file/directory does not exist or has the wrong type. Check Dockerfile fragments/copy sources before retrying.')


def redact_build_command(args):
    """Additional option values may include proxy/repository/build credentials."""
    result = []
    index = 0
    while index < len(args):
        token = args[index]
        flag, equals, _ = token.partition('=')
        if flag in VALUE_OPTIONS:
            if equals:
                result.append(flag + '=[REDACTED]')
                index += 1
            else:
                result += [flag] + ['[REDACTED]'] * VALUE_OPTIONS[flag]
                index += 1 + VALUE_OPTIONS[flag]
        else:
            result.append(token)
            index += 1
    return result
