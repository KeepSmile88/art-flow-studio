#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import sys
from pathlib import Path
APP_SHORT_NAME = 'AFS'
APP_FULL_NAME = 'Art Flow Studio'
APP_NAME = f'{APP_SHORT_NAME} ({APP_FULL_NAME})'
APP_ID = 'FlowStudioPro'
ORG_NAME = APP_ID
APP_VERSION = 'V1.0-pre'
APP_NUMERIC_VERSION = '1.0.0'
APP_PEP440_VERSION = '1.0.0rc1'
WINDOW_TITLE = APP_NAME
MINI_WINDOW_TITLE = f'{APP_SHORT_NAME} · 迷你'
HELP_WINDOW_TITLE = f'{APP_NAME} 使用文档'
ABOUT_WINDOW_TITLE = f'关于 {APP_NAME}'
API_TITLE = f'{APP_NAME} Local API'
APP_SLUG = 'afs-art-flow-studio'
TOKEN_HEADER = 'X-FlowStudio-Token'

def format_version(ver: str | None=None) -> str:
    _v0 = str(APP_VERSION if ver is None else ver).strip()
    if not _v0:
        return ''
    return _v0 if _v0[0] in ('v', 'V') else f'v{_v0}'
CHANGELOG: list[tuple[str, list[str]]] = [('V1.0-pre', ['V1.0-pre 内测预发布版里程碑：全平台（Windows Setup.exe / macOS Apple Silicon DMG / Linux tar.gz）自动化构建与签名流水线、全平台原生图标（.ico/.icns/.png）及装机后一键依赖与核心视觉模型安全下载/SHA-256 校验/热更新向导', '内置 Bible_Cinematic_Skill_v1.5 完整母版、15 个跨学科任务级双态独立专项（网页两阶段 System Prompt 握手 + 离线独立 ZIP 包）及《52 课视觉导演教材》按需检索引擎：首轮对话前置学习规范并按需挂载对应课号教材，同一会话窗口后续对话自动记忆免重发', 'MCP AI 大脑一键傻瓜直连（兼容 Claude Desktop MSIX / Claude Code / Codex / Antigravity）、首次连接纯小白大白话引导与高亮免责声明、内置最高安全守则硬防线（连续越权挑衅先明确告知非软件 Bug 再主动断开 TCP/stdio 连接）', '精准版权分流与全链路爆款闭环：外部短视频链接/翻版创新图强制仅提词 100% 纯 Prompt 生图绝不垫他人人脸，用户自有照片自动垫图防长相漂移；支持 5 轮可配置质检重绘熔断、Flow Nano Banana 肤质回炉与四宫格裂变 1K 放大工艺', '全面易用性与稳定性打磨：启动欢迎与免责声明弹窗（支持左下角不再显示）、系统设置与输出接口「基础设置（默认展示）/ 高级设置（默认折叠）」双层精简视图（100% 全部配置自带最佳默认值）、本地免账号 Codex/Claude CLI 协同与额度探测、双 Qt 环境防冲突与跨线程缩略图零死锁加固']), ('v0.28.0', ['新增独立工具「专业非破坏性批量调色工作台（AI 校色）」（工具菜单/图库右键/任务表右键/超分窗联动 + /api/color_grade_batch 沙箱接口）：Adobe Bridge 级三栏布局（实时 RGB 直方图、60fps 代理滑动分割对比与空格瞬看原图、横向胶片灯箱打星/淘汰），32 位浮点光学管线集成 AI 自动白平衡（含 Shades of Gray 兜底）、自动影调、多图亮度拉平、肤色保护自然饱和度、HSL 七色域、分离色调、.cube 3D LUT 三线性插值、参考图吸色及 .grade.json 选择性配方同步', '新增独立工具「本地无损 2K 放大（原图色彩物理锁死）」（工具菜单/产出图库右键/任务表右键 + /api/upscale_batch 沙箱接口）：基于 spandrel 优先加载安全 .safetensors 超分权重（FP16 + 余弦羽化分块防 OOM、无权重自动降级 Lanczos4+双边高频增强），等比缩放+居中微裁切精确输出 1536×2752 零拉伸，32 位浮点 CIE LAB 频率分离 100% 锁死原图色彩与光影', '配套 Chrome MV3 插件全面升级：四套同步主题（含暗色）UI 美化；已打开且经页面实测确认登录的生图平台标签自动发现入池、心跳实时联动（内容脚本无响应严格按未验证处理，绝不盲建假登录账号）；401 鉴权失败自动将真实 API Token 写入系统剪贴板', '严守 Chrome 136+ 凭据安全边界：复用已有浏览器默认主推插件通道（强 Token 鉴权、仅限生图平台域名、零调试端口暴露），彻底移除系统默认配置档凭据复制逻辑并对默认/运行中目录的 CDP 请求实施硬拦截', '账号池全入口安全删除账号（顶栏/Delete/勾选批量/右键菜单）：运行中忙碌保护、待跑任务静态指派解绑、SQLite 墓碑防重启复活、默认勾选清理本软件凭据与隔离缓存，且新账号编号永不复用已删/残留槽位', '安全与交互细节全面加固：SSRF 移除 IPv6 Fake-IP 子网 fc00::/18 豁免（归入 RFC 4193 fc00::/7 私有段严格拦截）、Codex Windows .cmd 参数防尾随反斜杠吞参数与 %VAR% 展开、图库只改大小写重命名撤销精确识别、提交栏流式换行防文字截断', 'v0.26 复审 36 项全面整改（P0 16/P1 14/P2 6）+ v0.26.1 五组：插件数量防误点比例/下拉可靠关闭、error_code 类型化分类、登录页感知、少产补齐不死循环、台账所有权与提交水位、验证码按账号解封、SSRF 编码与重定向绕过、MCP 桥 400 重建、下载/转录/图库/保险库等逐项修复，审计表 docs/v027_audit.md', '新增 Codex 生图平台（CLI，非浏览器）：codex login 套餐登录后逐张 codex exec image_gen，参考图/比例/数量，产物回执+新旧快照校验，积分未知不扣本地账本，并发默认 1；未登录明确报错引导且不消耗额度', '合并后跨模块集成冒烟 tests/test_v027_integration.py （插件白名单/error_code、少产补齐、SSRF 代理、验证码恢复、Codex 假脚本端到端真链路）']), ('v0.26.0', ['v0.25 复审 38 项+补充全面整改：插件命令白名单/upscale 防串旧图/fetch 分块、验证码暂停全入口恢复+持久化+UI 入口、多图补齐防双花、历史并发原子写、SSRF 编码绕过、多站点下载恢复，审计表 docs/v026_audit.md', '合并后跨模块集成冒烟 tests/test_v026_integration.py （真白名单/真命令链），流程 docs/parallel_merge_process.md']), ('v0.25.0', ['v0.24 复审 42 项全面整改：bat 右括号启动崩溃、Flow 四宫格切图、count x2-x4 丢图扣点、插件通道规格/审核门、SSRF/令牌/密文迁移、转录抽帧闭环、图库统计与日志等逐项修复，审计表 docs/v025_audit.md', '异常归因分离：程序/确定性异常不连累账号不换号，验证码同平台暂停调度人工恢复；ApiServer 端口占用明确报错不假报已监听', '抽帧窗口与产出图库新增置顶/取消置顶（图钉按钮+菜单，状态持久化，切换不丢位置/内容）']), ('v0.24.8', ['可选 AI 依赖版本锁死（真机库冲突）：torch==2.8.0 / torchvision==0.23.0 / torchaudio==2.8.0 / whisperx==3.8.6 / scenedetect[opencv]==0.6.7.1，单一数据源 common/pinned_deps + constraints.txt + pyproject ai extra 三处一致', 'WhisperX/PySceneDetect 一键安装显式带全部锁定规格 + --upgrade + 约束文件，冲突环境升/降级拉回组合；CUDA torch 复制命令锁三件套 cu128 版；状态检测核对期望版本，不符提示重装，装后版本不符报明确错误']), ('v0.24.7', ["修复抽帧报错 Unrecognized option 'vsync'：新版 ffmpeg移除 -vsync、旧版无 -fps_mode，现按探测到的 ffmpeg版本选参（5.1+ 用 -fps_mode vfr），参数不被识别时自动互退重试一次，仍失败给出更新 ffmpeg 的明确提示；全仓审计其余 ffmpeg 参数均为现行选项", '按场景变化检测优先 PySceneDetect（可选依赖，AdaptiveDetector 分镜更稳）：抽帧窗显示安装状态、一键安装；未装/检测失败自动回退 ffmpeg 场景检测并在日志明确说明引擎与原因，不阻塞抽帧']), ('v0.24.6', ['视频抽帧窗口同样应用图库那套：大图复用 PanZoomView（左键拖拽平移、Ctrl+滚轮/中键光标中心缩放、双击适应/100%），左右边缘浮动异形 < > 按钮半透明悬停显现、键盘左右键同步、边界禁用不循环、切换保持缩放模式；帧列表加载同图库——加载动画遮罩（共享 LoadingOverlay 组件）、大量帧分帧增量渲染、缩略图后台按尺寸解码占位先行，首开/切换不混乱不卡顿']), ('v0.24.5', ['产出图库大图左右边缘新增浮动异形 < > 按钮：半椭圆贴边垂直居中、常态半透明不挡画面、悬停动画显现，点击直接切换上一张/下一张；键盘左右键同步切换；到第一张/最后一张对应按钮禁用并提示（不再循环）；切换保持当前缩放模式（适应窗口/100%/自定义倍率），从网格点开仍默认适应窗口']), ('v0.24.4', ['设置页对齐返工（真机粉彩粉截图）：代理模式/浏览器通道/沙箱/隐藏方式等下拉未与控件列红线对齐——根因是下拉宿主 x 对齐、内部定宽 combo 在宿主里居中。现内部 combo 左锚、设置控件包装层填满列宽左锚，左右两列全部可见控件起始列像素一致；全局代理地址等 lineedit 改 label 与输入框+按钮同行，输入起始列与控件列同红线。新增逐组像素断言测试（修复前红、修复后绿）']), ('v0.24.3', ['产出图库工具栏按标注重排：输出目录在前与刷新扫描/选择目录/分组/缩放同行（长路径省略号截断、全路径进 tooltip、排除目录定宽不被挤）；网格缩略图/单张大图第 2 行左对齐，导出 CSV/全选/清空勾选/上传 Drive/产出统计同行右对齐；日期范围移到搜索行最前、搜索弹性占满、平台靠右；统计行总量靠左、当前筛选/已勾选靠右，中间弹簧', '修复网格缩略图缩放后布局混乱：列数旧公式与实际视口宽不一致（余数临界算少一列组底多空白行、缩放后竖滚动条出现算多一列末行被裁），且格宽固定右侧留大片空白。现竖滚动条常驻稳定视口宽，列数按真实可用宽计算、余数摊进每列格宽填满整行，分组高度与实际行数一致；缩放保持滚动比例不跳位']), ('v0.24.2', ['应用图标改版：三层堆叠菱形，每层一渐变色（珊瑚粉→琥珀/紫→蓝/青→翠绿）+ 深墨渐变圆角底；窗口/托盘/关于/迷你/插件图标全项目统一，矢量源 assets/icon.svg + 多尺寸 PNG/ICO，tools/make_icon.py 单一来源可复现生成']), ('v0.24.0', ['改名 AFS (Art Flow Studio)：Flow 指工作流，避免与 Google Flow 及同名产品混淆；窗口/托盘/关于/帮助/插件/MCP server 名全套更新。内部包名与数据目录（FlowStudioPro）保留不变，旧配置/账号/台账原样兼容，无需迁移；MCP 配置条目改名，install_mcp 重跑自动清理旧条目']), ('v0.23.2', ['工具菜单新增「查看日志（全局运行日志）」窗口：打开时读 flow_studio.log 尾部种子历史，内存环形缓冲实时尾随（RunLog 业务日志已桥接统一 logging，全局全量）；级别筛选、关键词搜索高亮+上/下一个+仅显示匹配、暂停/继续（暂停期暂存不丢）、清空显示（不删文件）、复制/导出可见日志、打开日志目录、自动滚动开关、5000 行上限封顶；崩溃日志下拉入口（crash_*.log/faulthandler.log）查看与返回实时']), ('v0.23.1', ['修复真机报错：输出目录「选择」点击 AttributeError bool setText——clicked(bool) 覆盖 lambda 捕获参数；全应用审计同类并修复设置页可执行文件选择/代理粘贴解析两处，Drive 导出链接防污染；AST 审计测试防复发']), ('v0.23.0', ['抽帧查看区最大化：Splitter 分区（比例持久化），配置项可全部折叠、查看区占满窗口，缩略图监控式缩放（Ctrl+滚轮+滑杆 60%-180%）', '产出图库（工具菜单/设置页）：递归显示全局输出目录全部图片，按日期分类（今天/昨天/本周/本月/更早或按天），网格+大图、缩放、搜索/平台/日期筛选，当日/当月计数统计与 CSV 清单导出；排除目录（默认废弃/不合格，任意层级）全局设置可编辑；后台扫描+缩略图懒加载缓存；勾选单选/多选/全选本组/全选与统计联动，右键查看大图/打开所在位置/复制路径/复制图片/上传到 Drive（勾选批量复用增量链路）/设为参考图加入任务/移动到废弃·不合格/重命名/删除到回收站/导出清单；按规则重命名本目录全部文件（不递归，模板序号/日期/原名、预览、冲突防覆盖、可撤销）', '产出统计窗口（工具菜单/图库入口，QTableWidget：行多无缩略图需排序搜索导出）：每目录当前合格数/递归总数分列、外层目录各一行、占比条/最近日期、今日/本月/总计绩效合计、搜索/排序/CSV、双击跳转图库该组']), ('v0.22.0', ['视频抽帧工具（工具菜单/采集卡片右键独立窗口）：拖拽批量队列，四种方式（按间隔秒/按帧率 fps/总帧数均匀/场景变化检测分镜），起止时间、png/jpg+质量、分辨率缩放、命名模板序号防覆盖、默认视频同目录子文件夹、进度/取消、缩略图网格单击放大与右键打开文件夹/复制路径、ffmpeg 检测引导、可选 contact sheet 分镜拼图；历史判重同参数跳过，清空历史/强制可重抽；MCP 工具 extract_frames 同链路（沙箱路径）']), ('v0.21.1', ['WhisperX 转录性能优化：常驻 worker 复用模型/对齐模型（批量只加载一次，旧版每文件起 CLI 重载 medium），device 在 worker 内探测（修复 torch 不在同一 venv 时误判 CPU），batch 按显存自适应（3060 12G medium 自动 16，OOM 减半重试），VAD 默认 silero，抽音频预取与识别重叠，阶段耗时日志+实时倍率', 'WhisperX 安装状态单一数据源：设置页/采集页/转录窗共用同一检测（同 venv 优先、异 venv 查兄弟解释器），安装后缓存失效三处同步刷新，修复设置页显示未安装、转录窗显示 3.8.6 的不一致', 'CUDA/CPU 配置进设置页 WhisperX 组：设备自动/CUDA/CPU 下拉+GPU 状态+精度/batch/对齐/VAD，转录窗与弹窗设备下拉同源同一配置；CPU 版 torch 有 N 卡时给出 CUDA 版安装命令指引']), ('v0.21.0', ['采集页控件布局重排：按操作流分段（链接导入/清空靠右、下载设置、下载选项、转写工具管理、主操作行），开始下载主按钮突出、次要按钮描边，保存目录独占一行，窄窗口换行不挤压；批量提交/Drive 上传/转录窗按钮同分主次']), ('v0.20', ['54 项全面问题清单整改：串图/积分误写/崩溃双花、配置导入 Zip Slip 与命令隔离、SSRF 收口、MCP 路径沙箱、并发竞态与资源泄漏、Windows 编码/脚本/多屏', '独立窗口主题跟随：主题 QSS+字体改挂 QApplication，转录/帮助/迷你/模板/账号编辑等全部窗口对话框与全局主题一致，切换实时同步已打开窗口（修复转录窗灰白）', '子进程统一 UTF-8：whisperx/pip/yt-dlp/ffmpeg/agy 注入 PYTHONUTF8+PYTHONIOENCODING，修复中文 Windows GBK 下转写 print ô 等字符 UnicodeEncodeError 崩溃']), ('v0.19', ['结构整改（行为不变）：TaskEngine 拆调度/认领/执行三 mixin + daemon_pool，MainWindow 拆账号池/设置页 mixin，MCP handler 按任务/账号/媒体/大脑四域拆，超长函数（>120 行）全拆；测试按模块重命名', '插件命令通道：accountTabs 持久化 storage.session，MV3 service worker 休眠唤醒后恢复映射继续轮询分发，休眠期间关闭的标签映射自动清除可接绑', '保险库 KEK/DEK 双层：解锁派生一次缓存 DEK，字段加密/保存不再每字段重跑 60 万次 PBKDF2；旧库自动升级，未解锁统一 VaultLockedError，unlock 不重写文件', 'SQLite 单写者统一：传输/上传台账复用 AppDB 写通道（同库不旁路），读连接 thread-local 复用，close 后立即报错不死等；静默异常收敛 logger.debug', '采集页清空队列/清空下载历史（确认弹窗说明）+单卡从历史移除/允许重下载，清历史后同链接可重新下载、已完成卡重置等待、已下载文件不删', '约定变代码：任务状态机显式转换表+修改收口、已提交绝不重放执行路径强制、全局锁序约束（开发模式检测）、pre-commit 门禁与一键全量测试；审计 docs/v019_audit.md', '修复：webhook 不跟随重定向、插件事件不可信校验、run_coro 超时取消、运行中禁改参、凭据批量单次落盘、插件 manifest 版本与 APP_VERSION 同步']), ('v0.18', ['采集下载分辨率选择：自动（最高）/2K/1080P/720P/360P/仅音频 mp3，映射 yt-dlp 格式串回退链，无目标档自动降档并回读实际分辨率日志；单卡右键改分辨率重下载（旧文件保留防覆盖）；设置持久化并含配置导入导出', '多站点支持：YouTube/TikTok/Instagram/X/Bilibili/Vimeo/Twitch/Reddit 等识别、规范化判重、站点·类型分组；YouTube 字幕可选下载（中英 srt）；播放列表链接确认（只下当前/展开整表/取消）防误下整表；登录态 Cookies 开关上采集页；不支持链接明确提示']), ('v0.17', ['UI 条理化重整：统一布局规范（页面边距/分组行小标题/表单标签定宽/按钮按内容不拉满），批量页任务/批量设置/筛选/提交分行成组，采集页 1粘贴/2队列/3日志分组，标签去重（批量平台/字号/预览等不再重复）', 'Ctrl+V 按页分发修复采集粘贴：菜单全局快捷键不再抢占，采集页粘链接入队、文本框粘文本、批量页粘任务行；重复链接准确提示不误报无链接', 'WhisperX 一键安装：采集页/设置页按钮子进程 pip install 锁定 whisperx==3.8.6（防依赖冲突），进度日志、失败可重试、装完自动检测；显示已装版本与 PyPI 更新检查；模型管理（大小/已下载/一键下载删除/进度），右键转录弹窗选语言/模型/说话人分离，结果 TextBrowser 展示可复制/保存/打开，批量默认参数直跑；独立转录窗口（菜单工具入口、本地文件拖拽批量队列、主窗最小化仍可用）', '线程池调度：最大线程数 1-16 用户可选（有效并发取最大线程/同IP/平台上限最小），登录态浏览器自动轮换顶替、手动指定浏览器双模式（不可用排队提示/回退自动）、排队位置与等待原因、监控大屏并发占用与轮换队列、大脑 estimate 计入并发波次', '登录态轮询检测（插件心跳/已打开标签，只读不新开）+ 浏览器心跳巡检（周期抖动、失焦温和唤醒、空闲拟人滚动鼠标、生成中只读、风控掉线标记冷却轮换）', '全应用下拉弹出列表按最长选项自适应变宽（可宽于控件、屏幕内钳制），选项不截断、悬停全文 tooltip', '任务行右键：分配到指定浏览器子菜单（登录态列表+自动轮换，多选批量分配）与直接开始任务（单行/批量，尊重并发上限排队）', '任务行模式列：Flow 生图/生视频、Vidu 文生/图生/参考生视频、GPT 生图；平台×模式→模型集声明式联动（切换刷新模型/时长/比例/积分，模型不在集回退默认并提示），批量可改模式，Flow 生视频走视频生成下载链路', '模板套用三方式：替换/追加到开头并加换行（前置）/追加末尾，单选实心圆主题色；模板库导入导出 JSON、一键恢复内置；全应用单选/复选选中态统一主题色实心']), ('v0.16', ['MCP+agy 大脑全链路包：antigravity/skill/flow-studio-brain 技能（铁律/四剧本/工具与失败分类 references）、MCP 配置模板（HTTP/stdio）与一键安装脚本（备份/幂等/卸载恢复）', 'agy headless 运行器 tools/agy_brain_run.py：剧本拼装、stdin 防阻塞、denied_hints 假成功识别、会话续跑、日志落盘', '三模式（人工/MCP 大脑/协同）状态栏指示与输出页切换，人工模式 MCP 写操作拒绝；大脑活动流水视图与 brain_activity 工具', '系统级 prompt 技能包：导入训练好的 skill zip（校验防穿越）、平台×任务类型绑定矩阵自动注入、台账记技能与版本、MCP 可管；MCP 工具补齐：模板清单/套用、刷新真实点数、批量采集判重、采集清单；main.py --mcp-stdio 无头全自动入口', '插件复用通道（主推）：已打开已登录浏览器装插件直接复用，生成/下载/收藏/读点数在该标签执行，无需调试端口；双 ID 实例绑定、置前/保活、右键菜单每项必有反馈', '全 UI 下拉带种类标签（平台/比例/分辨率/状态/密度），滑杆/步进带种类单位数值双击重置；采集与监控紧凑卡片网格', '全量配置导入/导出（分节/差异预览/敏感加密）；下载成功以真实产物为准防假成功，同名自动 (1)(2) 防覆盖']), ('v0.15', ['全面整改：安全（SSRF 防护、命令字段隔离、MCP 配置白名单、保险库显式锁定异常）、逻辑与 UI 细节批量修复', '任务引擎真并发调度：调度线程原子认领 + 线程池并行，平台 workers/过载保护/全局上限三级名额，同账号串行、跨账号并行，冷却到期定时唤醒，优雅停机不丢任务状态', '全项目 Python 文件头模板规范 + APP_NAME/APP_VERSION 单一数据源（app_meta），审计测试防散落字面量回潮']), ('v0.14', ['真机 UI 反馈全面修复：工具栏流式换行按钮文字永不截断；批量设置/筛选/设置页常用选项分段按钮直接可见，不用逐个点下拉', '列规格字典管理每张表列宽（列名→宽度/最小宽/对齐/弹性/可拖，单一数据源），列宽与全局字体大小关联自适应缩放，手动拖宽按比例记忆；序号/收藏/条数窄列居中、Prompt 弹性加宽，账号池同样治理', 'Prompt 批量粘贴：空行分隔多组/TSV 多列/JSON 数组自动新建多行，Prompt 填内容、其他列用默认配置填充', '复用已有浏览器直接弹出 Chrome 配置档选择窗（枚举本机全部 profile，搜索+多选），勾选后逐个建复用账号并以该配置档启动接入；枚举不到回退手动端口', '迷你窗与主窗交互修复（最小化唤回 showNormal、双击唤回、暂停状态同步）；贴边隐藏根因修复（最小尺寸钳制 6px 窄条从未缩下去，收起暂存清零、展开恢复；设置开关即时生效）']), ('v0.13.1', ['双路浏览器首跑审计修复：右键重连/打开失败不再静默（异常进日志，界面有反应）；连不上时明确说明已开的普通 Chrome 加调试参数不生效（136+ 默认 profile 忽略），引导一键启动独立 profile', '断开连接真正断开 CDP（browser.close 对复用连接是断开客户端，不关用户浏览器/标签），反复重连不堆僵尸连接；旧连接迟到事件不误杀新会话；同账号并发打开只连一次', '多 profile 时在全部 context 里找平台标签、任务标签开到同一 profile；一键启动验证调试端口真的在听才报成功（profile 已有窗口合并时明确报错）；自动探测绕开系统代理、扫描端口数封顶；CDP 只许本机回环；复用浏览器未打开时任务不罚账号（短冷却换账号重试）']), ('v0.13', ['双路浏览器：账号可选来源——自养账号（独立 profile）或复用已有浏览器（CDP 调试端口接入用户已开 Chrome/多开浏览器，登录态直接复用；自动探测常用端口、一键启动带调试端口的 Chrome、复制启动命令做快捷方式）', '复用模式守卫：只绑定平台标签识别账号，任务新开标签隔离，绝不关闭用户原有标签/窗口，关闭=只断开连接；绑定标签被关标「标签丢失」可右键重新绑定，浏览器退出标「已断开」可重连', '能力边界明示：复用模式指纹/代理跟随已有浏览器、不能隐藏窗口（只能置前）、自动登录受限转手动；调度/冷却/积分台账/收藏/下载/探针/人机协同照常走主干，插件装了命令通道照常', '安全提示：CDP 端口只绑本机 127.0.0.1，但本机其他程序也能连（等同登录态），只在可信电脑开启']), ('v0.12', ['Antigravity 大脑全链路：MCP 新增感知/决策/验证/纠错工具（brain_snapshot 全局快照、estimate_batch 积分预估、failure_summary 失败分类纠错、list_artifacts 产物清单、check_outputs 核查归位、daily_report 日报），操作手册 docs/antigravity_brain.md（剧本：批量/流水线/失败/日报）', '全自动流水线编排器：分段生图→生视频→核查→归位一条龙（submit/advance/status 幂等、台账标记断点续跑、生图产物自动作首帧、首尾帧、失败阻塞明确报告，不重复扣积分）', '插件命令通道：JSON-RPC 式下发+回执（白名单感知/收藏命令、幂等键防重、超时过期、alarms 唤醒轮询），补齐插件只有事件回传的短板；生成提交仍走 Playwright 主干守卫', '借鉴 FlowCue（GPL-3.0）全自动流程与插件开放接口思路自写，未复制其代码；分析报告 docs/flowcue_analysis.md']), ('v0.11', ['借鉴开源项目 FlowCue（GPL-3.0）的四项思路自写实现，未复制其代码/文案/JSON 内容', '提示词模板库+运镜预设：内置口播/产品/风景/生活分类模板（{主体}{场景}变量填充）与推近/摇移/一镜到底/特写切换等运镜短语；表格工具栏/右键批量套用（替换/追加）与追加运镜（已含不重复），模板库增删改存 config 目录 JSON，可撤销', '产物完整性核查+归位：按台账预期路径核查已归位/待归位/缺失/大小异常（0 字节），全部批次完成度报告（表格+分批次统计+导出 CSV/复制），一键归位暂存同名文件（冲突不覆盖）；严格只查配置的输出/暂存目录', '首尾帧模式：Flow/Vidu 视频任务尾帧图 end_image 全链路（表格尾帧图列/TSV/API/MCP/meta 能力声明/适配器尾帧上传选择器多路兜底/mock 三变体），无尾帧行为不变，GPT 带尾帧明确报错不静默', '真实点数探测：Flow 头像菜单读剩余点数策略链（多路兜底、读后关菜单、失败回退台账估算并标注来源），账号池「刷新真实点数」按钮/右键，生成后自动校准台账（真实值覆盖估算，来源 real_balance，可关 general.auto_calibrate_points）']), ('v0.10.1', ['视频采集页三区 Splitter：粘贴区/卡片区/日志区纵向拖动调比例（持久化，双击或右键分隔条恢复默认），卡片区独立滚动、默认占大头，统计行固定始终可见；数百链接时粘贴/日志区不被挤没', '卡片增量渲染：结构不变只更新变化卡片（进度/选中/闪烁不全量重建），500 链接建卡与滚动流畅；批量建卡后宿主高度重算，滚动条正常出现', '全页 Splitter 审计：批量刷图/Drive 队列日志换统一持久化 Splitter，账号池补账号表/TOTP Splitter（空池恢复默认比例），各区最小高度齐全']), ('v0.10', ['真机修复：去掉 --no-sandbox 不受支持横幅（Windows 默认开浏览器沙箱，browser.sandbox 可调）', "真机修复：诊断探针 'RunLog' object is not callable 崩溃（locator/judgment 把日志对象当函数调），RunLog 可调用化+ 日志防御层，探针全路径回归测试", '账号池浏览器交互：行内浏览器状态（未启动/运行中-可见/运行中-隐藏/已关闭，手动关窗口自动同步）、右键菜单启动/显示/隐藏/关闭浏览器与自动/手动登录、勾选批量登录/打开、全部登录/全部打开，手动关闭后一键重开', '添加账号可直接填账号/密码/二步验证密钥（校验预览、加密存保险库），不再只有批量导入入口', '配套 Chrome MV3 插件 extension/：Proxy 反射 fetch/XHR + inject.js 页面信号（进度/积分/结果/异常）回传本地 API，设置页「插件」组开关与端口，不装不回退功能', '启动编排：一次只出一个窗口，初次先引导点开始再开主窗；迷你窗仅点击或主窗最小化时出现、恢复收起，启动不自动弹']), ('v0.9', ['Flow 标记收藏后下载：星标入台账、批量收藏/取消、仅收藏筛选与导出、收藏优先；下载策略 全部/仅收藏/收藏后手动批量，未收藏保留记录补下载不重跑生成不重复扣积分；浏览器侧星标多路兜底同步，失败不阻塞', 'GPT 平台刷图：ChatGPT 网页生图适配器（参考图/生成判定/下载/分辨率映射），每日生图限额档位可配、限额不足不分配、限流多信号冷却退避；mock 三变体全链路，真实页面待真机校准', 'MCP 新增收藏工具（set_favorite/download_favorites/list_favorites），API platform=gpt 直接可用', '人机协同：任务暂停/恢复/取消/改参继续、单账号人工接管（自动化让行）、人工审核门、异常人工处理后一键继续；乐观锁防并发覆盖，来源标记（人工/API/MCP），控制方显示，人工接管期间 MCP 写操作拒绝并说明']), ('v0.8.1', ['诊断探针报告弹窗：摘要+完整命中明细，可复制/保存发回校准；结果/下载/异常等条件元素未出现标注为正常，不再误报缺失', '修复探针回调在浏览器线程直接改 Qt 控件的线程安全问题（经信号排队回 GUI 线程）；版本号统一为单一数据源', 'mock 链命令改用 setup 建的 venv python，避免系统 python 没装依赖白跑']), ('v0.8', ['选择器多路兜底引擎：CSS→XPath→文本(中英)→ARIA→结构特征，判定可见/可点/唯一，命中报告进诊断探针', 'Flow 生图/下载、Vidu 生视频 mock 三变体（标准/改版/多语言）全链路模拟验证，改版靠兜底自愈', '生成完成多信号判定（结果+下载可用/加载消失），异常态（验证码/限流/积分不足/登录过期）多路信号立即分类', '全面测试：覆盖率报告、500 任务压力、账号池并发压力；修复台账全量重写 O(n²) 与 ffprobe 重复探测']), ('v0.7', ['交互细节全面审计：快捷键体系（Ctrl+F/S/Z、Delete、Esc、F1 上下文帮助）与快捷键一览', '删除/清空/批量修改可撤销重做；危险确认默认焦点在取消', '空状态引导、首次启动向导、示例数据一键载入/清除', '桌面通知（托盘气泡）+ 声音可选；登录过期/积分预警', '提交前账号预检；最近使用目录；配置导入导出与恢复默认', '系统托盘做实（状态换色、左键唤起/隐藏、右键全菜单）；qtawesome 图标全覆盖', '剪贴板快捷导入全入口（链接/路径/模板/代理/贴图参考图）', '主题对比度全套达 WCAG AA；新增护眼暖米（#edccc7）、纯正暗黑、跟随系统深色；护眼定时提醒', '修复 StandardKey 崩溃、全局字体不生效（QSS 覆盖）、最小化后窗口不见（贴边吞最小化）', '应用图标（窗口/托盘/任务栏/关于）；关于页更新日志', '上传/下载断点续传、记忆去重、增量更新', 'PEP-8（ruff 固定标准）+ SOLID 模块审计拆分']), ('v0.6', ['全程序拖拽：Drive 源、输出目录、参考图、账号/备份导入、二进制路径、视频链接', '拖拽高亮提示、不支持类型明确拒绝、统一 ui_drop 模块']), ('v0.5', ['Flow/Vidu 下载分辨率 1K/2K/4K，积分联动不静默降级', '输出目录三级自定义自动递归创建；命名模板/预设/自定义方案；下载后单文件与整批命令', 'Google Drive 多用户增量上传、断点续传、回传链接、双口径进度', 'MCP 全功能接口（25 工具，Antigravity 全自动，敏感操作不暴露）', '代理三档（无/全局/端口池）覆盖全部出口；异常分型指数退避', '统一 sqlite 单库多表 + 敏感字段 AES-256-GCM 加密', '日志分级轮转 + 崩溃全捕捉；HTML 帮助文档随主题', 'UI 原则全套：GroupBox/Splitter/tooltip/密码显隐/TOTP/凭据二次编辑/字体主题实时/高分屏多屏']), ('v0.4', ['Vidu 平台适配器：文生/图生/参考生视频、每日额度三桶（订阅/登录积分/错峰条数）、积分不足不分配', '视频流水线 01_raw_videos + 抽帧 QC；全模块单元测试补齐']), ('v0.3', ['监控大屏独立 Tab；上百账号三档密度/筛选/异常置顶', 'Ctrl+滚轮动态缩放；九套主题']), ('v0.2', ['浏览器运行状态监控大屏；Prompt 表格化（6000 字八段长 Prompt 整段不拆行）', 'TSV/Sheets/API 导入、批量操作、筛选搜索分组折叠']), ('v1（首版）', ['全链路骨架：yt-dlp 采集、本地 API、Playwright 多账号集群、Flow 适配器、2×2 切图增强、AI QC 通道', 'Anki 式账号池（冷却/积分/推荐分配）、指纹一致性、浏览器显隐、自动/手动登录、贴边/置顶/迷你窗'])]

def is_frozen_binary() -> bool:
    if getattr(sys, 'frozen', False) or getattr(sys, '_MEIPASS', None):
        return True
    if '__compiled__' in globals() or getattr(sys, '__compiled__', None) is not None:
        return True
    main_mod = sys.modules.get('__main__')
    if main_mod is not None and '__compiled__' in getattr(main_mod, '__dict__', {}):
        return True
    return False

def resolved_app_executable() -> str:
    _v0 = str(sys.argv[0] or '').strip()
    if is_frozen_binary() and _v0:
        try:
            _v1 = Path(_v0).expanduser().resolve()
            if _v1.is_file() and _v1.suffix.lower() != '.py':
                return str(_v1)
        except OSError:
            pass
    try:
        return str(Path(sys.executable).resolve())
    except OSError:
        return sys.executable

def app_launch_argv(*extra_args: str, python_exe: str='', main_py: str='', frozen: bool | None=None) -> list[str]:
    _v4 = is_frozen_binary() if frozen is None else bool(frozen)
    if _v4:
        _v1 = python_exe or resolved_app_executable()
        return [_v1, *[str(_v0) for _v0 in extra_args]]
    _v3 = python_exe or sys.executable
    _v2 = main_py or str(Path(__file__).resolve().parents[2] / 'main.py')
    return [_v3, _v2, *[str(_v0) for _v0 in extra_args]]

def resource_path(*parts: str) -> Path:
    _v4 = Path(*parts) if parts else Path()
    _v0: list[Path] = []
    _v2 = getattr(sys, '_MEIPASS', None)
    if _v2:
        _v0.append(Path(_v2) / _v4)
    _v0.append(Path(__file__).resolve().parents[2] / _v4)
    try:
        _v1 = Path(sys.executable).resolve().parent
        _v0.append(_v1 / _v4)
        _v0.append(_v1.parent / 'Resources' / _v4)
    except OSError:
        pass
    for _v3 in _v0:
        if _v3.exists():
            return _v3
    return Path(__file__).resolve().parents[2] / _v4

def writable_data_root() -> Path:
    if not is_frozen_binary():
        return Path(__file__).resolve().parents[2]
    try:
        from platformdirs import user_data_dir
        _v0 = Path(user_data_dir(APP_ID, appauthor=False))
    except Exception:
        _v0 = Path.home() / f'.{APP_SLUG}'
    return _v0.resolve()

def assets_dir() -> Path:
    return resource_path('assets')

def icon_path() -> Path:
    return assets_dir() / 'icon.png'

def platform_icon_path(platform_name: str | None=None) -> Path:
    _v3 = (platform_name or sys.platform).lower()
    _v0 = assets_dir()
    if _v3.startswith('win'):
        _v2 = (_v0 / 'icon.ico', _v0 / 'icon.png')
    elif _v3 == 'darwin':
        _v2 = (_v0 / 'icon.icns', _v0 / 'icon.png', _v0 / 'icons' / 'icon-512.png')
    else:
        _v2 = (_v0 / 'icon.png', _v0 / 'icons' / 'icon-256.png', _v0 / 'icon.ico')
    for _v1 in _v2:
        if _v1.is_file():
            return _v1
    return _v2[0]

def app_icon(platform_name: str | None=None):
    from PySide6.QtGui import QIcon
    _v1 = QIcon()
    _v3 = (platform_name or sys.platform).lower()
    _v4 = platform_icon_path(_v3)
    if _v4.is_file() and _v4.suffix.lower() in ('.ico', '.icns'):
        _v1.addFile(str(_v4))
    _v2 = assets_dir() / 'icons'
    for _v5 in (16, 24, 32, 48, 64, 128, 256, 512):
        _v0 = _v2 / f'icon-{_v5}.png'
        if _v0.is_file():
            _v1.addFile(str(_v0))
    if _v1.isNull() and _v4.is_file():
        _v1.addFile(str(_v4))
    if _v1.isNull() and icon_path().is_file():
        _v1.addFile(str(icon_path()))
    return _v1

def changelog_html() -> str:
    import html as _html
    _v2 = []
    for _v3, _v0 in CHANGELOG:
        _v1 = ''.join((f'<li>{_html.escape(str(item))}</li>' for item in _v0))
        _v2.append(f'<h3>{_html.escape(str(_v3))}</h3><ul>{_v1}</ul>')
    return ''.join(_v2)
RELEASES_URL = 'https://github.com/KeepSmile88/art-flow-studio/releases'
NATIVE_CORE_PREVIEW_MSG = '当前为源码预览环境，原生加速核心引擎请从 Releases 下载官方预编译安装包使用。'

def is_preview_stub(obj: object) -> bool:
    if obj is None:
        return False
    cls = obj if isinstance(obj, type) else type(obj)
    return cls.__name__ == '_ExtStub'

def show_native_core_required_dialog(parent=None, feature: str='') -> None:
    try:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtWidgets import QApplication, QMessageBox
        _v0 = QApplication.instance()
        if _v0 is None or _v0.platformName() == 'offscreen':
            return
        _v1 = QMessageBox(parent)
        _v1.setIcon(QMessageBox.Icon.Information)
        _v1.setWindowTitle(f'{APP_FULL_NAME} — 源码预览模式')
        _v3 = f'「{feature}」需要原生加速核心引擎支持。\n\n' if feature else ''
        _v1.setText(f'{_v3}{NATIVE_CORE_PREVIEW_MSG}')
        _v1.setInformativeText(f'官方预编译安装包已内置全部原生核心引擎（Windows / macOS / Linux 开箱即用）：\n{RELEASES_URL}')
        _v2 = _v1.addButton('前往 Releases 下载', QMessageBox.ButtonRole.AcceptRole)
        _v1.addButton('知道了', QMessageBox.ButtonRole.RejectRole)
        _v1.setDefaultButton(_v2)
        _v1.exec()
        if _v1.clickedButton() is _v2:
            QDesktopServices.openUrl(QUrl(RELEASES_URL))
    except Exception:
        pass
