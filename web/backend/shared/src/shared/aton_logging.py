from podbug.logging_manager import LoggingManager
from pathlib import Path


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
