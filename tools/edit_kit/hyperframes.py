"""Run the project's version-checked local HyperFrames install; never download a CLI.

Version and lock checks do not authenticate installed JavaScript bytes. Create
node_modules with npm ci from the trusted lockfile before using project code.

Usage: python tools/edit_kit/hyperframes.py <video>/project check
       python tools/edit_kit/hyperframes.py <video>/project render . -o ../renders/video.mp4
"""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

if __package__:
    from .safety import SafetyError, safe_path, safe_root
else:
    from safety import SafetyError, safe_path, safe_root


HYPERFRAMES_VERSION = '0.8.226'
GSAP_VERSION = '3.15.0'
UNDICI_VERSION = '7.30.1'
_PINS = {
    'hyperframes': (HYPERFRAMES_VERSION, 'sha512-eM/fMIjopbC9+//JIvfEmIeBdKI1YZ7Z7DwGTVu2gTUvANYANTJLNkjBEpQGcgVpo6fbDHZjvlLp6pE1grJBRw=='),
    'gsap': (GSAP_VERSION, 'sha512-dMW4CWBTUK1AEEDeZc1g4xpPGIrSf9fJF960qbTZmN/QwZIWY5wgliS6JWl9/25fpTGJrMRtSjGtOmPnfjZB+A=='),
}
_UNDICI_INTEGRITY = 'sha512-03KrMbjIFDWQR5RNPrSw3bd1r12JpyFQl9/yxjUbJtqkjmllqC5lFjZh6ujeuJCKr8EOQvRW872Oy/az+nLYxg=='
_ENTRY = 'bin/hyperframes.mjs'


class DependencyError(ValueError):
    """The local runtime is missing, unsafe, or differs from the reviewed pins."""


def _read_json(project, *parts):
    path = safe_path(project, *parts)
    if not path.is_file():
        raise DependencyError(f'Missing dependency file: {path}')
    try:
        data = json.loads(path.read_text(encoding='utf8'))
    except (OSError, ValueError) as error:
        raise DependencyError(f'Cannot read dependency file: {path}') from error
    if not isinstance(data, dict):
        raise DependencyError(f'Dependency file must contain a JSON object: {path}')
    return data


def _package(project, name):
    """Check declarations, registry lock identity, and installed package metadata."""
    project = safe_root(project)
    version, integrity = _PINS[name]
    try:
        manifest = _read_json(project, 'package.json')
        dependencies = manifest.get('dependencies')
        if not isinstance(dependencies, dict) or dependencies.get(name) != version:
            raise DependencyError(f'Project must declare {name}=={version}.')
        lock = _read_json(project, 'package-lock.json')
        packages = lock.get('packages')
        if not isinstance(packages, dict):
            raise DependencyError('Project needs an npm lockfile with package integrity entries.')
        locked_root = packages.get('')
        locked = packages.get(f'node_modules/{name}')
        if (not isinstance(locked_root, dict)
                or not isinstance(locked_root.get('dependencies'), dict)
                or locked_root['dependencies'].get(name) != version
                or not isinstance(locked, dict)
                or locked.get('version') != version
                or locked.get('integrity') != integrity
                or locked.get('resolved') != f'https://registry.npmjs.org/{name}/-/{name}-{version}.tgz'):
            raise DependencyError(f'Lockfile does not match the reviewed {name}=={version} package.')
        installed = _read_json(project, 'node_modules', name, 'package.json')
        if installed.get('name') != name or installed.get('version') != version:
            raise DependencyError(f'Installed {name} must be exactly {version}.')
        if name == 'hyperframes':
            overrides = manifest.get('overrides')
            override = overrides.get(f'hyperframes@{HYPERFRAMES_VERSION}') if isinstance(overrides, dict) else None
            patched = packages.get('node_modules/undici')
            if (not isinstance(override, dict) or override.get('undici') != UNDICI_VERSION
                    or not isinstance(patched, dict) or patched.get('version') != UNDICI_VERSION
                    or patched.get('integrity') != _UNDICI_INTEGRITY
                    or patched.get('resolved') != f'https://registry.npmjs.org/undici/-/undici-{UNDICI_VERSION}.tgz'):
                raise DependencyError(f'HyperFrames requires the security override undici=={UNDICI_VERSION}.')
            for location, dependency in packages.items():
                if location.endswith('/node_modules/undici') and (
                    not isinstance(dependency, dict) or dependency.get('version') != UNDICI_VERSION
                    or dependency.get('integrity') != _UNDICI_INTEGRITY
                ):
                    raise DependencyError('Lockfile contains an unpatched nested undici package.')
            nested_undici = safe_path(project, 'node_modules', 'hyperframes', 'node_modules', 'undici')
            if nested_undici.exists():
                raise DependencyError('Unexpected nested undici install; reinstall from the trusted lockfile.')
            installed_undici = _read_json(project, 'node_modules', 'undici', 'package.json')
            if installed_undici.get('name') != 'undici' or installed_undici.get('version') != UNDICI_VERSION:
                raise DependencyError(f'Installed undici must be exactly {UNDICI_VERSION}.')
        return project, installed
    except (DependencyError, SafetyError) as error:
        raise DependencyError(
            f'{error}\nUse the kit template package.json and package-lock.json, then run '
            f'`npm ci --ignore-scripts` inside {project}. No runtime is downloaded automatically.'
        ) from error


def gsap_script_path(project):
    """Return the reviewed local GSAP script for copying into generated assets."""
    project, _ = _package(project, 'gsap')
    script = safe_path(project, 'node_modules', 'gsap', 'dist', 'gsap.min.js')
    if not script.is_file():
        raise DependencyError(f'Missing local GSAP script: {script}; run npm ci --ignore-scripts.')
    return script


def command_for(project, *arguments):
    """Build argv for the pinned package entry point, never a PATH/global CLI."""
    project, installed = _package(project, 'hyperframes')
    binaries = installed.get('bin')
    if not isinstance(binaries, dict) or binaries.get('hyperframes') not in {_ENTRY, './' + _ENTRY}:
        raise DependencyError('Installed HyperFrames has an unexpected executable entry point.')
    entry = safe_path(project, 'node_modules', 'hyperframes', _ENTRY)
    if not entry.is_file():
        raise DependencyError(f'Missing HyperFrames entry point: {entry}; run npm ci --ignore-scripts.')
    node = shutil.which('node')
    if node is None:
        raise DependencyError('Node.js 22 or newer is required; install it before running HyperFrames.')
    if not all(isinstance(value, str) and '\x00' not in value for value in arguments):
        raise DependencyError('HyperFrames arguments must be strings without NUL characters.')
    return [node, str(entry), *arguments]


def run_hyperframes(project, arguments, **kwargs):
    """Run with the project as cwd and preserve ordinary subprocess options."""
    if isinstance(arguments, (str, bytes)):
        raise DependencyError('Pass HyperFrames arguments as a list, not a shell command.')
    if kwargs.pop('shell', False):
        raise DependencyError('Shell execution is not supported.')
    project = safe_root(project)
    requested_cwd = kwargs.pop('cwd', project)
    if safe_root(requested_cwd) != project:
        raise DependencyError('HyperFrames must run in its own project directory.')
    environment = os.environ.copy()
    supplied_environment = kwargs.pop('env', None)
    if supplied_environment is not None:
        environment.update(supplied_environment)
    environment.setdefault('HYPERFRAMES_NO_TELEMETRY', '1')
    kwargs.setdefault('check', True)
    return subprocess.run(command_for(project, *arguments), cwd=project, shell=False, env=environment, **kwargs)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', help='project directory containing package.json and node_modules')
    parser.add_argument('arguments', nargs=argparse.REMAINDER, help='HyperFrames subcommand and arguments')
    args = parser.parse_args(argv)
    if not args.arguments:
        parser.error('provide a HyperFrames subcommand, such as check or render')
    try:
        run_hyperframes(args.project, args.arguments)
    except (DependencyError, SafetyError, OSError, subprocess.CalledProcessError) as error:
        print(f'ERROR: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
