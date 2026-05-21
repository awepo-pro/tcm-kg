import logging
import logging.config
import json
from pathlib import Path
from typing import Optional, Any, Union
from pathlib import Path



class LoggingManager:
    DEFAULT_CONFIG = {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "detailed": {
                "format": "%(asctime)s - %(name)s - %(levelname)s - %(filename)s:%(lineno)d - %(message)s",
                "datefmt": "%Y-%m-%d %H:%M:%S"
            },
        },
        "handlers": {
            "console": {
                "class": "logging.StreamHandler",
                "level": "INFO",
                "formatter": "detailed",
                "stream": "ext://sys.stdout"
            },
        },
        "root": {
            "level": "INFO",
            "handlers": ["console"]
        }
    }
        
    def __init__(self, config_file: Optional[str] = None, config_dict: Optional[dict[str, Any]] = None):
        self.config_file = config_file
        self.config_dict = config_dict
        self._current_config = None
        self._is_configured = False

        if not config_file and not config_dict:
            return

        self.build()

    def save_config(self, config: Optional[dict[str, Any]] = None, filename: str = "logging_config.json") -> Path:
        if config is None:
            config = self.DEFAULT_CONFIG
            
        config_path = Path(filename)
        config_path.parent.mkdir(parents=True, exist_ok=True)
        
        with open(config_path, 'w') as f:
            json.dump(config, f, indent=4)
            
        print(f"Logging configuration saved to: {config_path}")
        return config_path

    def load_config(self, filename: str = "logging_config.json") -> dict[str, Any]:
        config_path = Path(filename)
        
        if not config_path.exists():
            print(f"Config file {filename} not found. Using default configuration.")
            return self.DEFAULT_CONFIG.copy()
        
        with open(config_path, 'r') as f:
            config = json.load(f)
        
        return config

    def _build_log_directories(self, config: dict[str, Any]) -> None:
        for handler_name, handler_config in config.get("handlers", {}).items():
            if "filename" in handler_config:
                log_path = Path(handler_config["filename"])
                log_path.parent.mkdir(parents=True, exist_ok=True)

    def build(self, config_file: Optional[str] = None, config_dict: Optional[dict[str, Any]] = None):
        # Determine which config to use
        if config_dict:
            config = config_dict
        elif config_file:
            config = self.load_config(config_file)
        elif self.config_dict:
            config = self.config_dict
        elif self.config_file:
            config = self.load_config(self.config_file)
        else:
            config = self.DEFAULT_CONFIG.copy()
        
        # Store current config
        self._current_config = config
        
        # Ensure log directories exist
        self._build_log_directories(config)
        
        # Configure logging
        logging.config.dictConfig(config)
        self._is_configured = True

        return self

    def get_logger(self, name: Optional[str] = None) -> logging.Logger:
        if not self._is_configured:
            self.build()
            
        return logging.getLogger(name)

    def set_level(self, level: Union[str, int], name: Optional[str] = None) -> None:
        """Set the level for a specific logger or the root logger if name is None."""
        logger = self.get_logger(name)
        logger.setLevel(level)
        
        # Also update internal config if it exists
        if self._current_config:
            if name is None:
                self._current_config.setdefault("root", {})["level"] = level
            else:
                self._current_config.setdefault("loggers", {}).setdefault(name, {})["level"] = level

    def capture_external_logger(self, name: str, level: Union[str, int] = "INFO") -> None:
        """Configure an external logger (like 'openai' or 'urllib3') to use our handlers."""

        # pass handlers=[] to guarantee only propagate to root; Otherwise same msg appear twice
        self.add_logger(name, level=level, handlers=[], propagate=True)

    def is_configured(self) -> bool:
        return self._is_configured

    def add_logger(self, name: str, level: Union[str, int] = "INFO", handlers: Optional[list] = None, propagate: bool = False) -> None:
    
        if not self._current_config:
            self._current_config = self.DEFAULT_CONFIG.copy()
        
        if "loggers" not in self._current_config:
            self._current_config["loggers"] = {}
        
        if handlers is None:
            handlers = ["console", "file"]
            
        self._current_config["loggers"][name] = {
            "level": level,
            "handlers": handlers,
            "propagate": propagate
        }
        
        # Re-configure logging if already set up
        if self._is_configured:
            logging.config.dictConfig(self._current_config)

    def add_handler(self, name: str, handler_class: str, level: Union[str, int] = "INFO", formatter: str = "standard", **kwargs) -> None:
        if not self._current_config:
            self._current_config = self.DEFAULT_CONFIG.copy()
        
        if "handlers" not in self._current_config:
            self._current_config["handlers"] = {}
            
        handler_config = {
            "class": handler_class,
            "level": level,
            "formatter": formatter,
            **kwargs
        }
        
        self._current_config["handlers"][name] = handler_config
        
        # Ensure directories exist for file handlers
        if "filename" in handler_config:
            log_path = Path(handler_config["filename"])
            log_path.parent.mkdir(parents=True, exist_ok=True)
        
        # Re-configure logging if already set up
        if self._is_configured:
            logging.config.dictConfig(self._current_config)

    def reset(self) -> None:
        """Reset logging configuration to default."""
        self._current_config = None
        self._is_configured = False
        
        # Clear existing handlers
        root_logger = logging.getLogger()
        for handler in root_logger.handlers[:]:
            root_logger.removeHandler(handler)
            
        # Reset to default
        self.build()


log_manager = LoggingManager()

def log_run():
    logger = log_manager.get_logger(__name__)
    logger.info('running default setup')
    
    DEFAULT_CONFIG = {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "detailed": {
                "format": "%(asctime)s - %(name)s - %(levelname)s - %(filename)s:%(lineno)d - %(message)s",
                "datefmt": "%Y-%m-%d %H:%M:%S"
            },
        },
        "handlers": {
            "console": {
                "class": "logging.StreamHandler",
                "level": "INFO",
                "formatter": "detailed",
                "stream": "ext://sys.stdout"
            },
            "file": {
                "class": "logging.FileHandler",
                "level": "DEBUG",
                "formatter": "detailed",
                "filename": "logs/app.log",
                "mode": "a"
            },
        },
        "loggers": {
            "chat-service": {
                "level": "INFO",
                "handlers": ["console", "file"],
                "propagate": True
            },
            "graph-service": {
                "level": "INFO",
                "handlers": ["console", "file"],
                "propagate": True
            }

        },
        "root": {
            "level": "INFO",
            "handlers": ["console", "file"]
        }
    }
    
    log_filename = Path('./logging_config.json')

    if not log_manager._is_configured:
        if log_filename.exists():
            log_manager.load_config(log_filename)
        else:
            log_manager.build(config_dict=DEFAULT_CONFIG).save_config()
