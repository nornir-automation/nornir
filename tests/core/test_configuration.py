import os
from pathlib import Path

from nornir.core.configuration import Config

dir_path = Path(__file__).resolve().parent / "test_configuration"


DEFAULT_LOG_FORMAT = "%(asctime)s - %(name)12s - %(levelname)8s - %(funcName)10s() - %(message)s"


class Test:
    def test_config_defaults(self) -> None:
        c = Config()
        assert c.dict() == {
            "core": {"raise_on_error": False},
            "runner": {"options": {}, "plugin": "threaded"},
            "inventory": {
                "plugin": "SimpleInventory",
                "options": {},
                "transform_function": "",
                "transform_function_options": {},
            },
            "ssh": {"config_file": str(Path("~/.ssh/config").expanduser())},
            "logging": {
                "enabled": True,
                "level": "INFO",
                "log_file": "nornir.log",
                "format": DEFAULT_LOG_FORMAT,
                "to_console": False,
                "loggers": ["nornir"],
            },
            "user_defined": {},
        }

    def test_config_from_dict_defaults(self) -> None:
        c = Config.from_dict()
        assert c.dict() == {
            "core": {"raise_on_error": False},
            "runner": {"options": {}, "plugin": "threaded"},
            "inventory": {
                "plugin": "SimpleInventory",
                "options": {},
                "transform_function": "",
                "transform_function_options": {},
            },
            "ssh": {"config_file": str(Path("~/.ssh/config").expanduser())},
            "logging": {
                "enabled": True,
                "level": "INFO",
                "log_file": "nornir.log",
                "format": DEFAULT_LOG_FORMAT,
                "to_console": False,
                "loggers": ["nornir"],
            },
            "user_defined": {},
        }

    def test_config_basic(self) -> None:
        c = Config.from_dict(
            inventory={"plugin": "an-inventory"},
            runner={"plugin": "serial", "options": {"a": 1, "b": 2}},
            logging={"log_file": ""},
            user_defined={"my_opt": True},
        )
        assert c.dict() == {
            "inventory": {
                "plugin": "an-inventory",
                "options": {},
                "transform_function": "",
                "transform_function_options": {},
            },
            "runner": {"options": {"a": 1, "b": 2}, "plugin": "serial"},
            "ssh": {"config_file": str(Path("~/.ssh/config").expanduser())},
            "logging": {
                "enabled": True,
                "level": "INFO",
                "log_file": "",
                "format": DEFAULT_LOG_FORMAT,
                "to_console": False,
                "loggers": ["nornir"],
            },
            "core": {"raise_on_error": False},
            "user_defined": {"my_opt": True},
        }

    def test_configuration_file_override_argument(self) -> None:
        config = Config.from_file(
            str(dir_path / "config.yaml"),
            core={"raise_on_error": True},
        )
        assert config.core.raise_on_error

    def test_configuration_file_override_env(self) -> None:
        os.environ["NORNIR_CORE_RAISE_ON_ERROR"] = "1"
        os.environ["NORNIR_SSH_CONFIG_FILE"] = "/user/ssh_config"
        config = Config.from_dict(inventory={"plugin": "an-inventory"})
        assert config.core.raise_on_error
        assert config.ssh.config_file == "/user/ssh_config"
        os.environ.pop("NORNIR_CORE_RAISE_ON_ERROR")
        os.environ.pop("NORNIR_SSH_CONFIG_FILE")

    def test_configuration_bool_env(self) -> None:
        os.environ["NORNIR_CORE_RAISE_ON_ERROR"] = "0"
        config = Config.from_dict(inventory={"plugin": "an-inventory"})
        assert not config.core.raise_on_error

    def test_get_user_defined_from_file(self) -> None:
        config = Config.from_file(str(dir_path / "config.yaml"))
        assert config.user_defined["asd"] == "qwe"

    def test_order_of_resolution_config_higher_than_env(self) -> None:
        os.environ["NORNIR_CORE_RAISE_ON_ERROR"] = "1"
        config = Config.from_file(str(dir_path / "config.yaml"))
        os.environ.pop("NORNIR_CORE_RAISE_ON_ERROR")
        assert config.core.raise_on_error is False

    def test_order_of_resolution_code_is_higher_than_env(self) -> None:
        os.environ["NORNIR_CORE_RAISE_ON_ERROR"] = "0"
        config = Config.from_file(str(dir_path / "config.yaml"), core={"raise_on_error": True})
        os.environ.pop("NORNIR_CORE_RAISE_ON_ERROR")
        assert config.core.raise_on_error is True

    def test_configuration_empty_file(self) -> None:
        config = Config.from_file(str(dir_path / "empty.yaml"))
        assert config.dict() == Config.from_dict().dict()

    def test_configuration_comment_only_file(self, tmp_path: Path) -> None:
        config_file = tmp_path / "comments.yaml"
        config_file.write_text("# comment only\n", encoding="utf-8")
        config = Config.from_file(str(config_file))
        assert config.dict() == Config.from_dict().dict()

    def test_configuration_null_sections(self, tmp_path: Path) -> None:
        config_file = tmp_path / "null_sections.yaml"
        config_file.write_text(
            "inventory:\nssh:\nlogging:\ncore:\nrunner:\nuser_defined:\n",
            encoding="utf-8",
        )
        config = Config.from_file(
            str(config_file),
            core={"raise_on_error": True},
            user_defined={"my_opt": True},
        )
        assert (
            config.dict()
            == Config.from_dict(
                core={"raise_on_error": True},
                user_defined={"my_opt": True},
            ).dict()
        )
