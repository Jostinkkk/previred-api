from pathlib import Path

from .. import config
from .base import ErrorLogin, ErrorRobot, RobotBase


def crear_robot(rut: str, clave: str, carpeta: Path, rut_empresa: str | None = None) -> RobotBase:
    if config.ROBOT_MODE == "previred":
        from .previred import RobotPrevired
        return RobotPrevired(rut, clave, carpeta, rut_empresa)
    from .fake import RobotFake
    return RobotFake(rut, clave, carpeta, rut_empresa)


__all__ = ["crear_robot", "ErrorLogin", "ErrorRobot", "RobotBase"]
