import logging
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
import uvicorn
from fastapi.testclient import TestClient
from httpx2 import Response
from typer.testing import CliRunner
from uvicorn.importer import import_from_string

from fastapi_cli.cli import app
from fastapi_cli.utils.cli import get_uvicorn_log_config
from tests.utils import changing_dir

runner = CliRunner()

assets_path = Path(__file__).parent / "assets"


@pytest.fixture(autouse=True)
def isolate_cli_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FASTAPI_ENV", raising=False)
    monkeypatch.delenv("FASTAPI_TIMEOUT_KEEP_ALIVE", raising=False)
    monkeypatch.setattr("fastapi_cli.cli.should_use_rich_logs", lambda: True)


def test_dev() -> None:
    with changing_dir(assets_path):
        with patch.object(uvicorn, "run") as mock_run:
            result = runner.invoke(app, ["dev", "single_file_app.py"])
            assert result.exit_code == 0, result.output
            assert mock_run.called
            assert mock_run.call_args
            assert mock_run.call_args.kwargs == {
                "app": "single_file_app:app",
                "host": "127.0.0.1",
                "port": 8000,
                "reload": True,
                "reload_dirs": None,
                "workers": None,
                "root_path": "",
                "proxy_headers": True,
                "forwarded_allow_ips": None,
                "log_config": get_uvicorn_log_config(),
            }
        assert "Starting FastAPI in development mode" in result.output
        assert "Using import string: single_file_app:app" in result.output
        assert "Server started at http://127.0.0.1:8000" in result.output
        assert "Documentation at http://127.0.0.1:8000/docs" in result.output
        # a passed path is explicit, so no source hint and no pyproject nudge
        assert "(auto-discovered" not in result.output
        assert "You can configure an entrypoint in pyproject.toml" not in result.output
        # the step-by-step narration is --verbose only
        assert "Searching for package file structure" not in result.output
        assert "Configuration sources:" not in result.output


def _get_fastapi_env_response(*, command: str, fastapi_env: str | None) -> Response:
    module_name = "environment_app"
    sys.modules.pop(module_name, None)

    try:
        with changing_dir(assets_path):
            with patch.object(uvicorn, "run") as mock_run:
                result = runner.invoke(
                    app,
                    [command, f"{module_name}.py"],
                    env={"FASTAPI_ENV": fastapi_env},
                )

        assert result.exit_code == 0, result.output
        assert mock_run.call_args
        imported_app = import_from_string(mock_run.call_args.kwargs["app"])
        with TestClient(imported_app) as test_client:
            return test_client.get("/fastapi-env")
    finally:
        sys.modules.pop(module_name, None)


def test_dev_sets_fastapi_env_before_app_import() -> None:
    response = _get_fastapi_env_response(command="dev", fastapi_env=None)

    assert response.status_code == 200
    assert response.json() == {"fastapi_env": "development"}


def test_dev_does_not_override_existing_fastapi_env() -> None:
    response = _get_fastapi_env_response(command="dev", fastapi_env="chicken")

    assert response.status_code == 200
    assert response.json() == {"fastapi_env": "chicken"}


def test_run_does_not_set_fastapi_env() -> None:
    response = _get_fastapi_env_response(command="run", fastapi_env=None)

    assert response.status_code == 200
    assert response.json() == {"fastapi_env": None}


def test_run_uses_uvicorn_default_log_config_without_rich_logs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("fastapi_cli.cli.should_use_rich_logs", lambda: False)

    with changing_dir(assets_path):
        with patch.object(uvicorn, "run") as mock_run:
            result = runner.invoke(app, ["run", "single_file_app.py"])
            assert result.exit_code == 0, result.output
            assert mock_run.called
            assert mock_run.call_args

    assert "log_config" not in mock_run.call_args.kwargs


def test_dev_no_args_auto_discovery() -> None:
    """Test that auto-discovery works when no args and no pyproject.toml entrypoint"""
    with changing_dir(assets_path / "default_files" / "default_main"):
        with patch.object(uvicorn, "run") as mock_run:
            result = runner.invoke(app, ["dev"])  # No path argument
            assert result.exit_code == 0, result.output
            assert mock_run.called
            assert mock_run.call_args
            assert mock_run.call_args.kwargs["app"] == "main:app"
            assert mock_run.call_args.kwargs["host"] == "127.0.0.1"
            assert mock_run.call_args.kwargs["port"] == 8000
            assert mock_run.call_args.kwargs["reload"] is True
        assert "Starting FastAPI in development mode" in result.output
        assert "Using import string: main:app" in result.output
        # Rich can wrap the rest of the hint based on terminal and emoji width
        assert "(auto-discovered, use --verbose" in result.output
        # auto-discovery nudges you to pin the entrypoint
        assert "You can configure an entrypoint in pyproject.toml" in result.output
        assert "[tool.fastapi]" in result.output
        assert 'entrypoint = "main:app"' in result.output
        # the full breakdown stays behind --verbose
        assert "Configuration sources:" not in result.output


def test_dev_package() -> None:
    with changing_dir(assets_path):
        with patch.object(uvicorn, "run") as mock_run:
            result = runner.invoke(app, ["dev", "nested_package/package"])
            assert result.exit_code == 0, result.output
            assert mock_run.called
            assert mock_run.call_args
            assert mock_run.call_args.kwargs == {
                "app": "nested_package.package:app",
                "host": "127.0.0.1",
                "port": 8000,
                "reload": True,
                "reload_dirs": None,
                "workers": None,
                "root_path": "",
                "proxy_headers": True,
                "forwarded_allow_ips": None,
                "log_config": get_uvicorn_log_config(),
            }
        assert "Starting FastAPI in development mode" in result.output
        assert "Using import string: nested_package.package:app" in result.output
        assert "Server started at http://127.0.0.1:8000" in result.output
        assert "Documentation at http://127.0.0.1:8000/docs" in result.output
        assert "(auto-discovered" not in result.output
        assert "You can configure an entrypoint in pyproject.toml" not in result.output
        # the file tree is --verbose only
        assert "📁 package" not in result.output


def test_dev_args() -> None:
    with changing_dir(assets_path):
        with patch.object(uvicorn, "run") as mock_run:
            result = runner.invoke(
                app,
                [
                    "dev",
                    "single_file_app.py",
                    "--host",
                    "192.168.0.2",
                    "--port",
                    "8080",
                    "--no-reload",
                    "--root-path",
                    "/api",
                    "--app",
                    "api",
                    "--no-proxy-headers",
                    "--timeout-keep-alive",
                    "0",
                    "--log-level",
                    "debug",
                ],
            )
            assert result.exit_code == 0, result.output
            assert mock_run.called
            assert mock_run.call_args
            assert mock_run.call_args.kwargs == {
                "app": "single_file_app:api",
                "host": "192.168.0.2",
                "port": 8080,
                "reload": False,
                "reload_dirs": None,
                "workers": None,
                "root_path": "/api",
                "proxy_headers": False,
                "forwarded_allow_ips": None,
                "timeout_keep_alive": 0,
                "log_level": "debug",
                "log_config": get_uvicorn_log_config(),
            }
        assert "Starting FastAPI in development mode" in result.output
        assert "Using import string: single_file_app:api" in result.output
        assert "Server started at http://192.168.0.2:8080" in result.output
        assert "Documentation at http://192.168.0.2:8080/docs" in result.output
        assert "(auto-discovered" not in result.output
        assert "You can configure an entrypoint in pyproject.toml" not in result.output


def test_dev_env_vars() -> None:
    with changing_dir(assets_path):
        with patch.object(uvicorn, "run") as mock_run:
            result = runner.invoke(
                app,
                ["dev", "single_file_app.py"],
                env={"PORT": "8111", "FASTAPI_TIMEOUT_KEEP_ALIVE": "0"},
            )
            assert result.exit_code == 0, result.output
            assert mock_run.called
            assert mock_run.call_args
            assert mock_run.call_args.kwargs == {
                "app": "single_file_app:app",
                "host": "127.0.0.1",
                "port": 8111,
                "reload": True,
                "reload_dirs": None,
                "workers": None,
                "root_path": "",
                "proxy_headers": True,
                "forwarded_allow_ips": None,
                "timeout_keep_alive": 0,
                "log_config": get_uvicorn_log_config(),
            }
        assert "Starting FastAPI in development mode" in result.output
        assert "Using import string: single_file_app:app" in result.output
        assert "Server started at http://127.0.0.1:8111" in result.output
        assert "Documentation at http://127.0.0.1:8111/docs" in result.output


def test_dev_env_vars_and_args() -> None:
    with changing_dir(assets_path):
        with patch.object(uvicorn, "run") as mock_run:
            result = runner.invoke(
                app,
                [
                    "dev",
                    "single_file_app.py",
                    "--port",
                    "8080",
                    "--timeout-keep-alive",
                    "0",
                ],
                env={"PORT": "8111", "FASTAPI_TIMEOUT_KEEP_ALIVE": "100"},
            )
            assert result.exit_code == 0, result.output
            assert mock_run.called
            assert mock_run.call_args
            assert mock_run.call_args.kwargs == {
                "app": "single_file_app:app",
                "host": "127.0.0.1",
                "port": 8080,
                "reload": True,
                "reload_dirs": None,
                "workers": None,
                "root_path": "",
                "proxy_headers": True,
                "forwarded_allow_ips": None,
                "timeout_keep_alive": 0,
                "log_config": get_uvicorn_log_config(),
            }
        assert "Starting FastAPI in development mode" in result.output
        assert "Using import string: single_file_app:app" in result.output
        assert "Server started at http://127.0.0.1:8080" in result.output
        assert "Documentation at http://127.0.0.1:8080/docs" in result.output


def test_dev_verbose() -> None:
    """--verbose restores the full narration and the module file tree."""
    with changing_dir(assets_path):
        with patch.object(uvicorn, "run") as mock_run:
            result = runner.invoke(app, ["dev", "nested_package/package", "--verbose"])
            assert result.exit_code == 0, result.output
            assert mock_run.called
        assert "Starting FastAPI in development mode" in result.output
        assert "Searching for package file structure" in result.output
        assert "Importing from" in result.output
        assert "Importing the FastAPI app object" in result.output
        assert "from nested_package.package import app" in result.output
        assert "Using import string: nested_package.package:app" in result.output
        # module and app come from different sources here
        assert "Configuration sources:" in result.output
        assert "Module: path CLI argument" in result.output
        assert "App name: auto-discovery" in result.output
        # the file tree
        assert "📁 package" in result.output
        assert "🐍 __init__.py" in result.output
        # the source hint is folded away in verbose mode
        assert "(auto-discovered, use --verbose to learn more)" not in result.output


def test_dev_verbose_auto_discovery() -> None:
    """--verbose with auto-discovery shows the single 'import string' source."""
    with changing_dir(assets_path / "default_files" / "default_main"):
        with patch.object(uvicorn, "run") as mock_run:
            result = runner.invoke(app, ["dev", "--verbose"])
            assert result.exit_code == 0, result.output
            assert mock_run.called
        assert "Searching for package file structure" in result.output
        assert "Importing the FastAPI app object" in result.output
        assert "Using import string: main:app" in result.output
        assert "Configuration sources:" in result.output
        # module and app share the same source (auto-discovery)
        assert "Import string: auto-discovery" in result.output
        # auto-discovery still nudges to pin the entrypoint
        assert "You can configure an entrypoint in pyproject.toml" in result.output


def test_global_verbose_enables_debug_logging() -> None:
    with changing_dir(assets_path):
        with patch.object(uvicorn, "run"):
            result = runner.invoke(app, ["--verbose", "dev", "single_file_app.py"])
            assert result.exit_code == 0, result.output

    assert logging.getLogger("fastapi_cli").level == logging.DEBUG

    # a run without --verbose resets the level
    with changing_dir(assets_path):
        with patch.object(uvicorn, "run"):
            result = runner.invoke(app, ["dev", "single_file_app.py"])
            assert result.exit_code == 0, result.output

    assert logging.getLogger("fastapi_cli").level == logging.INFO


def test_entrypoint_mutually_exclusive_with_path() -> None:
    result = runner.invoke(app, ["dev", "mymodule.py", "--entrypoint", "other:app"])

    assert result.exit_code == 1
    assert (
        "Cannot use --entrypoint together with path or --app arguments" in result.output
    )


def test_entrypoint_mutually_exclusive_with_app() -> None:
    result = runner.invoke(app, ["dev", "--app", "myapp", "--entrypoint", "other:app"])
    assert result.exit_code == 1
    assert (
        "Cannot use --entrypoint together with path or --app arguments" in result.output
    )


def test_run() -> None:
    with changing_dir(assets_path):
        with patch.object(uvicorn, "run") as mock_run:
            result = runner.invoke(app, ["run", "single_file_app.py"])
            assert result.exit_code == 0, result.output
            assert mock_run.called
            assert mock_run.call_args
            assert mock_run.call_args.kwargs == {
                "app": "single_file_app:app",
                "host": "0.0.0.0",
                "port": 8000,
                "reload": False,
                "reload_dirs": None,
                "workers": None,
                "root_path": "",
                "proxy_headers": True,
                "forwarded_allow_ips": None,
                "log_config": get_uvicorn_log_config(),
            }
        assert "Starting FastAPI in production mode" in result.output
        assert "Using import string: single_file_app:app" in result.output
        assert "Server started at http://0.0.0.0:8000" in result.output
        assert "Documentation at http://0.0.0.0:8000/docs" in result.output


def test_run_trust_proxy() -> None:
    with changing_dir(assets_path):
        with patch.object(uvicorn, "run") as mock_run:
            result = runner.invoke(
                app, ["run", "single_file_app.py", "--forwarded-allow-ips", "*"]
            )
            assert result.exit_code == 0, result.output
            assert mock_run.called
            assert mock_run.call_args
            assert mock_run.call_args.kwargs == {
                "app": "single_file_app:app",
                "host": "0.0.0.0",
                "port": 8000,
                "reload": False,
                "reload_dirs": None,
                "workers": None,
                "root_path": "",
                "proxy_headers": True,
                "forwarded_allow_ips": "*",
                "log_config": get_uvicorn_log_config(),
            }
        assert "Starting FastAPI in production mode" in result.output
        assert "Using import string: single_file_app:app" in result.output
        assert "Server started at http://0.0.0.0:8000" in result.output
        assert "Documentation at http://0.0.0.0:8000/docs" in result.output


def test_run_args() -> None:
    with changing_dir(assets_path):
        with patch.object(uvicorn, "run") as mock_run:
            result = runner.invoke(
                app,
                [
                    "run",
                    "single_file_app.py",
                    "--host",
                    "192.168.0.2",
                    "--port",
                    "8080",
                    "--no-reload",
                    "--workers",
                    "2",
                    "--root-path",
                    "/api",
                    "--app",
                    "api",
                    "--no-proxy-headers",
                    "--timeout-keep-alive",
                    "100",
                    "--log-level",
                    "warning",
                ],
            )
            assert result.exit_code == 0, result.output
            assert mock_run.called
            assert mock_run.call_args
            assert mock_run.call_args.kwargs == {
                "app": "single_file_app:api",
                "host": "192.168.0.2",
                "port": 8080,
                "reload": False,
                "reload_dirs": None,
                "workers": 2,
                "root_path": "/api",
                "proxy_headers": False,
                "forwarded_allow_ips": None,
                "timeout_keep_alive": 100,
                "log_level": "warning",
                "log_config": get_uvicorn_log_config(),
            }

        assert "Starting FastAPI in production mode" in result.output
        assert "Using import string: single_file_app:api" in result.output
        assert "Server started at http://192.168.0.2:8080" in result.output
        assert "Documentation at http://192.168.0.2:8080/docs" in result.output


@pytest.mark.parametrize("command", ["dev", "run"])
@pytest.mark.parametrize(
    ("args", "env"),
    [
        (["--timeout-keep-alive", "-1"], {}),
        ([], {"FASTAPI_TIMEOUT_KEEP_ALIVE": "-1"}),
        ([], {"FASTAPI_TIMEOUT_KEEP_ALIVE": "invalid"}),
    ],
)
def test_invalid_timeout_keep_alive(
    command: str, args: list[str], env: dict[str, str]
) -> None:
    result = runner.invoke(app, [command, *args], env=env)
    assert result.exit_code == 2, result.output
    assert "Invalid value for '--timeout-keep-alive'" in result.output


def test_run_env_vars() -> None:
    with changing_dir(assets_path):
        with patch.object(uvicorn, "run") as mock_run:
            result = runner.invoke(
                app,
                ["run", "single_file_app.py"],
                env={"PORT": "8111", "FASTAPI_TIMEOUT_KEEP_ALIVE": "100"},
            )
            assert result.exit_code == 0, result.output
            assert mock_run.called
            assert mock_run.call_args
            assert mock_run.call_args.kwargs == {
                "app": "single_file_app:app",
                "host": "0.0.0.0",
                "port": 8111,
                "reload": False,
                "reload_dirs": None,
                "workers": None,
                "root_path": "",
                "proxy_headers": True,
                "forwarded_allow_ips": None,
                "timeout_keep_alive": 100,
                "log_config": get_uvicorn_log_config(),
            }
        assert "Starting FastAPI in production mode" in result.output
        assert "Using import string: single_file_app:app" in result.output
        assert "Server started at http://0.0.0.0:8111" in result.output
        assert "Documentation at http://0.0.0.0:8111/docs" in result.output


def test_run_env_vars_and_args() -> None:
    with changing_dir(assets_path):
        with patch.object(uvicorn, "run") as mock_run:
            result = runner.invoke(
                app,
                [
                    "run",
                    "single_file_app.py",
                    "--port",
                    "8080",
                    "--timeout-keep-alive",
                    "0",
                ],
                env={"PORT": "8111", "FASTAPI_TIMEOUT_KEEP_ALIVE": "100"},
            )
            assert result.exit_code == 0, result.output
            assert mock_run.called
            assert mock_run.call_args
            assert mock_run.call_args.kwargs == {
                "app": "single_file_app:app",
                "host": "0.0.0.0",
                "port": 8080,
                "reload": False,
                "reload_dirs": None,
                "workers": None,
                "root_path": "",
                "proxy_headers": True,
                "forwarded_allow_ips": None,
                "timeout_keep_alive": 0,
                "log_config": get_uvicorn_log_config(),
            }
        assert "Starting FastAPI in production mode" in result.output
        assert "Using import string: single_file_app:app" in result.output
        assert "Server started at http://0.0.0.0:8080" in result.output
        assert "Documentation at http://0.0.0.0:8080/docs" in result.output


@pytest.mark.parametrize("command", ["dev", "run"])
@pytest.mark.parametrize(
    "public_url",
    [
        "https://myapp.example.com",
        "https://myapp.example.com/",
        "https://myapp.example.com/subpath/",
    ],
)
def test_public_url_env_var(command: str, public_url: str) -> None:
    with changing_dir(assets_path):
        with patch.object(uvicorn, "run") as mock_run:
            result = runner.invoke(
                app,
                [
                    command,
                    "single_file_app.py",
                    "--host",
                    "0.0.0.0",
                ],
                env={"FASTAPI_PUBLIC_URL": public_url},
            )
            assert result.exit_code == 0, result.output
            assert mock_run.called
            assert mock_run.call_args
            assert mock_run.call_args.kwargs == {
                "app": "single_file_app:app",
                "host": "0.0.0.0",
                "port": 8000,
                "reload": True if command == "dev" else False,
                "reload_dirs": None,
                "workers": None,
                "root_path": "",
                "proxy_headers": True,
                "forwarded_allow_ips": None,
                "log_config": get_uvicorn_log_config(),
            }

        assert "Using import string: single_file_app:app" in result.output
        assert (
            f"Starting FastAPI in {'development' if command == 'dev' else 'production'} mode"
            in result.output
        )
        expected_url_base = public_url.rstrip("/")
        assert f"Server started at {expected_url_base}" in result.output
        assert f"Documentation at {expected_url_base}/docs" in result.output


def test_run_error() -> None:
    with changing_dir(assets_path):
        result = runner.invoke(app, ["run", "non_existing_file.py"])
        assert result.exit_code == 1, result.output
        assert "Path does not exist non_existing_file.py" in result.output


def test_dev_help() -> None:
    result = runner.invoke(app, ["dev", "--help"])
    assert result.exit_code == 0, result.output
    assert "Run a FastAPI app in development mode." in result.output
    assert (
        "This is equivalent to fastapi run but with reload enabled and listening on the 127.0.0.1 address."
        in result.output
    )
    assert (
        "Otherwise, it uses the first FastAPI app found in the imported module or package."
        in result.output
    )
    assert "A path to a Python file or package directory" in result.output
    assert "The host to serve on." in result.output
    assert "The port to serve on." in result.output
    assert "Enable auto-reload of the server when (code) files change." in result.output
    assert "Set reload directories explicitly" in result.output
    assert "The root path is used to tell your app" in result.output
    assert "The name of the variable that contains the FastAPI app" in result.output
    assert "Use multiple worker processes." not in result.output


def test_run_help() -> None:
    result = runner.invoke(app, ["run", "--help"])
    assert result.exit_code == 0, result.output
    assert "Run a FastAPI app in production mode." in result.output
    assert (
        "This is equivalent to fastapi dev but with reload disabled and listening on the 0.0.0.0 address."
        in result.output
    )
    assert (
        "Otherwise, it uses the first FastAPI app found in the imported module or package."
        in result.output
    )
    assert "A path to a Python file or package directory" in result.output
    assert "The host to serve on." in result.output
    assert "The port to serve on." in result.output
    assert "Enable auto-reload of the server when (code) files change." in result.output
    assert "The root path is used to tell your app" in result.output
    assert "The name of the variable that contains the FastAPI app" in result.output
    assert "Use multiple worker processes." in result.output


def test_callback_help() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0, result.output
    assert "FastAPI CLI - The fastapi command line app." in result.output
    assert "Show the version and exit." in result.output


def test_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0, result.output
    assert "FastAPI CLI version:" in result.output
    assert "FastAPI Cloud CLI version:" in result.output


def test_dev_reload_dir() -> None:
    with changing_dir(assets_path):
        with patch.object(uvicorn, "run") as mock_run:
            result = runner.invoke(
                app,
                [
                    "dev",
                    "single_file_app.py",
                    "--reload-dir",
                    "src",
                    "--reload-dir",
                    "lib",
                ],
            )
            assert result.exit_code == 0, result.output
            assert mock_run.called
            assert mock_run.call_args
            # Paths are resolved to absolute paths
            reload_dirs = mock_run.call_args.kwargs["reload_dirs"]
            assert len(reload_dirs) == 2
            assert reload_dirs[0] == str((assets_path / "src").resolve())
            assert reload_dirs[1] == str((assets_path / "lib").resolve())


def test_dev_with_import_string() -> None:
    with changing_dir(assets_path):
        with patch.object(uvicorn, "run") as mock_run:
            result = runner.invoke(app, ["dev", "--entrypoint", "single_file_app:api"])
            assert result.exit_code == 0, result.output
            assert mock_run.called
            assert mock_run.call_args
            assert mock_run.call_args.kwargs == {
                "app": "single_file_app:api",
                "forwarded_allow_ips": None,
                "host": "127.0.0.1",
                "port": 8000,
                "reload": True,
                "reload_dirs": None,
                "workers": None,
                "root_path": "",
                "proxy_headers": True,
                "log_config": get_uvicorn_log_config(),
            }
        assert "Using import string: single_file_app:api" in result.output
        # an explicit entrypoint is not auto-discovery
        assert "(auto-discovered" not in result.output
        assert "You can configure an entrypoint in pyproject.toml" not in result.output


def test_run_with_import_string() -> None:
    with changing_dir(assets_path):
        with patch.object(uvicorn, "run") as mock_run:
            result = runner.invoke(app, ["run", "--entrypoint", "single_file_app:app"])
            assert result.exit_code == 0, result.output
            assert mock_run.called
            assert mock_run.call_args
            assert mock_run.call_args.kwargs == {
                "app": "single_file_app:app",
                "forwarded_allow_ips": None,
                "host": "0.0.0.0",
                "port": 8000,
                "reload": False,
                "reload_dirs": None,
                "workers": None,
                "root_path": "",
                "proxy_headers": True,
                "log_config": get_uvicorn_log_config(),
            }
        assert "Using import string: single_file_app:app" in result.output
        assert "(auto-discovered" not in result.output
        assert "You can configure an entrypoint in pyproject.toml" not in result.output


def test_script() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "coverage", "run", "-m", "fastapi_cli", "--help"],
        capture_output=True,
        encoding="utf-8",
    )
    assert "Usage" in result.stdout
