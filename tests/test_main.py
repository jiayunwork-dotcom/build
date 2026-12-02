# SPDX-License-Identifier: MIT

from __future__ import annotations

import concurrent.futures
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import venv

import pytest

import build
import build.__main__
import build.util


pytestmark = pytest.mark.contextvars


build_open_owner = 'builtins'

cwd = os.getcwd()
out = os.path.join(cwd, 'dist')

ANSI_STRIP = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')


@pytest.mark.parametrize(
    ('cli_args', 'build_args', 'build_kwargs', 'hook'),
    [
        (
            [],
            (cwd, out),
            {
                'distributions': ['wheel'],
                'config_settings': {},
                'isolation': True,
                'skip_dependency_check': False,
                'installer': None,
                'python_executable': None,
            },
            'build_package_via_sdist',
        ),
        (
            ['-n'],
            (cwd, out),
            {
                'distributions': ['wheel'],
                'config_settings': {},
                'isolation': False,
                'skip_dependency_check': False,
                'installer': None,
                'python_executable': None,
            },
            'build_package_via_sdist',
        ),
        (
            ['-s'],
            (cwd, out),
            {
                'distributions': ['sdist'],
                'config_settings': {},
                'isolation': True,
                'skip_dependency_check': False,
                'installer': None,
                'python_executable': None,
            },
            'build_package',
        ),
        (
            ['-w'],
            (cwd, out),
            {
                'distributions': ['wheel'],
                'config_settings': {},
                'isolation': True,
                'skip_dependency_check': False,
                'installer': None,
                'python_executable': None,
            },
            'build_package',
        ),
        (
            ['-s', '-w'],
            (cwd, out),
            {
                'distributions': ['sdist', 'wheel'],
                'config_settings': {},
                'isolation': True,
                'skip_dependency_check': False,
                'installer': None,
                'python_executable': None,
            },
            'build_package',
        ),
        (
            ['source'],
            ('source', os.path.join('source', 'dist')),
            {
                'distributions': ['wheel'],
                'config_settings': {},
                'isolation': True,
                'skip_dependency_check': False,
                'installer': None,
                'python_executable': None,
            },
            'build_package_via_sdist',
        ),
        (
            ['-o', 'out'],
            (cwd, 'out'),
            {
                'distributions': ['wheel'],
                'config_settings': {},
                'isolation': True,
                'skip_dependency_check': False,
                'installer': None,
                'python_executable': None,
            },
            'build_package_via_sdist',
        ),
        (
            ['source', '-o', 'out'],
            ('source', 'out'),
            {
                'distributions': ['wheel'],
                'config_settings': {},
                'isolation': True,
                'skip_dependency_check': False,
                'installer': None,
                'python_executable': None,
            },
            'build_package_via_sdist',
        ),
        (
            ['-x'],
            (cwd, out),
            {
                'distributions': ['wheel'],
                'config_settings': {},
                'isolation': True,
                'skip_dependency_check': True,
                'installer': None,
                'python_executable': None,
            },
            'build_package_via_sdist',
        ),
        (
            ['--installer', 'uv'],
            (cwd, out),
            {
                'distributions': ['wheel'],
                'config_settings': {},
                'isolation': True,
                'skip_dependency_check': False,
                'installer': 'uv',
                'python_executable': None,
            },
            'build_package_via_sdist',
        ),
        (
            ['-C--flag1', '-C--flag2'],
            (cwd, out),
            {
                'distributions': ['wheel'],
                'config_settings': {'--flag1': '', '--flag2': ''},
                'isolation': True,
                'skip_dependency_check': False,
                'installer': None,
                'python_executable': None,
            },
            'build_package_via_sdist',
        ),
        (
            ['-C--flag=value'],
            (cwd, out),
            {
                'distributions': ['wheel'],
                'config_settings': {'--flag': 'value'},
                'isolation': True,
                'skip_dependency_check': False,
                'installer': None,
                'python_executable': None,
            },
            'build_package_via_sdist',
        ),
        (
            ['-C--flag1=value', '-C--flag2=other_value', '-C--flag2=extra_value'],
            (cwd, out),
            {
                'distributions': ['wheel'],
                'config_settings': {'--flag1': 'value', '--flag2': ['other_value', 'extra_value']},
                'isolation': True,
                'skip_dependency_check': False,
                'installer': None,
                'python_executable': None,
            },
            'build_package_via_sdist',
        ),
        (
            ['--config-json={"one": 1, "two": [2, 3], "three": {"in": "out"}}'],
            (cwd, out),
            {
                'distributions': ['wheel'],
                'config_settings': {'one': 1, 'two': [2, 3], 'three': {'in': 'out'}},
                'isolation': True,
                'skip_dependency_check': False,
                'installer': None,
                'python_executable': None,
            },
            'build_package_via_sdist',
        ),
        (
            ['--config-json', '{"outer": {"inner": {"deeper": 2}}}'],
            (cwd, out),
            {
                'distributions': ['wheel'],
                'config_settings': {'outer': {'inner': {'deeper': 2}}},
                'isolation': True,
                'skip_dependency_check': False,
                'installer': None,
                'python_executable': None,
            },
            'build_package_via_sdist',
        ),
        (
            ['--config-json', '{}'],
            (cwd, out),
            {
                'distributions': ['wheel'],
                'config_settings': {},
                'isolation': True,
                'skip_dependency_check': False,
                'installer': None,
                'python_executable': None,
            },
            'build_package_via_sdist',
        ),
    ],
)
def test_parse_args(mocker, cli_args, build_args, build_kwargs, hook):
    build_package = mocker.patch('build.__main__.build_package', return_value=['something'])
    build_package_via_sdist = mocker.patch('build.__main__.build_package_via_sdist', return_value=['something'])

    build.__main__.main(cli_args)

    if hook == 'build_package':
        build_package.assert_called_with(*build_args, **build_kwargs)
    elif hook == 'build_package_via_sdist':
        build_package_via_sdist.assert_called_with(*build_args, **build_kwargs)
    else:  # pragma: no cover
        msg = f'Unknown hook {hook}'
        raise ValueError(msg)


def test_prog():
    out = io.StringIO()

    with pytest.raises(SystemExit), contextlib.redirect_stdout(out):
        build.__main__.main(['--help'], prog='something')

    assert out.getvalue().startswith('usage: something [-h]')


def test_version(capsys):
    with pytest.raises(SystemExit):
        build.__main__.main(['--version'])
    out, _ = capsys.readouterr()
    assert out.startswith(f'build {build.__version__}')


@pytest.mark.isolated
def test_build_isolated(mocker, package_test_flit):
    build_cmd = mocker.patch('build.ProjectBuilder.build', return_value='something')
    required_cmd = mocker.patch(
        'build.ProjectBuilder.get_requires_for_build',
        side_effect=[
            ['dep1', 'dep2'],
        ],
    )
    mocker.patch('build.__main__._error')
    install = mocker.patch('build.env.DefaultIsolatedEnv.install')

    build.__main__.build_package(package_test_flit, '.', ['sdist'])

    install.assert_any_call({'flit_core >=2,<4'})

    required_cmd.assert_called_with('sdist', None)
    install.assert_any_call(['dep1', 'dep2'])

    build_cmd.assert_called_with('sdist', '.', None)


def test_build_no_isolation_check_deps_empty(mocker, package_test_flit):
    # check_dependencies = []
    build_cmd = mocker.patch('build.ProjectBuilder.build', return_value='something')
    mocker.patch('build.ProjectBuilder.check_dependencies', return_value=[])

    build.__main__.build_package(package_test_flit, '.', ['sdist'], isolation=False)

    build_cmd.assert_called_with('sdist', '.', None)


@pytest.mark.parametrize(
    ['missing_deps', 'output'],
    [
        ([('foo',)], '\n\tfoo'),
        ([('foo',), ('bar', 'baz', 'qux')], '\n\tfoo\n\tbar\n\tbaz -> qux'),
    ],
)
def test_build_no_isolation_with_check_deps(mocker, package_test_flit, missing_deps, output):
    error = mocker.patch('build.__main__._error')
    build_cmd = mocker.patch('build.ProjectBuilder.build', return_value='something')
    mocker.patch('build.ProjectBuilder.check_dependencies', return_value=missing_deps)

    build.__main__.build_package(package_test_flit, '.', ['sdist'], isolation=False)

    build_cmd.assert_called_with('sdist', '.', None)
    error.assert_called_with('Missing dependencies:' + output)


@pytest.mark.parametrize(
    ['cli_args', 'err_msg'],
    [
        (['-Cone=1', '--config-json={"two": 2}'], 'not allowed with argument'),
        (['--config-json={"two": 2'], 'Invalid JSON in --config-json'),
        (['--config-json=[1]'], '--config-json must contain a JSON object'),
    ],
)
def test_config_json_errors(cli_args, err_msg, capsys):
    with pytest.raises(SystemExit):
        build.__main__.main(cli_args)

    outerr = capsys.readouterr()
    assert err_msg in outerr.out or err_msg in outerr.err


@pytest.mark.isolated
def test_build_raises_build_exception(mocker, package_test_flit):
    mocker.patch('build.ProjectBuilder.get_requires_for_build', side_effect=build.BuildException)
    mocker.patch('build.env.DefaultIsolatedEnv.install')

    with pytest.raises(build.BuildException):
        build.__main__.build_package(package_test_flit, '.', ['sdist'])


@pytest.mark.isolated
def test_build_raises_build_backend_exception(mocker, package_test_flit):
    mocker.patch('build.ProjectBuilder.get_requires_for_build', side_effect=build.BuildBackendException(Exception('a')))
    mocker.patch('build.env.DefaultIsolatedEnv.install')

    msg = f"Backend operation failed: Exception('a'{',' if sys.version_info < (3, 7) else ''})"
    with pytest.raises(build.BuildBackendException, match=re.escape(msg)):
        build.__main__.build_package(package_test_flit, '.', ['sdist'])


@pytest.mark.network
@pytest.mark.pypy3323bug
def test_build_package(tmp_dir, package_test_setuptools):
    build.__main__.build_package(package_test_setuptools, tmp_dir, ['sdist', 'wheel'])

    assert sorted(os.listdir(tmp_dir)) == [
        'test_setuptools-1.0.0-py3-none-any.whl',
        'test_setuptools-1.0.0.tar.gz',
    ]


@pytest.mark.network
@pytest.mark.pypy3323bug
def test_build_package_via_sdist(tmp_dir, package_test_setuptools):
    build.__main__.build_package_via_sdist(package_test_setuptools, tmp_dir, ['wheel'])

    assert sorted(os.listdir(tmp_dir)) == [
        'test_setuptools-1.0.0-py3-none-any.whl',
        'test_setuptools-1.0.0.tar.gz',
    ]


@pytest.mark.pypy3323bug
def test_build_package_via_sdist_cant_build(tmp_dir, package_test_cant_build_via_sdist):
    with pytest.raises(build.BuildBackendException):
        build.__main__.build_package_via_sdist(package_test_cant_build_via_sdist, tmp_dir, ['wheel'])


def test_build_package_via_sdist_invalid_distribution(tmp_dir, package_test_setuptools):
    with pytest.raises(ValueError, match='Only binary distributions are allowed but sdist was specified'):
        build.__main__.build_package_via_sdist(package_test_setuptools, tmp_dir, ['sdist'])


@pytest.mark.pypy3323bug
@pytest.mark.parametrize(
    ('args', 'output'),
    [
        pytest.param(
            [],
            [
                '* Creating isolated environment: venv+pip...',
                '* Installing packages in isolated environment:',
                '  - setuptools >= 42.0.0',
                '* Getting build dependencies for sdist...',
                '* Building sdist...',
                '* Building wheel from sdist',
                '* Creating isolated environment: venv+pip...',
                '* Installing packages in isolated environment:',
                '  - setuptools >= 42.0.0',
                '* Getting build dependencies for wheel...',
                '* Building wheel...',
                'Successfully built test_setuptools-1.0.0.tar.gz and test_setuptools-1.0.0-py3-none-any.whl',
            ],
            id='via-sdist-isolation',
            marks=[pytest.mark.network, pytest.mark.isolated],
        ),
        pytest.param(
            ['--no-isolation'],
            [
                '* Getting build dependencies for sdist...',
                '* Building sdist...',
                '* Building wheel from sdist',
                '* Getting build dependencies for wheel...',
                '* Building wheel...',
                'Successfully built test_setuptools-1.0.0.tar.gz and test_setuptools-1.0.0-py3-none-any.whl',
            ],
            id='via-sdist-no-isolation',
        ),
        pytest.param(
            ['--wheel'],
            [
                '* Creating isolated environment: venv+pip...',
                '* Installing packages in isolated environment:',
                '  - setuptools >= 42.0.0',
                '* Getting build dependencies for wheel...',
                '* Building wheel...',
                'Successfully built test_setuptools-1.0.0-py3-none-any.whl',
            ],
            id='wheel-direct-isolation',
            marks=[pytest.mark.network, pytest.mark.isolated],
        ),
        pytest.param(
            ['--wheel', '--no-isolation'],
            [
                '* Getting build dependencies for wheel...',
                '* Building wheel...',
                'Successfully built test_setuptools-1.0.0-py3-none-any.whl',
            ],
            id='wheel-direct-no-isolation',
        ),
        pytest.param(
            ['--sdist', '--no-isolation'],
            [
                '* Getting build dependencies for sdist...',
                '* Building sdist...',
                'Successfully built test_setuptools-1.0.0.tar.gz',
            ],
            id='sdist-direct-no-isolation',
        ),
        pytest.param(
            ['--sdist', '--wheel', '--no-isolation'],
            [
                '* Getting build dependencies for sdist...',
                '* Building sdist...',
                '* Getting build dependencies for wheel...',
                '* Building wheel...',
                'Successfully built test_setuptools-1.0.0.tar.gz and test_setuptools-1.0.0-py3-none-any.whl',
            ],
            id='sdist-and-wheel-direct-no-isolation',
        ),
        pytest.param(
            ['--metadata'],
            [
                '* Creating isolated environment: venv+pip...',
                '* Getting metadata for wheel...',
                '* Getting build dependencies for wheel...',
                '* Installing packages in isolated environment:',
                '  - setuptools >= 42.0.0',
            ],
            id='metadata-isolation',
            marks=[pytest.mark.network, pytest.mark.isolated],
        ),
        pytest.param(
            ['--metadata', '--no-isolation'],
            [
                '* Getting build dependencies for wheel...',
                '* Getting metadata for wheel...',
            ],
            id='metadata-no-isolation',
        ),
    ],
)
@pytest.mark.flaky(reruns=5)
def test_logging_output(package_test_setuptools, tmp_dir, capsys, args, output):
    build.__main__.main([package_test_setuptools, '-o', tmp_dir, *args])
    _, stderr = capsys.readouterr()
    assert set(stderr.splitlines()) <= set(output)


@pytest.mark.pypy3323bug
@pytest.mark.parametrize(
    ('color', 'stderr_error', 'stderr_body'),
    [
        (
            False,
            'ERROR ',
            [
                '* Creating isolated environment: venv+pip...',
                '* Installing packages in isolated environment:',
                '  - setuptools >= 42.0.0',
                '  - this is invalid',
            ],
        ),
        (
            True,
            '\33[91mERROR\33[0m ',
            [
                '\33[1m* Creating isolated environment: venv+pip...\33[0m',
                '\33[1m* Installing packages in isolated environment:\33[0m',
                '  - setuptools >= 42.0.0',
                '  - this is invalid',
            ],
        ),
    ],
    ids=['no-color', 'color'],
)
@pytest.mark.usefixtures('local_pip')
def test_logging_output_env_subprocess_error(
    mocker,
    monkeypatch,
    package_test_invalid_requirements,
    tmp_dir,
    capsys: pytest.CaptureFixture,
    color,
    stderr_body,
    stderr_error,
):
    try:
        # do not inject hook to have clear output on capsys
        mocker.patch('colorama.init')
    except ModuleNotFoundError:  # colorama might not be available
        pass

    monkeypatch.delenv('NO_COLOR', raising=False)
    monkeypatch.setenv('FORCE_COLOR' if color else 'NO_COLOR', '')

    with pytest.raises(SystemExit):
        build.__main__.main([package_test_invalid_requirements, '-o', tmp_dir])
    outerr = capsys.readouterr()
    stderr = outerr.err.splitlines()

    assert stderr[:4] == stderr_body
    assert stderr[-1].startswith(stderr_error)

    # Newer versions of pip also color stderr - strip them if present
    assert any(ANSI_STRIP.sub('', e).strip().startswith('< ERROR: Invalid requirement: ') for e in stderr)


@pytest.mark.parametrize(
    ('tty', 'env', 'colors'),
    [
        (False, {}, build.__main__._NO_COLORS),
        (True, {}, build.__main__._COLORS),
        (False, {'NO_COLOR': ''}, build.__main__._NO_COLORS),
        (True, {'NO_COLOR': ''}, build.__main__._NO_COLORS),
        (False, {'FORCE_COLOR': ''}, build.__main__._COLORS),
        (True, {'FORCE_COLOR': ''}, build.__main__._COLORS),
    ],
)
def test_colors(mocker, monkeypatch, tty, env, colors):
    mocker.patch('sys.stdout.isatty', return_value=tty)
    for key, value in env.items():
        monkeypatch.setenv(key, value)

    build.__main__._init_colors()

    assert build.__main__._styles.get() == colors


def test_colors_conflict(monkeypatch):
    with monkeypatch.context() as m:
        m.setenv('NO_COLOR', '')
        m.setenv('FORCE_COLOR', '')

        with pytest.warns(
            UserWarning,
            match='Both NO_COLOR and FORCE_COLOR environment variables are set, disabling color',
        ):
            build.__main__._init_colors()

        assert build.__main__._styles.get() == build.__main__._NO_COLORS


def test_logging_output_venv_failure(monkeypatch, package_test_flit, tmp_dir, capsys):
    def raise_called_process_err(*args, **kwargs):
        raise subprocess.CalledProcessError(1, ['test', 'args'], b'stdoutput', b'stderror')

    monkeypatch.setattr(venv.EnvBuilder, 'create', raise_called_process_err)
    monkeypatch.setenv('NO_COLOR', '')

    with pytest.raises(SystemExit):
        build.__main__.main([package_test_flit, '-o', tmp_dir])

    _, stderr = capsys.readouterr()

    assert (
        stderr
        == """\
* Creating isolated environment: venv+pip...
> test args
< stdoutput
< stderror
ERROR Failed to create venv. Maybe try installing virtualenv.
"""
    )


@pytest.mark.network
def test_verbose_logging_output(
    subtests: pytest.Subtests,
    capfd: pytest.CaptureFixture,
    monkeypatch,
    tmp_dir,
    package_test_setuptools,
):
    monkeypatch.setenv('NO_COLOR', '')

    no_of_lines = -1

    for verbosity in range(-2, 3):
        with subtests.test(verbosity=verbosity):
            cmd = [package_test_setuptools, '-w', '-o', tmp_dir]
            if verbosity:
                cmd.insert(0, f'-{("v" if verbosity > 0 else "q") * abs(verbosity)}')

            build.__main__.main(cmd)

            new_no_of_lines = sum(1 for s in capfd.readouterr() for i in s.splitlines())
            assert new_no_of_lines > no_of_lines
            no_of_lines = new_no_of_lines


def test_metadata_json_output(
    capsys: pytest.CaptureFixture,
    package_test_setuptools,
):
    build.__main__.main([package_test_setuptools, '--metadata', '-n'])

    stdout = capsys.readouterr().out
    metadata = json.loads(stdout)
    # Name normalised in old versions of setuptools.
    assert metadata['name'] in {'test_setuptools', 'test-setuptools'}
    assert metadata['version'] == '1.0.0'


def test_parse_args_verified_release(mocker):
    verified_release = mocker.patch('build.__main__._build_verified_release', return_value=['a-1.tar.gz', 'a-1.whl'])

    build.__main__.main(['--verified-release'])

    verified_release.assert_called_once_with(
        cwd,
        out,
        config_settings={},
        isolation=True,
        skip_dependency_check=False,
        installer=None,
        python_executable=None,
    )


def test_parse_args_verified_release_metadata(mocker):
    verified_release_metadata = mocker.patch('build.__main__._build_verified_release_metadata', return_value=[])

    build.__main__.main(['--verified-release', '--metadata'])

    verified_release_metadata.assert_called_once_with(
        cwd,
        out,
        config_settings={},
        isolation=True,
        skip_dependency_check=False,
        installer=None,
        python_executable=None,
    )


@pytest.mark.parametrize('flag', ['--sdist', '-s', '--wheel', '-w'])
def test_verified_release_incompatible_with_sdist_or_wheel(flag, capsys):
    with pytest.raises(SystemExit) as exc_info:
        build.__main__.main(['--verified-release', flag])

    assert exc_info.value.code == 2
    assert '--verified-release: not allowed with --sdist or --wheel' in capsys.readouterr().err


@pytest.mark.pypy3323bug
def test_verified_release(tmp_dir, package_test_setuptools):
    # pre-existing unrelated content is left alone
    with open(os.path.join(tmp_dir, 'unrelated.txt'), 'w') as file:
        file.write('keep me')

    build.__main__.main([package_test_setuptools, '--verified-release', '--no-isolation', '-o', tmp_dir])

    assert sorted(os.listdir(tmp_dir)) == [
        'test_setuptools-1.0.0-py3-none-any.whl',
        'test_setuptools-1.0.0.tar.gz',
        'unrelated.txt',
    ]


@pytest.mark.pypy3323bug
def test_verified_release_metadata(capsys, tmp_dir, package_test_setuptools):
    outdir = os.path.join(tmp_dir, 'dist')

    build.__main__.main([package_test_setuptools, '--verified-release', '--metadata', '--no-isolation', '-o', outdir])

    metadata = json.loads(capsys.readouterr().out)
    # Name normalised in old versions of setuptools.
    assert metadata['name'] in {'test_setuptools', 'test-setuptools'}
    assert metadata['version'] == '1.0.0'
    # nothing is written to the output directory
    assert not os.path.exists(outdir)


@pytest.mark.pypy3323bug
def test_verified_release_metadata_matches_release_metadata(capsys, tmp_dir, package_test_setuptools):
    build.__main__.main([package_test_setuptools, '--verified-release', '--metadata', '--no-isolation', '-o', tmp_dir])
    cli_metadata = json.loads(capsys.readouterr().out)

    sdist_name, wheel_name = build.__main__.build_package_via_sdist(
        package_test_setuptools, tmp_dir, ['wheel'], isolation=False
    )

    assert build.util.release_metadata(os.path.join(tmp_dir, sdist_name), os.path.join(tmp_dir, wheel_name)) == cli_metadata


@pytest.mark.pypy3323bug
def test_verified_release_conflict(tmp_dir, package_test_setuptools, capsys):
    # a same-name file with different bytes blocks the release
    sdist_path = os.path.join(tmp_dir, 'test_setuptools-1.0.0.tar.gz')
    with open(sdist_path, 'wb') as file:
        file.write(b'not the real sdist')

    with pytest.raises(SystemExit) as exc_info:
        build.__main__.main([package_test_setuptools, '--verified-release', '--no-isolation', '-o', tmp_dir])

    assert exc_info.value.code == 1
    assert 'a different file with the same name already exists' in capsys.readouterr().err
    # the original file is untouched and no release file was left behind
    assert os.listdir(tmp_dir) == ['test_setuptools-1.0.0.tar.gz']
    with open(sdist_path, 'rb') as file:
        assert file.read() == b'not the real sdist'


@pytest.mark.pypy3323bug
def test_verified_release_conflict_rolls_back(tmp_dir, package_test_setuptools):
    # a conflict on the wheel removes the sdist placed by this run
    wheel_path = os.path.join(tmp_dir, 'test_setuptools-1.0.0-py3-none-any.whl')
    with open(wheel_path, 'wb') as file:
        file.write(b'not the real wheel')

    with pytest.raises(SystemExit) as exc_info:
        build.__main__.main([package_test_setuptools, '--verified-release', '--no-isolation', '-o', tmp_dir])

    assert exc_info.value.code == 1
    assert os.listdir(tmp_dir) == ['test_setuptools-1.0.0-py3-none-any.whl']
    with open(wheel_path, 'rb') as file:
        assert file.read() == b'not the real wheel'


@pytest.mark.pypy3323bug
def test_verified_release_non_regular_target(tmp_dir, package_test_setuptools):
    os.mkdir(os.path.join(tmp_dir, 'test_setuptools-1.0.0.tar.gz'))

    with pytest.raises(SystemExit) as exc_info:
        build.__main__.main([package_test_setuptools, '--verified-release', '--no-isolation', '-o', tmp_dir])

    assert exc_info.value.code == 1
    assert os.listdir(tmp_dir) == ['test_setuptools-1.0.0.tar.gz']


@pytest.mark.pypy3323bug
def test_verified_release_cant_build_via_sdist(tmp_dir, package_test_cant_build_via_sdist):
    with pytest.raises(SystemExit) as exc_info:
        build.__main__.main([package_test_cant_build_via_sdist, '--verified-release', '--no-isolation', '-o', tmp_dir])

    assert exc_info.value.code == 1
    # the failed run leaves no release files behind
    assert os.listdir(tmp_dir) == []


def _release_files(staging, sdist_content=b'sdist', wheel_content=b'wheel'):
    os.makedirs(staging, exist_ok=True)
    sdist = os.path.join(staging, 'pkg-1.0.tar.gz')
    wheel = os.path.join(staging, 'pkg-1.0-py3-none-any.whl')
    with open(sdist, 'wb') as file:
        file.write(sdist_content)
    with open(wheel, 'wb') as file:
        file.write(wheel_content)
    return [(sdist, 'pkg-1.0.tar.gz'), (wheel, 'pkg-1.0-py3-none-any.whl')]


def test_publish_release_keeps_originals_and_fills_missing(tmp_path):
    files = _release_files(str(tmp_path / 'staging'))
    dist = str(tmp_path / 'dist')

    build.__main__._publish_release(dist, files)
    assert sorted(os.listdir(dist)) == ['pkg-1.0-py3-none-any.whl', 'pkg-1.0.tar.gz']

    sdist_stat = os.stat(os.path.join(dist, 'pkg-1.0.tar.gz'))
    wheel_stat = os.stat(os.path.join(dist, 'pkg-1.0-py3-none-any.whl'))

    # re-publishing identical content keeps the original files in place
    build.__main__._publish_release(dist, _release_files(str(tmp_path / 'staging2')))
    assert os.stat(os.path.join(dist, 'pkg-1.0.tar.gz')).st_ino == sdist_stat.st_ino
    assert os.stat(os.path.join(dist, 'pkg-1.0.tar.gz')).st_mtime_ns == sdist_stat.st_mtime_ns
    assert os.stat(os.path.join(dist, 'pkg-1.0-py3-none-any.whl')).st_ino == wheel_stat.st_ino

    # only the missing file is filled in
    os.unlink(os.path.join(dist, 'pkg-1.0-py3-none-any.whl'))
    build.__main__._publish_release(dist, _release_files(str(tmp_path / 'staging3')))
    assert sorted(os.listdir(dist)) == ['pkg-1.0-py3-none-any.whl', 'pkg-1.0.tar.gz']
    assert os.stat(os.path.join(dist, 'pkg-1.0.tar.gz')).st_ino == sdist_stat.st_ino
    assert os.stat(os.path.join(dist, 'pkg-1.0-py3-none-any.whl')).st_ino != wheel_stat.st_ino


def test_publish_release_conflict_leaves_no_files(tmp_path):
    files = _release_files(str(tmp_path / 'staging'))
    dist = str(tmp_path / 'dist')
    os.mkdir(dist)
    sdist_path = os.path.join(dist, 'pkg-1.0.tar.gz')
    with open(sdist_path, 'wb') as file:
        file.write(b'other')

    with pytest.raises(build.BuildException, match='a different file with the same name already exists'):
        build.__main__._publish_release(dist, files)

    with open(sdist_path, 'rb') as file:
        assert file.read() == b'other'
    assert not os.path.exists(os.path.join(dist, 'pkg-1.0-py3-none-any.whl'))


def test_publish_release_rolls_back_on_conflict(tmp_path):
    files = _release_files(str(tmp_path / 'staging'))
    dist = str(tmp_path / 'dist')
    os.mkdir(dist)
    wheel_path = os.path.join(dist, 'pkg-1.0-py3-none-any.whl')
    with open(wheel_path, 'wb') as file:
        file.write(b'other')

    with pytest.raises(build.BuildException, match='a different file with the same name already exists'):
        build.__main__._publish_release(dist, files)

    # the sdist placed by this run is removed again, the original wheel stays
    assert not os.path.exists(os.path.join(dist, 'pkg-1.0.tar.gz'))
    with open(wheel_path, 'rb') as file:
        assert file.read() == b'other'


@pytest.mark.parametrize('target', ['directory', 'symlink'])
def test_publish_release_non_regular_target(tmp_path, target):
    files = _release_files(str(tmp_path / 'staging'))
    dist = str(tmp_path / 'dist')
    os.mkdir(dist)
    sdist_path = os.path.join(dist, 'pkg-1.0.tar.gz')
    if target == 'directory':
        os.mkdir(sdist_path)
    else:
        os.symlink(files[0][0], sdist_path)

    with pytest.raises(build.BuildException, match='non-regular file'):
        build.__main__._publish_release(dist, files)

    assert not os.path.exists(os.path.join(dist, 'pkg-1.0-py3-none-any.whl'))


def test_publish_release_concurrent_conflicting(tmp_path):
    dist = str(tmp_path / 'dist')
    os.mkdir(dist)
    files = [
        _release_files(str(tmp_path / 'staging1'), b'sdist1', b'wheel1'),
        _release_files(str(tmp_path / 'staging2'), b'sdist2', b'wheel2'),
    ]

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = [
            future.exception() for future in [executor.submit(build.__main__._publish_release, dist, f) for f in files]
        ]

    # the releases are serialized: exactly one publisher succeeds ...
    errors = [error for error in outcomes if error is not None]
    assert len(errors) == 1
    assert isinstance(errors[0], build.BuildException)
    # ... and the winner's pair is published consistently, untouched by the loser
    with open(os.path.join(dist, 'pkg-1.0.tar.gz'), 'rb') as file:
        winner = file.read()
    with open(os.path.join(dist, 'pkg-1.0-py3-none-any.whl'), 'rb') as file:
        assert file.read() == b'wheel' + winner[-1:]


def test_publish_release_concurrent_identical(tmp_path):
    dist = str(tmp_path / 'dist')
    os.mkdir(dist)
    files = [_release_files(str(tmp_path / 'staging1')), _release_files(str(tmp_path / 'staging2'))]

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = [
            future.exception() for future in [executor.submit(build.__main__._publish_release, dist, f) for f in files]
        ]

    assert outcomes == [None, None]
    assert sorted(os.listdir(dist)) == ['pkg-1.0-py3-none-any.whl', 'pkg-1.0.tar.gz']


@pytest.mark.parametrize(
    'cli_args',
    [
        ['--python', '/usr/bin/python3'],
        ['--python', '/usr/bin/python3', '--skip-dependency-check'],
        ['--python', 'relative/python'],
    ],
)
def test_python_option_validation(cli_args, capsys):
    with pytest.raises(SystemExit) as exc_info:
        build.__main__.main(cli_args)

    assert exc_info.value.code == 2
    assert '--python' in capsys.readouterr().err


def test_python_option_is_passed_through(mocker):
    build_package_via_sdist = mocker.patch('build.__main__.build_package_via_sdist', return_value=['something'])
    target = '/usr/bin/python3'

    build.__main__.main(['--no-isolation', '--python', target])

    assert build_package_via_sdist.call_args.kwargs['python_executable'] == target
    assert build_package_via_sdist.call_args.kwargs['isolation'] is False


def test_python_option_single_build_passes_through(mocker):
    build_package = mocker.patch('build.__main__.build_package', return_value=['something'])

    build.__main__.main(['--wheel', '--no-isolation', '--python', '/usr/bin/python3'])

    assert build_package.call_args.kwargs['python_executable'] == '/usr/bin/python3'


def test_python_option_metadata_passes_through(mocker):
    metadata_build = mocker.patch('build.__main__._build_metadata', return_value=[])

    build.__main__.main(['--metadata', '--no-isolation', '--python', '/usr/bin/python3'])

    assert metadata_build.call_args.kwargs['python_executable'] == '/usr/bin/python3'


def test_python_option_verified_release_passes_through(mocker):
    verified_release = mocker.patch('build.__main__._build_verified_release', return_value=[])

    build.__main__.main(['--verified-release', '--no-isolation', '--python', '/usr/bin/python3'])

    assert verified_release.call_args.kwargs['python_executable'] == '/usr/bin/python3'


def test_python_option_missing_dependencies_aborts_before_build(mocker, package_test_optional_hooks, tmp_dir):
    from build._target_env import TargetEnvironment

    builder = mocker.patch('build.__main__.ProjectBuilder', autospec=True).return_value
    builder.python_executable = '/usr/bin/python3'
    builder.check_dependencies.return_value = {('missing-chain-a',), ('parent', 'child-missing')}
    builder.build_system_requires = set()
    mocker.patch.object(TargetEnvironment, 'marker_environment', return_value={})
    mocker.patch.object(TargetEnvironment, 'lookup', side_effect=lambda names: dict.fromkeys(names))

    with pytest.raises(SystemExit) as exc_info:
        build.__main__.main(
            ['--wheel', '--no-isolation', '--python', '/usr/bin/python3', package_test_optional_hooks, '-o', tmp_dir]
        )

    assert exc_info.value.code == 1
    builder.check_dependencies.assert_called_once()
    builder.build.assert_not_called()


@pytest.fixture
def no_dependency_target_python(tmp_path_factory):
    """A bare interpreter in which a requirements-free backend can run without anything installed."""
    path = tmp_path_factory.mktemp('no-dep-target')
    venv.EnvBuilder(symlinks=True, with_pip=False).create(str(path))
    return str(path / 'bin' / 'python')


def test_python_runs_backend_in_target_python(no_dependency_target_python, tmp_dir):
    # the inline backend only uses the standard library and declares no requirements,
    # so the wheel is genuinely built by the bare target interpreter
    inline_srcdir = os.path.join(os.path.dirname(__file__), 'packages', 'inline')

    build.__main__.main(['--wheel', '--no-isolation', '--python', no_dependency_target_python, inline_srcdir, '-o', tmp_dir])

    wheels = [name for name in os.listdir(tmp_dir) if name.endswith('.whl')]
    assert len(wheels) == 1
    assert wheels[0].startswith('demo_pkg_inline-1.0.0-')


def test_python_rechecks_dependencies_on_every_stage(
    mocker,
    package_test_optional_hooks,
    no_dependency_target_python,
    tmp_dir,
):
    import io
    import tarfile as stdlib_tarfile

    from build._compat import tarfile

    created = []

    class RecordingBuilder:
        def __init__(self, srcdir, **kwargs):
            self.python_executable = kwargs['python_executable']
            self.check_calls = 0
            created.append(self)

        def check_dependencies(self, distribution, config_settings=None):
            self.check_calls += 1
            return set()

        def build(self, distribution, output_directory, config_settings=None):
            if distribution == 'sdist':
                name = 'stub-1.0.0.tar.gz'
                path = os.path.join(output_directory, name)
                with tarfile.TarFile.open(path, 'w:gz') as archive:
                    info = stdlib_tarfile.TarInfo('stub-1.0.0/pyproject.toml')
                    data = b'[build-system]\nrequires = []\nbuild-backend = "x"\n'
                    info.size = len(data)
                    archive.addfile(info, io.BytesIO(data))
                return path
            path = os.path.join(output_directory, 'stub-1.0.0-py3-none-any.whl')
            with open(path, 'w') as file:
                file.write('stub')
            return path

    mocker.patch('build.__main__.ProjectBuilder', side_effect=RecordingBuilder)

    build.__main__.main(
        ['--no-isolation', '--python', no_dependency_target_python, package_test_optional_hooks, '-o', tmp_dir]
    )

    # one builder per stage (sdist, then wheel from it), both bound to the target and both re-checked
    assert len(created) == 2
    assert all(builder.python_executable == no_dependency_target_python for builder in created)
    assert all(builder.check_calls == 1 for builder in created)


def test_python_missing_dependencies_stop_before_each_stage(
    mocker,
    package_test_optional_hooks,
    no_dependency_target_python,
    tmp_dir,
):
    class FailingBuilder:
        def __init__(self, srcdir, **kwargs):
            self.python_executable = kwargs['python_executable']

        def check_dependencies(self, distribution, config_settings=None):
            # the sdist stage is already unsatisfied; its build hook must never run
            return {('never-installed',)}

        def build(self, distribution, output_directory, config_settings=None):
            msg = 'the build hook must not run when dependencies are missing'
            raise AssertionError(msg)

    mocker.patch('build.__main__.ProjectBuilder', side_effect=FailingBuilder)

    with pytest.raises(SystemExit) as exc_info:
        build.__main__.main(
            ['--no-isolation', '--python', no_dependency_target_python, package_test_optional_hooks, '-o', tmp_dir]
        )

    assert exc_info.value.code == 1
    assert not os.listdir(tmp_dir)
