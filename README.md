# TickLab

TickLab 是面向 Minecraft 基岩版的 Windows 命令方块仿真工作台。你可以在画布中编排命令方块、配置实体与计分板、导入 `.mcstructure` 结构，在本地执行指令并查看每个 Tick 的输出和 MSPT / TPS 估算。

界面使用 Vue 3，后端使用 Python、FastAPI 和 Uvicorn，桌面窗口通过 pywebview 嵌入 Edge WebView2。指令在 Python 内存世界中执行，日常运行无需 Minecraft 服务端、WSL 或 Node.js。

**性能结果是尚未校准的模型估算，不能作为真实服务器的性能实测。** 指令目录、补全覆盖与执行行为的实现程度不同；尚未实现或依赖原版服务的行为会在结果中标记。

## 功能

- 编辑脉冲、循环、连锁命令方块，配置条件、延迟、朝向及激活方式。
- 提供指令、选择器、坐标、资源 ID、计分目标与嵌套 `execute` 补全。
- 配置实体、玩家、计分板、函数及工程资源，查看指令输出与世界状态变化。
- 导入原版 `.mcstructure` 中的命令方块及连接，展开为二维画布。
- 查看 MSPT 曲线、执行统计，以及成功、失败和未实现状态。
- 自动保存本地工程，支持 JSON 导入和导出。

## 从源码启动

支持 **Windows 10 / 11 x64**。建议使用 **64 位 Python 3.12 和 Node.js 24（含 npm）**，并安装 .NET Framework 4.6.2 或更新版本、Microsoft Edge WebView2 Runtime。安装了 Edge 浏览器不一定代表已安装 WebView2 Runtime。

在 PowerShell 中执行：

```powershell
git clone https://github.com/tingting-bro/minecraft-ticklab.git
cd minecraft-ticklab

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

npm --prefix src/ui ci
npm --prefix src/ui run build

.\.venv\Scripts\python.exe main.py
```

命令直接使用虚拟环境中的 Python，无需修改 PowerShell 执行策略。首次安装依赖需要联网。前端构建成功后，`main.py` 会启动本地服务并打开桌面工作台。

需要调试时运行：

```powershell
.\.venv\Scripts\python.exe main.py --debug
```

修改 `src/ui/src/` 中的界面代码后，需要重新执行 `npm --prefix src/ui run build`，再重启应用。修改 Python 代码后重启应用即可。

## 构建 Windows 发布包

在满足上述系统要求的 Windows x64 电脑上，从仓库根目录执行：

```powershell
python build.py
```

`build.py` 会自动创建独立的 `build/venv` 环境，按 `requirements-build.txt` 安装固定版本的 Python 依赖，按 `package-lock.json` 安装前端依赖并构建界面，再用 PyInstaller 打包桌面程序。构建还会下载并检查 Microsoft WebView2 安装程序的数字签名。

打包后脚本会启动实际生成的桌面程序，检查界面加载、桌面桥接、工程保存与重载、指令执行、结构导入及本地服务退出。自检使用临时数据目录，不会写入日常工程。构建需要可打开桌面窗口的会话，首次构建需要联网。

当前版本为 `0.2.2`，成功后会生成：

```text
dist/
  TickLab-0.2.2-windows-x64/       可直接运行的程序目录
  TickLab-0.2.2-windows-x64.zip    用于分发的完整压缩包
  TickLab-0.2.2-windows-x64.zip.sha256
```

发布目录包含 `TickLab.exe`、`_internal/`、WebView2 安装程序、使用说明、示例工程、第三方依赖说明、自检结果和文件校验清单。将 ZIP 完整解压后双击 `TickLab.exe`；请保留主程序旁的 `_internal/`。使用发布包无需安装 Python 或 Node.js；缺少 WebView2 时运行随附的 `MicrosoftEdgeWebview2Setup.exe`，组件安装需要联网。

构建日志与自检结果位于 `build/release-desktop.log` 和 `build/release-check.json`。`src/services/release_check.py` 是构建流程所需的内置发布自检模块，随源码保留。

## 第一次使用

1. 启动应用并创建工程，也可以通过“导入工程”打开 `examples/python_commands.json`。
2. 在画布中放置命令方块，双击编辑指令；指令可以省略开头的 `/`。使用上下方向键选择补全，按 Tab 或 Enter 插入。
3. 根据指令需要添加实体、玩家或计分板，在“工程环境”中设置 CPU 参数、空载 MSPT、函数和资源。
4. 设置执行 Tick 数并点击“执行”。默认触发工程中的脉冲、循环入口；多选命令方块后仅触发所选范围的入口，连锁方块沿连接执行。也可右键执行入口。
5. 打开“查看结果”，检查指令输出、执行状态与 MSPT 曲线；需要交换工程时导出 JSON。

每次执行都会根据工程配置重建内存世界，上一轮执行产生的世界变化不会自动成为下一轮初始状态。新工程的默认空载 MSPT 为 `0 ms`；CPU 缓存参数指 **L3 三级缓存**，单位为 MB。

画布支持拖动对象、框选，以及右键或中键拖动平移。多个对象可以位于同一格，通过“此格对象”选择被遮挡的对象。关闭窗口时会提交编辑并保存工程。

### 导入结构

“导入结构”支持原版小端 NBT、`format_version=1` 的 `.mcstructure` 文件，文件上限为 64 MiB。导入会提取命令方块、指令、连接、条件与延迟等属性，追加到当前场景。

结构中的三维连接会展开为二维命令链。画布坐标用于排布；导入指令的执行上下文保留结构原始世界坐标，可在方块编辑窗口中查看和修改。结构中的普通方块、实体和红石电路不导入。

### 函数与资源

在“工程环境 → 函数与资源”中配置 JSON，例如：

```json
{
  "functions": {
    "demo": ["give @a stone 8", "say 完成"]
  }
}
```

保存后使用 `function demo` 执行。示例中的 `give @a` 需要工程内存在玩家。函数名称会出现在补全中，工程资源可以按类别和名称覆盖内置条目。

## 执行范围与性能含义

随附指令目录对应基岩版 `1.21.130.0 / 1.21.130-release`，包含 116 个主指令、9 个别名和 351 组重载。已有本地处理器覆盖 109 个主指令，但各处理器仍可能只实现部分语义，补全候选也不代表对应行为已经完整实现。

本地实现包括 `execute` 上下文、选择器、实体和物品状态、计分板、方块及结构操作、函数与调度，以及部分客户端状态记录。应用不模拟完整的物理、AI、红石、区块生成、客户端渲染或网络通信。

`script`、`gametest`、`dedicatedwsserver`、`rawrecord`、`achquery`、`statsquery`、`geteduserverinfo` 依赖尚未移植的引擎或服务能力；部分查询可读取工程显式配置的 `resources.service_data`，缺少所需数据时返回 `unsupported`。

MSPT 表示估算的单刻处理耗时；20 TPS 对应每刻 50 ms 的时间预算。CPU 频率、L3 缓存和校准系数会影响模型结果，模型尚未按真实硬件校准。未实现指令可能低估总耗时，应结合执行状态阅读曲线。

长运行最多保留最近 3000 条日志，超过 4000 Tick 时曲线按区间展示均值和峰值，汇总统计仍覆盖全部已执行 Tick。

## 数据保存位置

工程默认保存在 `%LOCALAPPDATA%\TickLab\projects`，桌面日志位于 `%LOCALAPPDATA%\TickLab\logs\desktop.log`，WebView2 数据也保存在应用数据目录内。JSON 工程导入、导出的文件上限为 10 MiB。

需要指定工程目录时，在启动前设置环境变量：

```powershell
$env:TICKLAB_DATA_DIR = 'D:\TickLabProjects'
.\.venv\Scripts\python.exe main.py
```

该变量只改变工程存储位置，桌面日志与 WebView2 数据仍位于应用数据目录。

## 源码结构

```text
main.py                         桌面启动入口
build.py                        Windows 打包与发布自检入口
requirements.txt                源码运行依赖
requirements-build.txt          构建依赖及固定版本
src/
  core/                         指令解释、内存世界、Tick 调度
    data/                       运行所需的指令目录和资源 JSON
  models/                       工程与请求数据模型
  services/                     本地 API、桌面宿主、预加载及发布自检
  utils/                        数据路径与系统信息
  ui/
    src/                        Vue 组件、样式、补全和画布逻辑
    public/                     界面静态资源
    index.html                  前端入口
    package.json                前端依赖与构建命令
    package-lock.json           前端依赖锁文件
    vite.config.js              前端构建配置
examples/
  python_commands.json          可导入的示例工程
LICENSE                         MIT 许可证
```

仓库保留应用运行和构建所需内容。测试、开发与提取工具、历史证据、个人工程、依赖缓存和生成的发布包不提交到仓库。

## 常见问题

**启动提示找不到界面文件：** 在仓库根目录运行 `npm --prefix src/ui ci` 和 `npm --prefix src/ui run build`，确认 `src/ui/dist/index.html` 已生成，再启动 `main.py`。

**提示缺少 WebView2 或 .NET：** 安装 Microsoft Edge WebView2 Runtime 和 .NET Framework 4.6.2 或更新版本后重试。发布包附带 WebView2 安装程序。

**Python 提示缺少模块：** 使用安装依赖时的同一个 Python 运行程序；按上面的命令显式调用 `.venv\Scripts\python.exe` 可以避免环境混用。

**构建失败：** 确认使用 Windows x64、64 位 Python 3.12 和 Node.js 24，并检查终端输出。若失败发生在桌面自检阶段，查看 `build/release-check.json` 与 `build/release-desktop.log`。

**有补全但指令执行失败或未实现：** 补全来自指令目录，执行由本地处理器完成。先检查结果中的具体状态、工程实体和资源配置，再确认是否属于上述执行范围。

## 许可证

项目采用 [MIT License](LICENSE)，第三方依赖遵循各自许可证。构建生成的发布包附带第三方依赖说明。
