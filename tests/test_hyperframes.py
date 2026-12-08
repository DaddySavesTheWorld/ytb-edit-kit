"""Local runtime selection tests; no npm install or third-party CLI is executed."""

from contextlib import redirect_stderr
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tools.edit_kit import hyperframes
from tools.edit_kit.safety import SafetyError


TEMPLATE = Path(__file__).absolute().parent.parent / 'tools' / 'edit_kit' / 'project_template'


class HyperFramesTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.project = Path(self.temporary.name) / 'project'
        self.project.mkdir()
        for filename in ('package.json', 'package-lock.json'):
            shutil.copyfile(TEMPLATE / filename, self.project / filename)

    def install_fixture(self, name, version=None):
        package = self.project / 'node_modules' / name
        package.mkdir(parents=True)
        data = {'name': name, 'version': version or hyperframes._PINS[name][0]}
        if name == 'hyperframes':
            data['bin'] = {'hyperframes': './bin/hyperframes.mjs'}
            script = package / 'bin' / 'hyperframes.mjs'
            undici = self.project / 'node_modules' / 'undici'
            undici.mkdir()
            (undici / 'package.json').write_text(json.dumps({
                'name': 'undici', 'version': hyperframes.UNDICI_VERSION,
            }), encoding='utf8')
        else:
            script = package / 'dist' / 'gsap.min.js'
        (package / 'package.json').write_text(json.dumps(data), encoding='utf8')
        script.parent.mkdir()
        script.write_text('// inert test fixture\n', encoding='utf8')
        return script

    def rewrite_json(self, path, change):
        data = json.loads(path.read_text(encoding='utf8'))
        change(data)
        path.write_text(json.dumps(data), encoding='utf8')

    def test_missing_install_fails_without_a_process_or_download(self):
        with patch('subprocess.run') as run, self.assertRaisesRegex(hyperframes.DependencyError, 'npm ci --ignore-scripts'):
            hyperframes.run_hyperframes(self.project, ['check'])
        run.assert_not_called()

    def test_wrong_installed_version_is_rejected(self):
        self.install_fixture('hyperframes', '0.8.225')
        with patch('subprocess.run') as run, self.assertRaises(hyperframes.DependencyError):
            hyperframes.run_hyperframes(self.project, ['check'])
        run.assert_not_called()

    def test_project_dependency_must_be_exactly_pinned(self):
        self.install_fixture('hyperframes')
        manifest = self.project / 'package.json'
        self.rewrite_json(manifest, lambda data: data['dependencies'].update(hyperframes='^0.8.226'))
        with patch('subprocess.run') as run, self.assertRaises(hyperframes.DependencyError):
            hyperframes.run_hyperframes(self.project, ['check'])
        run.assert_not_called()

    def test_vulnerable_installed_undici_is_rejected(self):
        self.install_fixture('hyperframes')
        manifest = self.project / 'node_modules' / 'undici' / 'package.json'
        self.rewrite_json(manifest, lambda data: data.update(version='7.25.0'))
        with patch('subprocess.run') as run, self.assertRaises(hyperframes.DependencyError):
            hyperframes.run_hyperframes(self.project, ['check'])
        run.assert_not_called()

    def test_security_override_cannot_be_removed(self):
        self.install_fixture('hyperframes')
        manifest = self.project / 'package.json'
        self.rewrite_json(manifest, lambda data: data.pop('overrides'))
        with patch('subprocess.run') as run, self.assertRaises(hyperframes.DependencyError):
            hyperframes.run_hyperframes(self.project, ['check'])
        run.assert_not_called()

    def test_nested_undici_cannot_shadow_the_patched_install(self):
        self.install_fixture('hyperframes')
        nested = self.project / 'node_modules' / 'hyperframes' / 'node_modules' / 'undici'
        nested.mkdir(parents=True)
        (nested / 'package.json').write_text(json.dumps({'name': 'undici', 'version': '7.25.0'}), encoding='utf8')
        with patch('subprocess.run') as run, self.assertRaises(hyperframes.DependencyError):
            hyperframes.run_hyperframes(self.project, ['check'])
        run.assert_not_called()

    def test_lock_cannot_reintroduce_vulnerable_nested_undici(self):
        self.install_fixture('hyperframes')
        lock = self.project / 'package-lock.json'
        self.rewrite_json(lock, lambda data: data['packages'].update({
            'node_modules/hyperframes/node_modules/undici': {'version': '7.25.0'},
        }))
        with patch('subprocess.run') as run, self.assertRaises(hyperframes.DependencyError):
            hyperframes.run_hyperframes(self.project, ['check'])
        run.assert_not_called()

    def test_missing_lockfile_is_rejected(self):
        self.install_fixture('hyperframes')
        (self.project / 'package-lock.json').unlink()
        with self.assertRaises(hyperframes.DependencyError):
            hyperframes.command_for(self.project, 'check')

    def test_altered_lock_integrity_and_source_are_rejected(self):
        self.install_fixture('hyperframes')
        lock = self.project / 'package-lock.json'
        original = lock.read_text(encoding='utf8')
        for field, value in (('version', '0.8.225'), ('integrity', 'sha512-fake'),
                             ('resolved', 'https://attacker.test/hyperframes.tgz')):
            with self.subTest(field=field):
                lock.write_text(original, encoding='utf8')
                self.rewrite_json(lock, lambda data: data['packages']['node_modules/hyperframes'].update({field: value}))
                with patch('subprocess.run') as run, self.assertRaises(hyperframes.DependencyError):
                    hyperframes.run_hyperframes(self.project, ['check'])
                run.assert_not_called()

    def test_package_bin_cannot_redirect_execution(self):
        self.install_fixture('hyperframes')
        manifest = self.project / 'node_modules' / 'hyperframes' / 'package.json'
        self.rewrite_json(manifest, lambda data: data.update(bin={'hyperframes': '../../untrusted.mjs'}))
        with patch('subprocess.run') as run, self.assertRaises(hyperframes.DependencyError):
            hyperframes.run_hyperframes(self.project, ['check'])
        run.assert_not_called()

    def test_node_modules_symlink_is_rejected(self):
        other = Path(self.temporary.name) / 'external-modules'
        other.mkdir()
        (self.project / 'node_modules').symlink_to(other, target_is_directory=True)
        with patch('subprocess.run') as run, self.assertRaises((hyperframes.DependencyError, SafetyError)):
            hyperframes.run_hyperframes(self.project, ['check'])
        run.assert_not_called()

    def test_package_and_entry_symlinks_are_rejected(self):
        entry = self.install_fixture('hyperframes')
        outside = Path(self.temporary.name) / 'untrusted.mjs'
        outside.write_text('// not executed', encoding='utf8')
        entry.unlink()
        entry.symlink_to(outside)
        with patch('subprocess.run') as run, self.assertRaises((hyperframes.DependencyError, SafetyError)):
            hyperframes.run_hyperframes(self.project, ['check'])
        run.assert_not_called()

    def test_command_uses_only_local_entry_and_keeps_args_separate(self):
        entry = self.install_fixture('hyperframes')
        with patch('shutil.which', return_value='/trusted/node'):
            command = hyperframes.command_for(self.project, 'render', '.', '-o', 'a; not-a-command.mp4')
        self.assertEqual(command, ['/trusted/node', str(entry), 'render', '.', '-o', 'a; not-a-command.mp4'])
        self.assertNotIn('npx', command)

    def test_runtime_cwd_and_shell_cannot_be_overridden(self):
        self.install_fixture('hyperframes')
        for options in ({'shell': True}, {'cwd': self.project.parent}):
            with self.subTest(options=options), patch('subprocess.run') as run, self.assertRaises(hyperframes.DependencyError):
                hyperframes.run_hyperframes(self.project, ['check'], **options)
            run.assert_not_called()
        with patch('shutil.which', return_value='/trusted/node'), patch('subprocess.run') as run:
            hyperframes.run_hyperframes(self.project, ['check'], capture_output=True, text=True)
        self.assertEqual(run.call_args.kwargs['cwd'], self.project)
        self.assertIs(run.call_args.kwargs['shell'], False)
        self.assertIs(run.call_args.kwargs['check'], True)

    def test_shell_command_string_is_not_accepted_as_arguments(self):
        with patch('subprocess.run') as run, self.assertRaises(hyperframes.DependencyError):
            hyperframes.run_hyperframes(self.project, 'check; something-else')
        run.assert_not_called()

    def test_telemetry_defaults_off_and_keeps_the_callers_environment(self):
        self.install_fixture('hyperframes')
        with patch.dict(os.environ, {'PRESERVE_ME': 'yes'}, clear=True), patch('shutil.which', return_value='/trusted/node'), patch('subprocess.run') as run:
            hyperframes.run_hyperframes(self.project, ['check'])
            self.assertEqual(run.call_args.kwargs['env']['PRESERVE_ME'], 'yes')
            self.assertEqual(run.call_args.kwargs['env']['HYPERFRAMES_NO_TELEMETRY'], '1')
            hyperframes.run_hyperframes(self.project, ['check'], env={'HYPERFRAMES_NO_TELEMETRY': '0'})
            self.assertEqual(run.call_args.kwargs['env']['HYPERFRAMES_NO_TELEMETRY'], '0')
            self.assertEqual(run.call_args.kwargs['env']['PRESERVE_ME'], 'yes')

    def test_missing_node_reports_requirement(self):
        self.install_fixture('hyperframes')
        with patch('shutil.which', return_value=None), self.assertRaisesRegex(hyperframes.DependencyError, 'Node.js 22'):
            hyperframes.command_for(self.project, 'check')

    def test_gsap_requires_matching_local_install_and_regular_script(self):
        script = self.install_fixture('gsap')
        self.assertEqual(hyperframes.gsap_script_path(self.project), script)
        script.unlink()
        script.symlink_to(Path(self.temporary.name) / 'missing.js')
        with self.assertRaises((hyperframes.DependencyError, SafetyError)):
            hyperframes.gsap_script_path(self.project)

    def test_gsap_wrong_version_is_rejected(self):
        self.install_fixture('gsap', '3.14.0')
        with self.assertRaises(hyperframes.DependencyError):
            hyperframes.gsap_script_path(self.project)

    def test_cli_fails_cleanly_when_project_has_no_dependencies(self):
        errors = io.StringIO()
        with redirect_stderr(errors), patch('subprocess.run') as run:
            self.assertEqual(hyperframes.main([str(self.project), 'check']), 1)
        self.assertIn('npm ci --ignore-scripts', errors.getvalue())
        run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
