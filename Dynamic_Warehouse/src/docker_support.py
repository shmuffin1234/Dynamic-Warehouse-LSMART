"""Docker discovery and bind mounts shared by the warehouse launchers."""
import csv
import io
import os
import shutil
from pathlib import Path


def docker_executable():
    if os.environ.get("LSMART_DOCKER"):
        return os.environ["LSMART_DOCKER"]
    executable = shutil.which("docker")
    if executable:
        return executable
    if os.name == "nt":
        locations = (
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/DockerDesktop/resources/bin/docker.exe",
            Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Docker/Docker/resources/bin/docker.exe",
        )
        for location in locations:
            if location.is_file():
                return str(location)
    raise RuntimeError("Docker was not found. Start Docker Desktop or install Docker.")


def bind_mount(path, target, read_only=False):
    mount = io.StringIO()
    values = ["type=bind", f"source={path.resolve()}", f"target={target}"]
    if read_only:
        values.append("readonly")
    csv.writer(mount, lineterminator="").writerow(values)
    return mount.getvalue()
