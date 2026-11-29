from __future__ import annotations

import os
import re
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException, Response, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from src.models.project import Project, ProjectCreate, SimulationRequest, now_iso
from src.core.simulator import command_catalog, simulate
from src.core.mcstructure import import_structure, StructureError, MAX_STRUCTURE_BYTES
from src.utils.paths import APP_DATA, UI_DIST
from src.utils.system_info import detect_environment
from src.services.preload import preloader

app = FastAPI(title="TickLab 指令仿真工作台", version="0.2.2", docs_url=None, redoc_url=None, openapi_url=None)
_storage_lock = threading.RLock()


def storage_dir():
    path = Path(os.environ.get("TICKLAB_DATA_DIR", str(APP_DATA / "projects")))
    path.mkdir(parents=True, exist_ok=True)
    return path


def project_path(project_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", project_id):
        raise HTTPException(422, "工程 ID 无效")
    return storage_dir() / f"{project_id}.json"


def read_project(project_id):
    path = project_path(project_id)
    if not path.is_file():
        raise HTTPException(404, "工程不存在")
    try:
        return Project.model_validate_json(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        raise HTTPException(500, f"工程文件损坏或不可读：{path}") from None


def write_project(project: Project):
    path = project_path(project.id)
    temporary = path.with_suffix(".tmp")
    try:
        temporary.write_text(project.model_dump_json(indent=2), encoding="utf-8")
        temporary.replace(path)
    except OSError:
        raise HTTPException(500, "工程无法保存，请检查数据目录权限与磁盘空间") from None
    return project


@app.get("/api/health")
def health():
    return {"status": "ok", "mode": "estimated", "version": "0.2.2", "available_backends": ["estimated"], "execution": "local"}


@app.get("/api/projects", response_model=list[Project])
def list_projects():
    projects = []
    with _storage_lock:
        for path in storage_dir().glob("*.json"):
            try:
                projects.append(Project.model_validate_json(path.read_text(encoding="utf-8")))
            except (ValueError, OSError):
                # A broken document must not hide otherwise usable projects.
                continue
    return sorted(projects, key=lambda project: project.updated_at, reverse=True)


@app.post("/api/projects", response_model=Project, status_code=201)
def create_project(body: ProjectCreate):
    try:
        project = Project(**body.model_dump())
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    with _storage_lock:
        return write_project(project)


@app.get("/api/project-summaries")
def project_summaries():
    # Startup needs list rows only. Full scenes are fetched when opened, so
    # parsing large NBT/resources in the browser cannot stall the splash.
    return [{"id": project.id, "name": project.name, "updated_at": project.updated_at,
             "environment": {"version": project.environment.version}}
            for project in list_projects()]


@app.get("/api/projects/{project_id}", response_model=Project)
def get_project(project_id: str):
    with _storage_lock:
        return read_project(project_id)


@app.put("/api/projects/{project_id}", response_model=Project)
def update_project(project_id: str, project: Project):
    if project.id != project_id:
        raise HTTPException(422, "路径 ID 与工程内容 ID 不一致")
    with _storage_lock:
        old = read_project(project_id)
        project.created_at = old.created_at
        project.updated_at = now_iso()
        return write_project(project)


@app.delete("/api/projects/{project_id}", status_code=204)
def delete_project(project_id: str):
    with _storage_lock:
        path = project_path(project_id)
        if not path.is_file():
            raise HTTPException(404, "工程不存在")
        try:
            path.unlink()
        except OSError:
            raise HTTPException(500, "无法删除工程文件") from None
    return Response(status_code=204)


@app.get("/api/commands")
def commands(compact: bool = False):
    if compact:
        try: return Response(preloader.commands(), media_type="application/json")
        except RuntimeError as error: raise HTTPException(503, str(error)) from None
    return command_catalog()


@app.get("/api/preload")
def preload(retry: bool = False):
    preloader.start(retry=retry)
    return preloader.status()


@app.post("/api/simulate")
def run_simulation(body: SimulationRequest):
    try:
        # Legacy clients may still submit backend=native. Execution is local
        # for both values; application requests never launch WSL or the ELF.
        return simulate(body)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    except (OSError, RuntimeError, TimeoutError) as error:
        raise HTTPException(503, str(error)) from None


@app.get("/api/environment")
def environment_info():
    return detect_environment()


@app.post("/api/structures/import")
async def import_mcstructure(request: Request, filename: str = "structure.mcstructure"):
    if not filename.lower().endswith(".mcstructure"):
        raise HTTPException(422, "请选择 .mcstructure 原版结构文件")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_STRUCTURE_BYTES:
            raise HTTPException(413, "结构文件不能超过 64 MiB")
        data.extend(chunk)
    try:
        return await run_in_threadpool(import_structure, bytes(data), filename[:200])
    except StructureError as error:
        raise HTTPException(422, str(error)) from None


@app.get("/api/native/status")
def native_status():
    return {"mode": "local", "ready": False, "enabled": False}


@app.post("/api/native/start")
@app.post("/api/native/execute")
def native_disabled():
    raise HTTPException(409, "已使用本地指令算法；运行时不启动 WSL 或原版核心")


@app.post("/api/native/stop")
def native_stop():
    return {"mode": "local", "ready": False}


@app.get("/{path:path}", include_in_schema=False)
def frontend(path: str):
    if path == "api" or path.startswith("api/"):
        raise HTTPException(404, "API endpoint not found")
    requested = (UI_DIST / path).resolve()
    if not requested.is_relative_to(UI_DIST.resolve()):
        raise HTTPException(404, "File not found")
    if requested.is_file():
        return FileResponse(requested)
    index = UI_DIST / "index.html"
    if path.startswith("assets/") or not index.is_file():
        raise HTTPException(404, "Asset not found")
    return FileResponse(index)
