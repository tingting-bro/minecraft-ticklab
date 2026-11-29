"""Exercise the actual desktop and HTTP API from the frozen release."""
import base64
import json
import logging
import re
import sys
import threading
import struct
import time
import traceback
import urllib.request
from pathlib import Path

LOGGER = logging.getLogger("ticklab.release_check")


class ReleaseCheck:
    def __init__(self, path):
        self.path = Path(path)
        self.result = {"ok": False, "frozen": bool(getattr(sys, "frozen", False)), "checks": {}}

    def fail(self, error):
        self.result.update(ok=False, error=str(error), traceback=traceback.format_exc())
        self.write()

    def write(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.result, ensure_ascii=False, indent=2), encoding="utf-8")

    def require(self, name, condition, details=True):
        self.result["checks"][name] = details if condition else False
        if not condition:
            raise RuntimeError("发布验证失败：" + name)

    def wait(self, window, script, timeout=45):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if window.evaluate_js(script):
                return
            time.sleep(0.15)
        raise RuntimeError("桌面页面等待超时：" + script)

    def evaluate_async(self, window, script, timeout=45):
        done, values = threading.Event(), []
        def receive(value):
            values.append(value)
            done.set()
        window.evaluate_js(script, callback=receive)
        if not done.wait(timeout):
            raise RuntimeError("桌面交互验证超时")
        value = values[0]
        if isinstance(value, dict) and value.get("error"):
            raise RuntimeError(value["error"])
        return value

    def check_large_scene(self, window, request):
        project = request("/api/projects", {
            "name": "发布验证·一万方块与重叠实体",
            "viewport": {"x": 100, "y": 100, "zoom": 1},
            "blocks": [{"id": f"large-{i}", "type": "impulse" if i == 0 else "chain",
                        "x": i % 100, "z": i // 100, "facing": "east", "command": "say test"} for i in range(10000)],
            "entities": [{"id": f"overlap-{i}", "entity_type": "armor_stand", "x": .5, "z": .5, "y": 64 + i} for i in range(2)]
                        + [{"id": "offscreen", "entity_type": "pig", "x": 100000, "z": 100000}],
        })
        window.evaluate_js("document.querySelector('.return-project').click()")
        self.wait(window, "Boolean(document.querySelector('[aria-label=\"刷新工程\"]'))")
        window.evaluate_js("document.querySelector('[aria-label=\"刷新工程\"]').click()")
        self.wait(window, "document.querySelector('.project-row-name')?.textContent.includes('一万方块')")
        window.evaluate_js("document.querySelector('.project-list-row button').click()")
        self.wait(window, "Boolean(document.querySelector('[data-scene-id=\"large-0\"]'))")
        result = self.evaluate_async(window, r"""(async () => {
          const frame = () => new Promise(requestAnimationFrame);
          const settle = async () => { await frame(); await frame(); await frame(); };
          const check = (ok, message) => { if (!ok) throw Error(message); };
          const canvas = document.querySelector('.canvas');
          const rect = canvas.getBoundingClientRect();
          const pointer = (type, target, x, y, button = 0) => target.dispatchEvent(new PointerEvent(type,
            { bubbles: true, cancelable: true, pointerId: 1, pointerType: 'mouse', clientX: rect.left + x, clientY: rect.top + y,
              button, buttons: type === 'pointerup' ? 0 : button === 2 ? 2 : 1 }));
          const click = async (target, x, y) => { pointer('pointerdown', target, x, y); pointer('pointerup', window, x, y); await settle(); };
          await settle();
          const mounted = document.querySelectorAll('.canvas-block').length;
          check(mounted > 0 && mounted < 1000, '大场景方块视野裁剪失败');
          check(document.querySelectorAll('.canvas-actor').length === 2, '屏外实体仍被渲染');
          const block = document.querySelector('[data-scene-id="large-0"]');
          await click(block, 130, 130);
          check(document.querySelector('.canvas-stack select')?.options.length === 3, '同格对象选择入口缺失');
          Array.from(document.querySelectorAll('.compact-palette-item')).find(b => b.textContent.trim() === '实体').click();
          await settle();
          await click(document.querySelector('.actor-token'), 130, 130);
          await click(document.querySelector('.actor-token'), 130, 130);
          check(document.querySelector('.canvas-stack select')?.options.length === 5, '无法在已有实体上连续放置实体');
          document.querySelector('.placement-hint button').click(); await settle();
          const picker = document.querySelector('.canvas-stack select');
          picker.value = 'large-0'; picker.dispatchEvent(new Event('change', { bubbles: true })); await settle();
          check(document.querySelector('[data-scene-id="large-0"]').classList.contains('selected'), '无法选择实体下方的命令方块');
          pointer('pointerdown', block, 130, 130);
          await new Promise(resolve => setTimeout(resolve, 360));
          check(document.querySelector('.scene-selection-box'), '对象上长按未进入框选');
          pointer('pointermove', window, 310, 310); await settle();
          pointer('pointerup', window, 310, 310); await settle();
          check(document.querySelectorAll('.canvas-block.selected').length >= 9, '长按框选范围不正确');
          pointer('pointerdown', canvas, 20, 50);
          pointer('pointermove', window, 250, 250); await settle();
          check(document.querySelector('.scene-selection-box'), '左键空白拖动未框选');
          pointer('pointerup', window, 250, 250); await settle();
          check(document.querySelectorAll('.canvas-block.selected').length >= 4, '左键框选未选择对象');
          const before = document.querySelector('.canvas-world').style.transform;
          pointer('pointerdown', block, 130, 130, 2);
          pointer('pointermove', window, 220, 190, 2); await settle();
          pointer('pointerup', window, 220, 190, 2); await settle();
          check(document.querySelector('.canvas-world').style.transform !== before, '右键拖动没有平移画布');
          check(!document.querySelector('.context-menu'), '右键拖动误开菜单');
          // Profile actual animation frames while panning the dense overview.
          for (let i = 0; i < 12; i++) { canvas.dispatchEvent(new WheelEvent('wheel', {bubbles:true, cancelable:true, deltaY:100, clientX:rect.left+130, clientY:rect.top+130})); await frame(); }
          await settle();
          check(document.querySelectorAll('.canvas-block').length === 0, '缩略视图仍挂载所有方块 DOM');
          const matrix = new DOMMatrix(getComputedStyle(document.querySelector('.canvas-world')).transform);
          const x = matrix.e + 4.5 * 60 * matrix.a, y = matrix.f + 4.5 * 60 * matrix.a;
          await click(canvas, x, y);
          canvas.dispatchEvent(new MouseEvent('dblclick', {bubbles:true, clientX:rect.left+x, clientY:rect.top+y}));
          await settle();
          check(document.querySelector('[role="dialog"]'), '缩略方块无法命中与编辑');
          document.querySelector('[aria-label="关闭编辑"]').click(); await settle();
          pointer('pointerdown', canvas, 320, 320, 2);
          const frames = []; let last = await frame();
          for (let i = 0; i < 45; i++) {
            pointer('pointermove', window, 320 + i * 2, 320 + i, 2);
            const time = await frame(); frames.push(time - last); last = time;
          }
          pointer('pointerup', window, 408, 364, 2); await settle();
          const allPixels = document.querySelector('.canvas-drawing').getContext('2d').getImageData(0,0,document.querySelector('.canvas-drawing').width,document.querySelector('.canvas-drawing').height).data;
          check(allPixels.some((value, index) => index % 4 === 3 && value > 0), 'Canvas 场景没有绘制内容');
          frames.sort((a,b) => a-b);
          check(await window.ticklabDesktop.prepareClose(), '大场景编辑保存失败');
          return { blocks: 10000, detailed_dom_blocks: mounted, overview_dom_blocks: document.querySelectorAll('.canvas-block').length,
            overlapping_objects: 5, median_frame_ms: frames[Math.floor(frames.length/2)], p95_frame_ms: frames[Math.floor(frames.length*.95)] };
        })().catch(error => ({error: String(error.stack || error)}))""", timeout=60)
        loaded = request("/api/projects/" + project["id"])
        self.require("large_scene_desktop", len(loaded["blocks"]) == 10000 and len(loaded["entities"]) == 5, result)
        self.require("overlap_coordinates_preserved", all((e["x"], e["z"]) == (.5, .5) for e in loaded["entities"] if e["id"] != "offscreen"))
        self.check_structure_import(window, request, project["id"])

    def check_execution_scope(self, window, request):
        request("/api/projects", {"name": "发布验证·全部与多选入口", "viewport": {"x": 100, "y": 100, "zoom": 1}, "blocks": [
            {"id": "scope-pulse", "x": 0, "command": "say pulse", "always_active": False},
            {"id": "scope-chain", "x": 1, "type": "chain", "command": "say chain"},
            {"id": "scope-repeat", "x": 3, "type": "repeat", "command": "say repeat", "always_active": False},
            {"id": "scope-other", "x": 6, "command": "say other"},
            {"id": "scope-isolated", "x": 8, "type": "chain", "command": "say isolated"},
        ]})
        window.evaluate_js("document.querySelector('.return-project').click()")
        self.wait(window, "Boolean(document.querySelector('[aria-label=\"刷新工程\"]'))")
        window.evaluate_js("document.querySelector('[aria-label=\"刷新工程\"]').click()")
        self.wait(window, "document.querySelector('.project-row-name')?.textContent.includes('全部与多选入口')")
        window.evaluate_js("document.querySelector('.project-list-row button').click()")
        self.wait(window, "Boolean(document.querySelector('[data-scene-id=\"scope-pulse\"]'))")
        result = self.evaluate_async(window, r"""(async () => {
          const original = window.fetch, requests = [], responses = [];
          const frame = () => new Promise(requestAnimationFrame);
          const settle = async () => { await frame(); await frame(); };
          const check = (value, message) => { if (!value) throw Error(message); };
          window.fetch = async (...args) => {
            const response = await original(...args);
            if (args[0] === '/api/simulate') { requests.push(JSON.parse(args[1].body)); responses.push(await response.clone().json()); }
            return response;
          };
          const button = () => document.querySelector('.compact-workspace-header .btn.primary');
          const clickBlock = async (id, ctrlKey = false) => {
            const node = document.querySelector(`[data-scene-id="${id}"]`), r = node.getBoundingClientRect();
            const event = {bubbles:true, cancelable:true, pointerId:1, button:0, buttons:1, ctrlKey, clientX:r.left+r.width/2, clientY:r.top+r.height/2};
            node.dispatchEvent(new PointerEvent('pointerdown', event)); window.dispatchEvent(new PointerEvent('pointerup', {...event, buttons:0})); await settle();
          };
          const execute = async index => {
            const input = document.querySelector('.run-dialog input[type=number]'); input.value = '3'; input.dispatchEvent(new Event('input',{bubbles:true}));
            document.querySelector('.run-dialog .btn.primary').click();
            const deadline = Date.now()+20000;
            while (responses.length <= index || document.querySelector('.running-overlay')) { if (Date.now()>deadline) throw Error('入口执行等待超时'); await new Promise(r=>setTimeout(r,30)); }
            await settle();
          };
          try {
            button().click(); await settle();
            check(document.querySelector('.run-dialog input[disabled]').value.includes('工程全部'), '默认执行范围错误');
            await execute(0);
            check(requests[0].trigger_ids.length===3 && responses[0].summary.successful===6, '默认未触发全部脉冲与循环入口');
            await clickBlock('scope-pulse'); await clickBlock('scope-repeat', true);
            button().click(); await settle();
            check(document.querySelector('.run-dialog input[disabled]').value.includes('所选'), '多选执行范围错误');
            await execute(1);
            check(requests[1].trigger_ids.join(',')==='scope-pulse,scope-repeat' && responses[1].summary.successful===5, '多选没有限制到所选入口');
            check(responses[1].blocks.find(b=>b.block_id==='scope-other').executions===0, '未选入口被误执行');
            await clickBlock('scope-pulse'); button().click(); await settle();
            check(document.querySelector('.run-dialog input[disabled]').value.includes('工程全部'), '单选误限制了默认执行范围');
            document.querySelector('[aria-label="关闭配置"]').click(); await settle();
            await clickBlock('scope-chain'); await clickBlock('scope-isolated', true);
            button().click(); await settle();
            check(!document.querySelector('.run-dialog') && requests.length===2, '只选连锁方块时错误执行全部入口');
            return {all_roots: requests[0].trigger_ids, selected_roots: requests[1].trigger_ids, all_successful:6, selected_successful:5, chain_only_blocked:true};
          } finally { window.fetch = original; }
        })().catch(error=>({error:String(error.stack||error)}))""")
        self.require("execution_scope_desktop", bool(result), result)

    def check_structure_import(self, window, request, project_id):
        # A vanilla little-endian NBT chain, independent of user-supplied files.
        count = 4096
        def text(value):
            raw = value.encode("utf-8")
            return struct.pack("<H", len(raw)) + raw
        def tag(kind, name, value):
            return bytes([kind]) + text(name) + value
        def compound(*values):
            return b"".join(values) + b"\0"
        states = compound(tag(3, "facing_direction", struct.pack("<i", 5)))
        palette = b"".join(compound(tag(8, "name", text("minecraft:" + name)), tag(10, "states", states))
                           for name in ("command_block", "chain_command_block"))
        positions = compound(*(tag(10, str(i), compound(tag(10, "block_entity_data", compound(
            tag(8, "Command", text("say imported")), tag(1, "auto", b"\1"))))) for i in range(count)))
        layer = struct.pack("<i", count) + struct.pack("<" + "i" * count, 0, *([1] * (count - 1)))
        empty = struct.pack("<i", count) + struct.pack("<i", -1) * count
        root = compound(tag(3, "format_version", struct.pack("<i", 1)),
            tag(9, "size", b"\3" + struct.pack("<iiii", 3, count, 1, 1)),
            tag(9, "structure_world_origin", b"\3" + struct.pack("<iiii", 3, 0, 64, 0)),
            tag(10, "structure", compound(tag(9, "block_indices", b"\11" + struct.pack("<i", 2) + b"\3" + layer + b"\3" + empty),
                tag(10, "palette", compound(tag(10, "default", compound(
                    tag(9, "block_palette", b"\12" + struct.pack("<i", 2) + palette), tag(10, "block_position_data", positions))))))))
        encoded = base64.b64encode(b"\12\0\0" + root).decode("ascii")
        window.evaluate_js("const raw = Uint8Array.from(atob(" + json.dumps(encoded) + "), c => c.charCodeAt(0)); "
            "const transfer = new DataTransfer(); transfer.items.add(new File([raw], '发布验证4096.mcstructure')); "
            "const input = document.querySelector('input[accept=\".mcstructure\"]'); input.files = transfer.files; "
            "input.dispatchEvent(new Event('change', {bubbles:true}))")
        self.wait(window, "Boolean(document.querySelector('.structure-import-overlay'))")
        self.wait(window, "!document.querySelector('.structure-import-overlay')", timeout=60)
        self.wait(window, "document.body.innerText.includes('已导入 4096 个命令方块')")
        self.require("structure_import_animation", window.evaluate_js("document.body.innerText.includes('已导入 4096 个命令方块')"))
        self.require("structure_import_saved", self.evaluate_async(window, "window.ticklabDesktop.prepareClose()"))
        saved = request("/api/projects/" + project_id)
        imported = [block for block in saved["blocks"] if block.get("structure_source")]
        self.require("large_structure_desktop", len(saved["blocks"]) == 14096 and len(imported) == count and sum(bool(b["structure_source"]["next_id"]) for b in imported) == count - 1,
                     {"blocks": len(saved["blocks"]), "imported": len(imported), "connections": sum(bool(b["structure_source"]["next_id"]) for b in imported)})

    def run(self, window, url, closer):
        try:
            self.result["port"] = int(url.rsplit(":", 1)[1])
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

            def request(path, body=None, method=None):
                headers = {"Content-Type": "application/json"} if body is not None else {}
                data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
                with opener.open(urllib.request.Request(url + path, data=data, headers=headers, method=method), timeout=30) as response:
                    content = response.read()
                    return json.loads(content) if "application/json" in response.headers.get("Content-Type", "") else content.decode("utf-8")

            self.require("health", request("/api/health")["status"] == "ok")
            html = request("/")
            assets = re.findall(r'(?:src|href)="(/assets/[^\"]+)"', html)
            self.require("frontend_assets", bool(assets) and all(request(asset) for asset in assets), assets)
            catalog = request("/api/commands?compact=true")
            self.require("command_catalog", len(catalog["commands"]) >= 116, len(catalog["commands"]))
            self.require("environment", request("/api/environment")["suggested"]["cpu_cores"] >= 1)
            self.require("webview_loaded", window.events.loaded.wait(30))
            self.wait(window, "Boolean(window.ticklabDesktop && document.querySelector('.boot-root.is-revealed:not(.is-loading)'))")
            self.require("vue_and_completion_worker", True)
            self.require("native_bridge", window.evaluate_js("typeof window.pywebview?.api?.export_json === 'function'"))

            commands = [
                "/execute as @a at @s run playsound note.harp @s ^0^^ 0.29 0.6 0.29",
                "setblock ~~~ stone", "testforblock ~-1~~ stone", "particle minecraft:basic_flame_particle ^0^^",
            ]
            project = request("/api/projects", {
                "name": "发布验证·中文工程", "entities": [{"id": "players", "kind": "player", "entity_type": "player", "name": "Alex"}],
                "blocks": [{"id": f"check-{i}", "type": "impulse" if i == 0 else "chain", "x": i, "z": 0, "command": command}
                           for i, command in enumerate(commands)],
            })
            project["name"] += "·已保存"
            request("/api/projects/" + project["id"], project, "PUT")
            loaded = request("/api/projects/" + project["id"])
            self.require("project_save_reload", loaded["name"] == project["name"] and loaded["blocks"] == project["blocks"])
            result = request("/api/simulate", {"project": loaded, "ticks": 2})
            self.require("command_execution", result["complete"] and result["summary"]["successful"] == 4, result["summary"])
            sound = result["runtime_state"]["actors"][0]["nbt"]["client"]["sounds"][0]
            self.require("reported_playsound", sound["position"] == ["^0", "^", "^"] and [sound[k] for k in ("volume", "pitch", "minimumVolume")] == [0.29, 0.6, 0.29], sound)

            window.evaluate_js("document.querySelector('[aria-label=\"刷新工程\"]').click()")
            self.wait(window, "Boolean(document.querySelector('.project-list-row button'))")
            window.evaluate_js("document.querySelector('.project-list-row button').click()")
            self.wait(window, "Boolean(document.querySelector('.in-workspace'))")
            self.require("open_project_ui", window.evaluate_js("document.querySelector('.compact-workspace-header h1').textContent").startswith("发布验证"))
            window.evaluate_js("document.querySelector('.compact-workspace-header .btn.primary').click()")
            self.wait(window, "Array.from(document.querySelectorAll('button')).some(b => b.textContent.trim() === '开始执行')")
            window.evaluate_js("const input = document.querySelector('[aria-label=\"配置执行\"] input[type=number]'); input.value = '6001'; input.dispatchEvent(new Event('input', {bubbles:true}))")
            window.evaluate_js("Array.from(document.querySelectorAll('button')).find(b => b.textContent.trim() === '开始执行').click()")
            self.wait(window, "Array.from(document.querySelectorAll('button')).some(b => b.textContent.trim() === '查看结果' && !b.disabled)")
            self.require("execute_from_ui", window.evaluate_js("document.body.innerText.includes('4 次执行') && document.body.innerText.includes('0 次失败')"))
            self.check_execution_scope(window, request)
            self.check_large_scene(window, request)
            self.result["ok"] = True
            self.write()
            LOGGER.info("Frozen desktop release verification passed")
        except Exception as error:
            LOGGER.exception("Release verification failed")
            self.fail(error)
            closer.allow_close = True
        finally:
            window.destroy()
